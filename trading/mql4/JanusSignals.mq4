//+------------------------------------------------------------------+
//| JanusSignals.mq4                                                |
//| Trend-following trade SIGNALS for day trading the FX majors.      |
//| It is an INDICATOR: MT4 does not let indicators place, modify or  |
//| close orders. It only alerts you; you decide and place trades.    |
//|                                                                   |
//| Rules (longs; shorts mirrored):                                   |
//|  H4  EMA50 > EMA200, close > EMA50, ADX(14) >= MinADX_H4          |
//|  H1  EMA20 > EMA50, close > EMA50                                 |
//|  Pullback: within the last 6 H1 bars price came within 0.3 ATR    |
//|            of the H1 EMA20                                        |
//|  M15 trigger: closed bar crosses back above EMA20, RSI(14) > 50   |
//|  Stop: below the 10-bar H1 swing low - 0.2 ATR, at least 1 ATR,   |
//|        skipped if wider than 2.5 ATR. Target: 2R.                 |
//| Filters: session hours (UTC), spread, max 1 open trade, daily     |
//| loss limit, news file (MQL4\Files\janus\news.csv).              |
//+------------------------------------------------------------------+
#property copyright "Janus"
#property version   "1.00"
#property strict
#property indicator_chart_window
#property indicator_plots 0

input string Symbols           = "EURUSD,GBPUSD,USDJPY,AUDUSD,USDCAD,USDCHF,NZDUSD";
input double RiskPercent       = 2.0;   // target risk per trade (% of balance)
input double MaxRiskPercent    = 6.0;   // skip a signal if even the minimum lot risks more
input int    MaxOpenPositions  = 2;     // no new signals once this many trades are open
input double DailyLossLimitPct = 6.0;   // no signals after losing this % today
input int    SessionStartUTC   = 7;     // London open
input int    SessionEndUTC     = 20;    // New York afternoon
input double MaxSpreadPips     = 2.5;
input double MinADX_H4         = 20;
input int    NewsBufferMinutes = 30;
input bool   PopupAlert        = true;
input bool   SoundAlert        = true;
input bool   PushNotification  = true;  // needs your MetaQuotes ID in Tools > Options > Notifications

string   syms[];
string   lines[];
datetime lastM15[];
datetime lastSignalH1[];
int      ns;

int OnInit()
{
   ns = StringSplit(Symbols, ',', syms);
   ArrayResize(lines, ns);
   ArrayResize(lastM15, ns);
   ArrayResize(lastSignalH1, ns);
   for(int i = 0; i < ns; i++)
   {
      StringTrimLeft(syms[i]); StringTrimRight(syms[i]);
      lines[i] = syms[i] + ": starting";
      lastM15[i] = 0; lastSignalH1[i] = 0;
   }
   FolderCreate("janus");
   EventSetTimer(20);
   Scan();
   return(INIT_SUCCEEDED);
}

void OnDeinit(const int reason) { EventKillTimer(); Comment(""); }
void OnTimer() { Scan(); }

int OnCalculate(const int rates_total, const int prev_calculated, const datetime &time[],
                const double &open[], const double &high[], const double &low[],
                const double &close[], const long &tick_volume[], const long &volume[],
                const int &spread[])
{
   return(rates_total);
}

//---------------------------------------------------------------- helpers
string Resolve(string base)
{
   if(MarketInfo(base, MODE_DIGITS) > 0) return(base);
   for(int pass = 0; pass < 2; pass++)
      for(int i = 0; i < SymbolsTotal(pass == 0); i++)
      {
         string s = SymbolName(i, pass == 0);
         if(StringFind(s, base) == 0) return(s);
      }
   return("");
}

double PipSize(string name)
{
   int d = (int)MarketInfo(name, MODE_DIGITS);
   return(MarketInfo(name, MODE_POINT) * ((d == 3 || d == 5) ? 10 : 1));
}

int CountOpenTrades()
{
   int n = 0;
   for(int i = 0; i < OrdersTotal(); i++)
      if(OrderSelect(i, SELECT_BY_POS, MODE_TRADES) && OrderType() <= OP_SELL) n++;
   return(n);
}

bool PairOpen(string name)
{
   for(int i = 0; i < OrdersTotal(); i++)
      if(OrderSelect(i, SELECT_BY_POS, MODE_TRADES) && OrderType() <= OP_SELL && OrderSymbol() == name) return(true);
   return(false);
}

// Today's result (closed today + floating), and the balance at the start of the day.
void TodayResult(double &pl, double &startBalance)
{
   datetime dayStart = StringToTime(TimeToString(TimeCurrent(), TIME_DATE));
   double closed = 0, floating = 0;
   for(int i = 0; i < OrdersHistoryTotal(); i++)
      if(OrderSelect(i, SELECT_BY_POS, MODE_HISTORY) && OrderType() <= OP_SELL && OrderCloseTime() >= dayStart)
         closed += OrderProfit() + OrderSwap() + OrderCommission();
   for(int j = 0; j < OrdersTotal(); j++)
      if(OrderSelect(j, SELECT_BY_POS, MODE_TRADES) && OrderType() <= OP_SELL)
         floating += OrderProfit() + OrderSwap() + OrderCommission();
   pl = closed + floating;
   startBalance = AccountBalance() - closed;
}

// news.csv: one event per line: "YYYY.MM.DD HH:MI,CUR,title" in UTC
string NewsBlock(string base)
{
   int f = FileOpen("janus\\news.csv", FILE_READ | FILE_TXT | FILE_ANSI);
   if(f == INVALID_HANDLE) return("");
   string c1 = StringSubstr(base, 0, 3), c2 = StringSubstr(base, 3, 3), hit = "";
   datetime now = TimeGMT();
   while(!FileIsEnding(f))
   {
      string row = FileReadString(f);
      string parts[];
      if(StringSplit(row, ',', parts) < 2) continue;
      datetime t = StringToTime(parts[0]);
      if(t == 0) continue;
      string cur = parts[1];
      StringTrimLeft(cur); StringTrimRight(cur);
      if((cur == c1 || cur == c2) && MathAbs((double)(now - t)) <= NewsBufferMinutes * 60)
      {
         hit = cur + " news " + TimeToString(t, TIME_MINUTES) + " UTC" + (ArraySize(parts) > 2 ? " (" + parts[2] + ")" : "");
         break;
      }
   }
   FileClose(f);
   return(hit);
}

//---------------------------------------------------------------- strategy
// Returns +1 (long), -1 (short) or 0; fills levels and the reason.
int Evaluate(string name, double &entry, double &sl, double &tp, string &why)
{
   double e50h4  = iMA(name, PERIOD_H4, 50, 0, MODE_EMA, PRICE_CLOSE, 1);
   double e200h4 = iMA(name, PERIOD_H4, 200, 0, MODE_EMA, PRICE_CLOSE, 1);
   double c4     = iClose(name, PERIOD_H4, 1);
   double adx4   = iADX(name, PERIOD_H4, 14, PRICE_CLOSE, MODE_MAIN, 1);
   if(e50h4 == 0 || e200h4 == 0 || c4 == 0) { why = "loading history"; return(0); }

   int t4 = (e50h4 > e200h4 && c4 > e50h4) ? 1 : (e50h4 < e200h4 && c4 < e50h4) ? -1 : 0;
   if(t4 == 0) { why = "H4 no clear trend"; return(0); }
   string side = (t4 == 1) ? "up" : "down";
   if(adx4 < MinADX_H4) { why = "H4 " + side + " but weak (ADX " + DoubleToString(adx4, 0) + ")"; return(0); }

   double e20h1 = iMA(name, PERIOD_H1, 20, 0, MODE_EMA, PRICE_CLOSE, 1);
   double e50h1 = iMA(name, PERIOD_H1, 50, 0, MODE_EMA, PRICE_CLOSE, 1);
   double c1    = iClose(name, PERIOD_H1, 1);
   int t1 = (e20h1 > e50h1 && c1 > e50h1) ? 1 : (e20h1 < e50h1 && c1 < e50h1) ? -1 : 0;
   if(t1 != t4) { why = "H4 " + side + ", H1 not aligned yet"; return(0); }

   double atr1 = iATR(name, PERIOD_H1, 14, 1);
   bool pulled = false;
   for(int k = 1; k <= 6 && !pulled; k++)
   {
      double e = iMA(name, PERIOD_H1, 20, 0, MODE_EMA, PRICE_CLOSE, k);
      if(t4 == 1 && iLow(name, PERIOD_H1, k) <= e + 0.3 * atr1) pulled = true;
      if(t4 == -1 && iHigh(name, PERIOD_H1, k) >= e - 0.3 * atr1) pulled = true;
   }
   if(!pulled) { why = "trend " + side + ", waiting for pullback to H1 EMA20"; return(0); }

   double e15a = iMA(name, PERIOD_M15, 20, 0, MODE_EMA, PRICE_CLOSE, 1);
   double e15b = iMA(name, PERIOD_M15, 20, 0, MODE_EMA, PRICE_CLOSE, 2);
   double c15a = iClose(name, PERIOD_M15, 1), c15b = iClose(name, PERIOD_M15, 2);
   double rsi15 = iRSI(name, PERIOD_M15, 14, PRICE_CLOSE, 1);
   bool trig = (t4 == 1) ? (c15b <= e15b && c15a > e15a && rsi15 > 50)
                         : (c15b >= e15b && c15a < e15a && rsi15 < 50);
   if(!trig) { why = "trend " + side + ", pullback seen, waiting for M15 trigger"; return(0); }

   double dist;
   if(t4 == 1)
   {
      entry = MarketInfo(name, MODE_ASK);
      double swing = iLow(name, PERIOD_H1, iLowest(name, PERIOD_H1, MODE_LOW, 10, 1));
      dist = MathMax(entry - (swing - 0.2 * atr1), 1.0 * atr1);
      sl = entry - dist; tp = entry + 2 * dist;
   }
   else
   {
      entry = MarketInfo(name, MODE_BID);
      double swing = iHigh(name, PERIOD_H1, iHighest(name, PERIOD_H1, MODE_HIGH, 10, 1));
      dist = MathMax((swing + 0.2 * atr1) - entry, 1.0 * atr1);
      sl = entry + dist; tp = entry - 2 * dist;
   }
   if(dist > 2.5 * atr1) { why = "setup found but stop would be too wide"; return(0); }
   why = "SETUP";
   return(t4);
}

//---------------------------------------------------------------- main scan
void Scan()
{
   // Right after MT4 starts, the account and open orders aren't loaded yet: don't judge anything then.
   if(!IsConnected() || AccountBalance() <= 0)
   {
      Comment("Janus Signals: waiting for MT4 to connect and load the account...");
      return;
   }
   int utcHour = TimeHour(TimeGMT());
   bool inSession = (utcHour >= SessionStartUTC && utcHour < SessionEndUTC);
   int open = CountOpenTrades();
   double pl, startBal;
   TodayResult(pl, startBal);
   bool lossHit = (startBal > 0 && pl < 0 && -pl >= startBal * DailyLossLimitPct / 100);

   for(int i = 0; i < ns; i++)
   {
      string base = syms[i], name = Resolve(base);
      if(name == "") { lines[i] = base + ": symbol not found"; continue; }
      SymbolSelect(name, true);
      datetime m15 = iTime(name, PERIOD_M15, 1);
      if(m15 == lastM15[i]) continue;          // evaluate once per closed M15 bar
      lastM15[i] = m15;

      double entry = 0, sl = 0, tp = 0;
      string why;
      int dir = Evaluate(name, entry, sl, tp, why);
      if(dir == 0) { lines[i] = base + ": " + why; continue; }

      // filters
      double pip = PipSize(name);
      double spreadPips = MarketInfo(name, MODE_SPREAD) * MarketInfo(name, MODE_POINT) / pip;
      double atr1 = iATR(name, PERIOD_H1, 14, 1);
      string block = "";
      if(!inSession) block = "outside trading hours";
      else if(open >= MaxOpenPositions) block = IntegerToString(open) + " trades already open (max " + IntegerToString(MaxOpenPositions) + ")";
      else if(PairOpen(name)) block = "a " + base + " trade is already open";
      else if(lossHit) block = "daily loss limit reached";
      else if(spreadPips > MaxSpreadPips || spreadPips * pip > 0.15 * atr1)
         block = "spread " + DoubleToString(spreadPips, 1) + " pips too wide";
      else { string n = NewsBlock(base); if(n != "") block = n; }

      // size
      double dist = MathAbs(entry - sl);
      double tickSize = MarketInfo(name, MODE_TICKSIZE), tickValue = MarketInfo(name, MODE_TICKVALUE);
      double step = MarketInfo(name, MODE_LOTSTEP), minLot = MarketInfo(name, MODE_MINLOT);
      double lossPerLot = (tickSize > 0) ? dist / tickSize * tickValue : 0;
      double riskMoney = AccountBalance() * RiskPercent / 100;
      double lots = (lossPerLot > 0 && step > 0) ? MathFloor(riskMoney / lossPerLot / step) * step : 0;
      if(lots < minLot) lots = minLot;
      double riskPct = (AccountBalance() > 0) ? lots * lossPerLot / AccountBalance() * 100 : 0;
      if(block == "" && riskPct > MaxRiskPercent)
         block = "min lot would risk " + DoubleToString(riskPct, 1) + "% (> " + DoubleToString(MaxRiskPercent, 0) + "%)";

      int digits = (int)MarketInfo(name, MODE_DIGITS);
      string sideTxt = (dir == 1) ? "BUY" : "SELL";
      string msg = StringFormat("%s %s @ %s | SL %s (%.1f pips) | TP %s (2R) | %.2f lots = %.1f%% risk",
                                base, sideTxt, DoubleToString(entry, digits), DoubleToString(sl, digits),
                                dist / pip, DoubleToString(tp, digits), lots, riskPct);
      if(block != "") { lines[i] = base + ": setup " + sideTxt + " skipped (" + block + ")"; continue; }

      datetime h1 = iTime(name, PERIOD_H1, 0);
      if(lastSignalH1[i] == h1) { lines[i] = base + ": SIGNAL (already sent this hour) " + msg; continue; }
      lastSignalH1[i] = h1;
      lines[i] = base + ": SIGNAL " + msg;
      Fire("Janus signal: " + msg + " | valid ~15 min; check chart & news. You decide.");
   }

   string head = StringFormat("Janus Signals   %s server   UTC %02d:00 %s   open trades %d   today %s%.2f %s%s",
                              TimeToString(TimeCurrent(), TIME_MINUTES), utcHour,
                              inSession ? "(in session)" : "(outside hours)", open,
                              pl >= 0 ? "+" : "", pl, AccountCurrency(),
                              lossHit ? "   DAILY LOSS LIMIT HIT" : "");
   string body = head + "\nSignals only: this indicator cannot trade. You place the orders.\n";
   for(int j = 0; j < ns; j++) body += lines[j] + "\n";
   Comment(body);
}

void Fire(string msg)
{
   if(PopupAlert) Alert(msg);
   if(SoundAlert) PlaySound("alert.wav");
   if(PushNotification) SendNotification(StringSubstr(msg, 0, 255));
   int f = FileOpen("janus\\signals.csv", FILE_READ | FILE_WRITE | FILE_CSV | FILE_ANSI, ',');
   if(f != INVALID_HANDLE)
   {
      FileSeek(f, 0, SEEK_END);
      FileWrite(f, TimeToString(TimeCurrent(), TIME_DATE | TIME_SECONDS), msg);
      FileClose(f);
   }
}
