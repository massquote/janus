//+------------------------------------------------------------------+
//| JanusExecutor.mq4  (Expert Advisor)                             |
//| Places ONE order per user-approved ticket written by Claude to    |
//|   <data>\MQL4\Files\janus\orders\ticket.csv                     |
//| and enforces hard limits Claude cannot change from outside.       |
//|                                                                   |
//| Ticket (one line): id,symbol,side,lots,entry,sl,tp,expires_utc    |
//|   side = BUY or SELL;  expires_utc = YYYY.MM.DD HH:MI:SS          |
//| Close ticket:      id,CLOSE,<order ticket number>                 |
//| Results:  janus\orders\results.csv                              |
//|                                                                   |
//| It never trades by itself, never opens without a stop loss, and   |
//| only touches orders carrying its own magic number.                |
//+------------------------------------------------------------------+
#property copyright "Janus"
#property version   "1.00"
#property strict

input string AllowedSymbols    = "EURUSD,GBPUSD,USDJPY,AUDUSD,USDCAD,USDCHF,NZDUSD";
input double MaxLots           = 0.02;
input double MaxRiskPercent    = 6.0;   // per trade
input int    MaxOpenPositions  = 2;     // user asked for 2 trades at a time (17 Nov 2026)
input double MaxTotalRiskPercent = 8.0; // all open trades together, at their stops
input double MaxEntryDriftPips = 3.0;
input int    MaxSlippagePoints = 20;
input bool   ConfirmInMT4      = false;  // true = also ask Yes/No in MT4 before every order
input int    Magic             = 770077;
// Watchdog: closes Janus's own trades at once when the stop loss isn't doing its job.
input bool   EnableWatchdog        = true;
input double StopBreachPips        = 2.0;  // price beyond the stop by this much, still open -> close
input double EmergencyLossMultiple = 1.5;  // loss beyond 1.5x the planned risk -> close
// News guard (the user asked for it, 17 Nov 2026): before a high-impact event for a trade's currencies
// (janus\news.csv, UTC): >= MinProfitPips in profit -> stop to breakeven, otherwise close.
input bool   EnableNewsGuard       = true;
input int    NewsGuardMinutes      = 30;
input double NewsGuardMinProfitPips = 5.0;

const string TICKET  = "janus\\orders\\ticket.csv";
const string RESULTS = "janus\\orders\\results.csv";

int OnInit()
{
   FolderCreate("janus\\orders");
   EventSetTimer(1);
   Comment("Janus Executor: waiting for approved tickets. Limits: max ", DoubleToString(MaxLots, 2),
           " lots, max ", DoubleToString(MaxRiskPercent, 1), "% risk per trade, max ", MaxOpenPositions,
           " open trades, max ", DoubleToString(MaxTotalRiskPercent, 1), "% total risk, stop loss required.");
   return(INIT_SUCCEEDED);
}

void OnDeinit(const int reason) { EventKillTimer(); Comment(""); }
void OnTick() {}

datetime lastBeat = 0;

// Every 10 s: is the EA alive, can it trade, and what is open (for Claude, no clicking needed).
void Heartbeat()
{
   if(TimeLocal() - lastBeat < 10) return;
   lastBeat = TimeLocal();
   int f = FileOpen("janus\\orders\\heartbeat.csv", FILE_WRITE | FILE_CSV | FILE_ANSI, ',');
   if(f == INVALID_HANDLE) return;
   FileWrite(f, "utc", "autotrading", "watchdog", "balance", "equity", "currency", "max_positions", "max_total_risk_pct", "max_lots", "newsguard");
   FileWrite(f, TimeToString(TimeGMT(), TIME_DATE | TIME_SECONDS), IsTradeAllowed() ? "on" : "off",
             EnableWatchdog ? "on" : "off", AccountBalance(), AccountEquity(), AccountCurrency(),
             MaxOpenPositions, MaxTotalRiskPercent, MaxLots,
             EnableNewsGuard ? IntegerToString(NewsGuardMinutes) + "min/" + DoubleToString(NewsGuardMinProfitPips, 0) + "pips" : "off");
   FileWrite(f, "ticket", "symbol", "side", "lots", "open_price", "sl", "tp", "profit", "by_janus");
   for(int i = 0; i < OrdersTotal(); i++)
      if(OrderSelect(i, SELECT_BY_POS, MODE_TRADES) && OrderType() <= OP_SELL)
         FileWrite(f, OrderTicket(), OrderSymbol(), OrderType() == OP_BUY ? "BUY" : "SELL", OrderLots(),
                   OrderOpenPrice(), OrderStopLoss(), OrderTakeProfit(),
                   OrderProfit() + OrderSwap() + OrderCommission(), OrderMagicNumber() == Magic ? "yes" : "no");
   FileClose(f);
}

void OnTimer()
{
   Heartbeat();
   if(EnableWatchdog) Watchdog();
   if(EnableNewsGuard) NewsGuard();
   if(!FileIsExist(TICKET)) return;
   int f = FileOpen(TICKET, FILE_READ | FILE_TXT | FILE_ANSI);
   if(f == INVALID_HANDLE) return;
   string line = FileReadString(f);
   FileClose(f);
   FileDelete(TICKET);                       // a ticket is used once, whatever happens
   string p[];
   int n = StringSplit(line, ',', p);
   for(int i = 0; i < n; i++) { StringTrimLeft(p[i]); StringTrimRight(p[i]); }
   if(n >= 3 && p[1] == "CLOSE") { DoClose(p[0], (int)StringToInteger(p[2])); return; }
   if(n < 8) { Result(n > 0 ? p[0] : "?", "REJECTED", "malformed ticket: " + line, 0); return; }
   DoOpen(p[0], p[1], p[2], StringToDouble(p[3]), StringToDouble(p[4]),
          StringToDouble(p[5]), StringToDouble(p[6]), StringToTime(p[7]));
}

//----------------------------------------------------------------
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

bool Allowed(string base)
{
   string a[];
   int n = StringSplit(AllowedSymbols, ',', a);
   for(int i = 0; i < n; i++) { StringTrimLeft(a[i]); StringTrimRight(a[i]); if(a[i] == base) return(true); }
   return(false);
}

// Money each open trade would still lose if its stop is hit (0 once the stop is at or past breakeven).
double OpenRiskMoney()
{
   double total = 0;
   for(int i = 0; i < OrdersTotal(); i++)
   {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_TRADES) || OrderType() > OP_SELL) continue;
      string s = OrderSymbol();
      double ts = MarketInfo(s, MODE_TICKSIZE), tv = MarketInfo(s, MODE_TICKVALUE);
      if(ts <= 0) continue;
      double sl = OrderStopLoss();
      if(sl == 0) { total += AccountBalance(); continue; }  // no stop = unlimited risk: blocks new trades
      double dist = (OrderType() == OP_BUY) ? OrderOpenPrice() - sl : sl - OrderOpenPrice();
      if(dist > 0) total += OrderLots() * dist / ts * tv;
   }
   return(total);
}

int OpenTrades()
{
   int c = 0;
   for(int i = 0; i < OrdersTotal(); i++)
      if(OrderSelect(i, SELECT_BY_POS, MODE_TRADES) && OrderType() <= OP_SELL) c++;
   return(c);
}

void Result(string id, string status, string detail, int ticket)
{
   int f = FileOpen(RESULTS, FILE_READ | FILE_WRITE | FILE_CSV | FILE_ANSI, ',');
   if(f != INVALID_HANDLE)
   {
      FileSeek(f, 0, SEEK_END);
      FileWrite(f, TimeToString(TimeGMT(), TIME_DATE | TIME_SECONDS), id, status, ticket, detail);
      FileClose(f);
   }
   Print("Janus ", id, " ", status, " ", detail);
}

//----------------------------------------------------------------
void DoOpen(string id, string base, string side, double lots, double entry, double sl, double tp, datetime expires)
{
   string name = Resolve(base);
   if(!Allowed(base) || name == "") { Result(id, "REJECTED", base + " is not an allowed symbol", 0); return; }
   if(side != "BUY" && side != "SELL") { Result(id, "REJECTED", "side must be BUY or SELL", 0); return; }
   if(expires == 0 || TimeGMT() > expires) { Result(id, "REJECTED", "ticket expired", 0); return; }
   if(!IsTradeAllowed()) { Result(id, "REJECTED", "AutoTrading is off in MT4", 0); return; }
   if(OpenTrades() >= MaxOpenPositions) { Result(id, "REJECTED", "max open trades (" + IntegerToString(MaxOpenPositions) + ") reached", 0); return; }
   for(int k = 0; k < OrdersTotal(); k++)
      if(OrderSelect(k, SELECT_BY_POS, MODE_TRADES) && OrderType() <= OP_SELL && OrderSymbol() == name)
      { Result(id, "REJECTED", "a " + base + " trade is already open", 0); return; }

   int digits = (int)MarketInfo(name, MODE_DIGITS);
   double pip = MarketInfo(name, MODE_POINT) * ((digits == 3 || digits == 5) ? 10 : 1);
   double step = MarketInfo(name, MODE_LOTSTEP), minLot = MarketInfo(name, MODE_MINLOT);
   lots = MathFloor(lots / step + 1e-9) * step;
   if(lots < minLot || lots > MaxLots) { Result(id, "REJECTED", "lots " + DoubleToString(lots, 2) + " outside " + DoubleToString(minLot, 2) + ".." + DoubleToString(MaxLots, 2), 0); return; }
   if(sl <= 0 || tp <= 0) { Result(id, "REJECTED", "stop loss and take profit are required", 0); return; }

   RefreshRates();
   bool buy = (side == "BUY");
   double price = buy ? MarketInfo(name, MODE_ASK) : MarketInfo(name, MODE_BID);
   if(buy && !(sl < price && tp > price)) { Result(id, "REJECTED", "BUY needs SL below and TP above price", 0); return; }
   if(!buy && !(sl > price && tp < price)) { Result(id, "REJECTED", "SELL needs SL above and TP below price", 0); return; }
   if(MathAbs(price - entry) > MaxEntryDriftPips * pip)
   { Result(id, "REJECTED", "price moved " + DoubleToString(MathAbs(price - entry) / pip, 1) + " pips from the plan", 0); return; }

   double tickSize = MarketInfo(name, MODE_TICKSIZE), tickValue = MarketInfo(name, MODE_TICKVALUE);
   double riskMoney = lots * MathAbs(price - sl) / tickSize * tickValue;
   double riskPct = riskMoney / AccountBalance() * 100;
   if(riskPct > MaxRiskPercent) { Result(id, "REJECTED", "risk " + DoubleToString(riskPct, 1) + "% exceeds " + DoubleToString(MaxRiskPercent, 1) + "%", 0); return; }
   double openRisk = OpenRiskMoney();
   double totalPct = (openRisk + riskMoney) / AccountBalance() * 100;
   if(totalPct > MaxTotalRiskPercent)
   { Result(id, "REJECTED", "total risk would be " + DoubleToString(totalPct, 1) + "% (open trades " +
            DoubleToString(openRisk / AccountBalance() * 100, 1) + "% + this " + DoubleToString(riskPct, 1) +
            "%) > " + DoubleToString(MaxTotalRiskPercent, 1) + "%", 0); return; }

   sl = NormalizeDouble(sl, digits); tp = NormalizeDouble(tp, digits);
   string summary = StringFormat("%s %s %.2f lots @ %s SL %s TP %s (risk %.2f %s = %.1f%%)", side, base, lots,
                                 DoubleToString(price, digits), DoubleToString(sl, digits), DoubleToString(tp, digits),
                                 riskMoney, AccountCurrency(), riskPct);
   if(ConfirmInMT4 && MessageBox("Place this order?\n\n" + summary, "Janus order " + id, MB_YESNO | MB_ICONQUESTION) != IDYES)
   { Result(id, "DECLINED", "declined in MT4: " + summary, 0); return; }

   int type = buy ? OP_BUY : OP_SELL;
   int t = OrderSend(name, type, lots, price, MaxSlippagePoints, sl, tp, "Janus " + id, Magic, 0, clrNONE);
   if(t < 0)
   {
      int err = GetLastError();
      // Some accounts refuse stops on the opening order: open, then add them at once.
      if(err == 130 || err == 147)
      {
         t = OrderSend(name, type, lots, price, MaxSlippagePoints, 0, 0, "Janus " + id, Magic, 0, clrNONE);
         if(t >= 0 && !(OrderSelect(t, SELECT_BY_TICKET) && OrderModify(t, OrderOpenPrice(), sl, tp, 0, clrNONE)))
         {
            int e2 = GetLastError();
            bool closed = OrderSelect(t, SELECT_BY_TICKET) &&
                          OrderClose(t, OrderLots(), buy ? MarketInfo(name, MODE_BID) : MarketInfo(name, MODE_ASK), MaxSlippagePoints, clrNONE);
            Result(id, "FAILED", "could not set stop loss (error " + IntegerToString(e2) + "); position " +
                   (closed ? "closed immediately" : "STILL OPEN WITHOUT STOP - CHECK MT4 NOW"), t);
            return;
         }
      }
      if(t < 0) { Result(id, "FAILED", "OrderSend error " + IntegerToString(err == 130 || err == 147 ? GetLastError() : err), 0); return; }
   }
   // remember the plan so the watchdog can restore the stop and know the intended risk
   GlobalVariableSet("JANUS_sl_" + IntegerToString(t), sl);
   GlobalVariableSet("JANUS_risk_" + IntegerToString(t), riskMoney);
   Result(id, "FILLED", summary, t);
}

//---------------------------------------------------------------- news guard
datetime lastNewsCheck = 0;

void NewsGuard()
{
   if(TimeLocal() - lastNewsCheck < 10) return;
   lastNewsCheck = TimeLocal();
   int f = FileOpen("janus\\news.csv", FILE_READ | FILE_TXT | FILE_ANSI);
   if(f == INVALID_HANDLE) return;
   datetime times[]; string curs[], titles[];
   int n = 0;
   while(!FileIsEnding(f))
   {
      string row = FileReadString(f), p[];
      if(StringGetCharacter(row, 0) == '#' || StringSplit(row, ',', p) < 2) continue;
      datetime t = StringToTime(p[0]);
      if(t == 0) continue;
      ArrayResize(times, n + 1); ArrayResize(curs, n + 1); ArrayResize(titles, n + 1);
      times[n] = t; curs[n] = p[1]; titles[n] = (ArraySize(p) > 2) ? p[2] : "";
      StringTrimLeft(curs[n]); StringTrimRight(curs[n]);
      n++;
   }
   FileClose(f);
   datetime now = TimeGMT();

   for(int i = OrdersTotal() - 1; i >= 0; i--)
   {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_TRADES) || OrderMagicNumber() != Magic || OrderType() > OP_SELL) continue;
      int t = OrderTicket();
      string sym = OrderSymbol(), c1 = StringSubstr(sym, 0, 3), c2 = StringSubstr(sym, 3, 3);
      for(int e = 0; e < n; e++)
      {
         double minsAhead = (double)(times[e] - now) / 60.0;
         if(minsAhead < 0 || minsAhead > NewsGuardMinutes) continue;
         if(curs[e] != c1 && curs[e] != c2) continue;
         string key = "JANUS_ng_" + IntegerToString(t) + "_" + IntegerToString((long)times[e]);
         if(GlobalVariableCheck(key)) continue;        // already handled for this event
         GlobalVariableSet(key, 1);

         int digits = (int)MarketInfo(sym, MODE_DIGITS);
         double pip = MarketInfo(sym, MODE_POINT) * ((digits == 3 || digits == 5) ? 10 : 1);
         bool buy = (OrderType() == OP_BUY);
         RefreshRates();
         double px = buy ? MarketInfo(sym, MODE_BID) : MarketInfo(sym, MODE_ASK);
         double pips = (buy ? px - OrderOpenPrice() : OrderOpenPrice() - px) / pip;
         string ev = curs[e] + " " + titles[e] + " at " + TimeToString(times[e], TIME_MINUTES) + " UTC";
         string msg;
         if(pips >= NewsGuardMinProfitPips)
         {
            double be = NormalizeDouble(OrderOpenPrice(), digits);
            bool already = buy ? (OrderStopLoss() >= be) : (OrderStopLoss() > 0 && OrderStopLoss() <= be);
            if(already) msg = "stop already at/beyond breakeven; no change";
            else if(OrderModify(t, OrderOpenPrice(), be, OrderTakeProfit(), 0, clrNONE))
            {
               GlobalVariableSet("JANUS_sl_" + IntegerToString(t), be);
               msg = "+" + DoubleToString(pips, 1) + " pips: stop moved to breakeven " + DoubleToString(be, digits);
            }
            else msg = "+" + DoubleToString(pips, 1) + " pips but moving the stop failed (error " + IntegerToString(GetLastError()) + ")";
            Result("newsguard", "NEWS_GUARD", "#" + IntegerToString(t) + " " + sym + " before " + ev + ": " + msg, t);
         }
         else
         {
            bool ok = OrderClose(t, OrderLots(), px, MaxSlippagePoints, clrNONE);
            msg = DoubleToString(pips, 1) + " pips (< +" + DoubleToString(NewsGuardMinProfitPips, 0) + "): " +
                  (ok ? "closed before the news" : "close FAILED (error " + IntegerToString(GetLastError()) + ") - CLOSE IT MANUALLY");
            Result("newsguard", ok ? "NEWS_GUARD_CLOSE" : "NEWS_GUARD_FAILED", "#" + IntegerToString(t) + " " + sym + " before " + ev + ": " + msg, t);
         }
         string note = "Janus news guard: " + sym + " #" + IntegerToString(t) + " before " + ev + " -> " + msg;
         Alert(note);
         SendNotification(StringSubstr(note, 0, 255));
         break;  // one action per trade per check
      }
   }
}

//---------------------------------------------------------------- watchdog
void Emergency(int ticket, string why)
{
   if(!OrderSelect(ticket, SELECT_BY_TICKET) || OrderCloseTime() != 0) return;
   RefreshRates();
   string sym = OrderSymbol();
   double px = (OrderType() == OP_BUY) ? MarketInfo(sym, MODE_BID) : MarketInfo(sym, MODE_ASK);
   bool ok = OrderClose(ticket, OrderLots(), px, MaxSlippagePoints * 3, clrNONE);
   string msg = "Janus WATCHDOG " + (ok ? "closed" : "FAILED to close") + " #" + IntegerToString(ticket) + " " + sym +
                ": " + why + (ok ? "" : " (error " + IntegerToString(GetLastError()) + ") - CLOSE IT MANUALLY NOW");
   Result("watchdog", ok ? "EMERGENCY_CLOSE" : "EMERGENCY_FAILED", msg, ticket);
   Alert(msg);
   SendNotification(StringSubstr(msg, 0, 255));
   if(ok) { GlobalVariableDel("JANUS_sl_" + IntegerToString(ticket)); GlobalVariableDel("JANUS_risk_" + IntegerToString(ticket)); }
}

void Watchdog()
{
   for(int i = OrdersTotal() - 1; i >= 0; i--)
   {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_TRADES) || OrderMagicNumber() != Magic || OrderType() > OP_SELL) continue;
      int t = OrderTicket();
      string sym = OrderSymbol();
      int digits = (int)MarketInfo(sym, MODE_DIGITS);
      double pip = MarketInfo(sym, MODE_POINT) * ((digits == 3 || digits == 5) ? 10 : 1);
      bool buy = (OrderType() == OP_BUY);
      double sl = OrderStopLoss();
      string key = IntegerToString(t);

      // 1. no stop loss: restore the planned one, or close
      if(sl == 0)
      {
         double planned = GlobalVariableCheck("JANUS_sl_" + key) ? GlobalVariableGet("JANUS_sl_" + key) : 0;
         if(planned > 0 && OrderModify(t, OrderOpenPrice(), planned, OrderTakeProfit(), 0, clrNONE))
         {
            Result("watchdog", "STOP_RESTORED", "stop loss was missing on #" + key + "; restored to " + DoubleToString(planned, digits), t);
            continue;
         }
         Emergency(t, "the position had no stop loss and it could not be restored");
         continue;
      }

      // 2. price beyond the stop but the position is still open
      double px = buy ? MarketInfo(sym, MODE_BID) : MarketInfo(sym, MODE_ASK);
      double beyond = buy ? (sl - px) : (px - sl);
      if(beyond >= StopBreachPips * pip)
      {
         Emergency(t, "price is " + DoubleToString(beyond / pip, 1) + " pips past the stop loss but the stop did not trigger");
         continue;
      }

      // 3. loss far beyond the planned risk (gap, slippage)
      double loss = -(OrderProfit() + OrderSwap() + OrderCommission());
      double planRisk = GlobalVariableCheck("JANUS_risk_" + key) ? GlobalVariableGet("JANUS_risk_" + key) : 0;
      if(planRisk > 0 && loss > planRisk * EmergencyLossMultiple)
         Emergency(t, "loss " + DoubleToString(loss, 2) + " is over " + DoubleToString(EmergencyLossMultiple, 1) +
                      "x the planned risk " + DoubleToString(planRisk, 2));
   }
}

void DoClose(string id, int ticket)
{
   if(!OrderSelect(ticket, SELECT_BY_TICKET) || OrderCloseTime() != 0)
   { Result(id, "REJECTED", "no open order " + IntegerToString(ticket), 0); return; }
   if(OrderMagicNumber() != Magic)
   { Result(id, "REJECTED", "order " + IntegerToString(ticket) + " was not opened by Janus; close it yourself", 0); return; }
   if(!IsTradeAllowed()) { Result(id, "REJECTED", "AutoTrading is off in MT4", 0); return; }
   RefreshRates();
   double px = (OrderType() == OP_BUY) ? MarketInfo(OrderSymbol(), MODE_BID) : MarketInfo(OrderSymbol(), MODE_ASK);
   if(OrderClose(ticket, OrderLots(), px, MaxSlippagePoints, clrNONE))
      Result(id, "CLOSED", "closed order " + IntegerToString(ticket) + " at " + DoubleToString(px, (int)MarketInfo(OrderSymbol(), MODE_DIGITS)), ticket);
   else
      Result(id, "FAILED", "close error " + IntegerToString(GetLastError()), ticket);
}
