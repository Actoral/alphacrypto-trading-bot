//+------------------------------------------------------------------+
//| AlphaCryptoBridge.mq5                                            |
//| MetaTrader 5 Expert Advisor — polls crypto_quant HTTP bridge.    |
//|                                                                  |
//| Install:                                                         |
//|   1. Copy this file to MQL5/Experts/                             |
//|   2. Allow WebRequest URL in MT5: Tools → Options → Expert Advisors
//|      Add: http://127.0.0.1:8083  (or your host)                  |
//|   3. Attach EA to a chart; set BridgeUrl + BridgeToken           |
//|                                                                  |
//| Note: Official MetaTrader5 Python package is Windows-only.       |
//| This EA is the supported macOS/Linux integration path.           |
//| Crypto CFDs on many MT brokers have wide spreads — use paper.    |
//+------------------------------------------------------------------+
#property copyright "crypto_quant_system"
#property version   "1.00"
#property strict

input string BridgeUrl   = "http://127.0.0.1:8083";
input string BridgeToken = "CHANGE_ME";
input int    PollSeconds = 5;
input double LotSize     = 0.01;
input bool   ExecuteTrades = false;  // false = log only

datetime lastPoll = 0;

//+------------------------------------------------------------------+
int OnInit()
  {
   EventSetTimer(PollSeconds);
   Print("AlphaCryptoBridge started. ExecuteTrades=", ExecuteTrades);
   return(INIT_SUCCEEDED);
  }

void OnDeinit(const int reason)
  {
   EventKillTimer();
  }

void OnTimer()
  {
   PollBridge();
  }

//+------------------------------------------------------------------+
void PollBridge()
  {
   string url = BridgeUrl + "/api/mt/signals/pending?token=" + BridgeToken;
   char   post[];
   char   result[];
   string headers = "Content-Type: application/json\r\n";
   string result_headers;
   int    timeout = 5000;

   ResetLastError();
   int code = WebRequest("GET", url, headers, timeout, post, result, result_headers);
   if(code == -1)
     {
      Print("WebRequest failed. Enable URL in Tools→Options→Expert Advisors. err=", GetLastError());
      return;
     }
   string body = CharArrayToString(result);
   // Minimal JSON scrape: look for "id":"mt_..." and side/symbol
   // Production: use a proper JSON parser library.
   if(StringFind(body, "\"id\"") < 0)
      return;

   // Parse first pending id / side / symbol with simple finds
   string id = ExtractJsonString(body, "id");
   string side = ExtractJsonString(body, "side");
   string symbol = ExtractJsonString(body, "symbol");
   if(id == "" || side == "")
      return;

   Print("Bridge signal id=", id, " side=", side, " symbol=", symbol);

   if(ExecuteTrades)
     {
      // Map BTC-USD → broker symbol if needed (user must set chart symbol)
      string tradeSym = Symbol();
      if(side == "long")
         OpenBuy(tradeSym);
      else if(side == "short")
         CloseOrSell(tradeSym);
     }

   AckSignal(id);
  }

//+------------------------------------------------------------------+
void AckSignal(string id)
  {
   string url = BridgeUrl + "/api/mt/signals/ack";
   string json = StringFormat("{\"token\":\"%s\",\"id\":\"%s\",\"status\":\"acked\"}", BridgeToken, id);
   char post[];
   StringToCharArray(json, post, 0, WHOLE_ARRAY, CP_UTF8);
   // strip trailing null from StringToCharArray
   ArrayResize(post, ArraySize(post) - 1);
   char result[];
   string headers = "Content-Type: application/json\r\n";
   string result_headers;
   WebRequest("POST", url, headers, 5000, post, result, result_headers);
  }

//+------------------------------------------------------------------+
void OpenBuy(string sym)
  {
   MqlTradeRequest req;
   MqlTradeResult  res;
   ZeroMemory(req);
   ZeroMemory(res);
   req.action = TRADE_ACTION_DEAL;
   req.symbol = sym;
   req.volume = LotSize;
   req.type   = ORDER_TYPE_BUY;
   req.price  = SymbolInfoDouble(sym, SYMBOL_ASK);
   req.deviation = 20;
   req.magic = 20260711;
   if(!OrderSend(req, res))
      Print("Buy failed ", res.retcode);
   else
      Print("Buy ok ticket=", res.order);
  }

void CloseOrSell(string sym)
  {
   // Close any open long on this symbol
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong ticket = PositionGetTicket(i);
      if(!PositionSelectByTicket(ticket))
         continue;
      if(PositionGetString(POSITION_SYMBOL) != sym)
         continue;
      if(PositionGetInteger(POSITION_TYPE) != POSITION_TYPE_BUY)
         continue;
      MqlTradeRequest req;
      MqlTradeResult  res;
      ZeroMemory(req);
      ZeroMemory(res);
      req.action = TRADE_ACTION_DEAL;
      req.position = ticket;
      req.symbol = sym;
      req.volume = PositionGetDouble(POSITION_VOLUME);
      req.type = ORDER_TYPE_SELL;
      req.price = SymbolInfoDouble(sym, SYMBOL_BID);
      req.deviation = 20;
      req.magic = 20260711;
      OrderSend(req, res);
     }
  }

//+------------------------------------------------------------------+
string ExtractJsonString(string json, string key)
  {
   string pat = "\"" + key + "\"";
   int p = StringFind(json, pat);
   if(p < 0)
      return "";
   int colon = StringFind(json, ":", p);
   if(colon < 0)
      return "";
   int q1 = StringFind(json, "\"", colon);
   if(q1 < 0)
      return "";
   int q2 = StringFind(json, "\"", q1 + 1);
   if(q2 < 0)
      return "";
   return StringSubstr(json, q1 + 1, q2 - q1 - 1);
  }
//+------------------------------------------------------------------+
