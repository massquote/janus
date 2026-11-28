//+------------------------------------------------------------------+
//| JanusExport.mq4                                                 |
//| Writes candles, symbol details and account size to CSV so Claude  |
//| can analyse trends. It is an INDICATOR: MT4 does not allow         |
//| indicators to place, modify or close orders, so it cannot trade.  |
//| Output: <data folder>\MQL4\Files\janus\                         |
//+------------------------------------------------------------------+
#property copyright "Janus"
#property version   "1.00"
#property strict
#property indicator_chart_window
#property indicator_plots 0

input string Symbols         = "EURUSD,GBPUSD,USDJPY,AUDUSD,USDCAD,USDCHF,NZDUSD";
input string Timeframes      = "M15,H1,H4,D1";
input int    BarsToExport    = 400;
input int    IntervalSeconds = 60;

int OnInit()
{
   FolderCreate("janus");
   EventSetTimer(MathMax(10, IntervalSeconds));
   Export();
   return(INIT_SUCCEEDED);
}

void OnDeinit(const int reason) { EventKillTimer(); }
void OnTimer() { Export(); }

int OnCalculate(const int rates_total, const int prev_calculated, const datetime &time[],
                const double &open[], const double &high[], const double &low[],
                const double &close[], const long &tick_volume[], const long &volume[],
                const int &spread[])
{
   return(rates_total);
}

// Broker symbols may carry a suffix (EURUSD.a, EURUSD+); find the one for a base name.
string Resolve(string base)
{
   if(MarketInfo(base, MODE_DIGITS) > 0) return(base);
   for(int pass = 0; pass < 2; pass++)
   {
      bool selected = (pass == 0);
      for(int i = 0; i < SymbolsTotal(selected); i++)
      {
         string s = SymbolName(i, selected);
         if(StringFind(s, base) == 0) return(s);
      }
   }
   return("");
}

int ToPeriod(string tf)
{
   if(tf == "M1")  return(PERIOD_M1);
   if(tf == "M5")  return(PERIOD_M5);
   if(tf == "M15") return(PERIOD_M15);
   if(tf == "M30") return(PERIOD_M30);
   if(tf == "H1")  return(PERIOD_H1);
   if(tf == "H4")  return(PERIOD_H4);
   if(tf == "D1")  return(PERIOD_D1);
   if(tf == "W1")  return(PERIOD_W1);
   return(0);
}

void Export()
{
   string syms[], tfs[];
   int ns = StringSplit(Symbols, ',', syms);
   int nt = StringSplit(Timeframes, ',', tfs);

   // symbol details for position sizing
   int info = FileOpen("janus\\symbols.csv", FILE_WRITE | FILE_CSV | FILE_ANSI, ',');
   if(info != INVALID_HANDLE)
      FileWrite(info, "base", "symbol", "digits", "point", "bid", "ask", "spread_points",
                "tick_value", "tick_size", "min_lot", "lot_step", "max_lot", "contract_size");

   for(int i = 0; i < ns; i++)
   {
      string base = syms[i];
      StringTrimLeft(base); StringTrimRight(base);
      string name = Resolve(base);
      if(name == "") continue;
      SymbolSelect(name, true);

      if(info != INVALID_HANDLE)
         FileWrite(info, base, name, (int)MarketInfo(name, MODE_DIGITS), MarketInfo(name, MODE_POINT),
                   MarketInfo(name, MODE_BID), MarketInfo(name, MODE_ASK), (int)MarketInfo(name, MODE_SPREAD),
                   MarketInfo(name, MODE_TICKVALUE), MarketInfo(name, MODE_TICKSIZE),
                   MarketInfo(name, MODE_MINLOT), MarketInfo(name, MODE_LOTSTEP),
                   MarketInfo(name, MODE_MAXLOT), MarketInfo(name, MODE_LOTSIZE));

      for(int j = 0; j < nt; j++)
      {
         string tf = tfs[j];
         StringTrimLeft(tf); StringTrimRight(tf);
         int period = ToPeriod(tf);
         if(period == 0) continue;
         MqlRates rates[];
         int n = CopyRates(name, period, 0, BarsToExport, rates);  // oldest first
         if(n <= 0) continue;  // history still downloading; next timer tick will retry
         int f = FileOpen("janus\\" + base + "_" + tf + ".csv", FILE_WRITE | FILE_CSV | FILE_ANSI, ',');
         if(f == INVALID_HANDLE) continue;
         FileWrite(f, "time", "open", "high", "low", "close", "tick_volume");
         int digits = (int)MarketInfo(name, MODE_DIGITS);
         for(int k = 0; k < n; k++)
            FileWrite(f, TimeToString(rates[k].time, TIME_DATE | TIME_MINUTES),
                      DoubleToString(rates[k].open, digits), DoubleToString(rates[k].high, digits),
                      DoubleToString(rates[k].low, digits), DoubleToString(rates[k].close, digits),
                      (long)rates[k].tick_volume);
         FileClose(f);
      }
   }
   if(info != INVALID_HANDLE) FileClose(info);

   int acc = FileOpen("janus\\account.csv", FILE_WRITE | FILE_CSV | FILE_ANSI, ',');
   if(acc != INVALID_HANDLE)
   {
      FileWrite(acc, "balance", "equity", "currency", "leverage", "server_time", "server_gmt_offset_s", "exported_local");
      FileWrite(acc, AccountBalance(), AccountEquity(), AccountCurrency(), AccountLeverage(),
                TimeToString(TimeCurrent(), TIME_DATE | TIME_SECONDS), (long)(TimeCurrent() - TimeGMT()),
                TimeToString(TimeLocal(), TIME_DATE | TIME_SECONDS));
      FileClose(acc);
   }
}
