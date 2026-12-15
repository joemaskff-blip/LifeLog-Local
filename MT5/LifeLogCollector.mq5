#property strict
#property version "1.00"
#property description "LifeLog read-only transaction recorder. Fixed local FILE_COMMON spool only."

input string SourceAlias = "mt5_local";
input string CaptureSymbol = "";   // exact, one explicitly chosen instrument
input bool CaptureClosedBars = true;
#define QUEUE_LIMIT 512
#define FLUSH_LIMIT 64
string base, epoch, local_lock;
int handle_lock = INVALID_HANDLE;
int head = 0, queued = 0, sequence = 1;
bool lost = false, was_connected = false;
long last_deal_observation = 0, last_bar_observation = 0;
ulong next_bar_poll = 0;
string bar_cache[9];
long latest_open[3];
bool series_not_ready[3];
struct Pending { ulong deal; string line; };
Pending queue[QUEUE_LIMIT];

bool SafeToken(const string value,const bool alias)
{
   int n=StringLen(value);
   if(n<1 || n>32) return false;
   for(int i=0;i<n;i++)
   {
      ushort c=StringGetCharacter(value,i);
      bool letter=((c>='a' && c<='z') || (c>='A' && c<='Z'));
      if(i==0 && alias && !letter) return false;
      if(!letter && !(c>='0' && c<='9') && c!='_' && c!='-' && (alias || (c!='.' && c!='#'))) return false;
   }
   return true;
}
string U64(const ulong x) { return StringFormat("%I64u",x); }
string I64(const long x) { return StringFormat("%I64d",x); }
long Observed()
{
   // TimeGMT() is second precision with a host clock dependency; round UP
   // to the end of that observed second, never to an earlier instant.
   long now=(long)TimeGMT();
   return now>0 ? now*1000+999 : 0;
}
string Gap(const string code) { return "G\t"+code+"\t"+I64(Observed()); }
bool Add(const ulong deal,const string line)
{
   if(queued>=QUEUE_LIMIT) { lost=true; return false; }
   int slot=(head+queued)%QUEUE_LIMIT;
   queue[slot].deal=deal;
   queue[slot].line=line;
   queued++;
   return true;
}

string ReadDeal(const ulong id)
{
   if(!HistoryDealSelect(id)) return Gap("deal_unreadable");
   string sym=HistoryDealGetString(id,DEAL_SYMBOL);
   if(sym!=CaptureSymbol) return "";
   ENUM_DEAL_TYPE type=(ENUM_DEAL_TYPE)HistoryDealGetInteger(id,DEAL_TYPE);
   if(type!=DEAL_TYPE_BUY && type!=DEAL_TYPE_SELL) return "";
   ulong order=(ulong)HistoryDealGetInteger(id,DEAL_ORDER);
   ulong pos=(ulong)HistoryDealGetInteger(id,DEAL_POSITION_ID);
   long effective=HistoryDealGetInteger(id,DEAL_TIME_MSC);
   double volume=HistoryDealGetDouble(id,DEAL_VOLUME);
   double price=HistoryDealGetDouble(id,DEAL_PRICE);
   if(order==0 || pos==0 || effective<=0 || !MathIsValidNumber(volume) || !MathIsValidNumber(price) || volume<=0 || price<=0 || volume>=1e15 || price>=1e15)
      return Gap("deal_fields_unreadable");
   ENUM_DEAL_ENTRY e=(ENUM_DEAL_ENTRY)HistoryDealGetInteger(id,DEAL_ENTRY);
   string entry=e==DEAL_ENTRY_IN ? "in" : e==DEAL_ENTRY_OUT ? "out" : e==DEAL_ENTRY_INOUT ? "inout" : e==DEAL_ENTRY_OUT_BY ? "out_by" : "";
   if(entry=="") return Gap("deal_fields_unreadable");
   ENUM_DEAL_REASON why=(ENUM_DEAL_REASON)HistoryDealGetInteger(id,DEAL_REASON);
   string reason=why==DEAL_REASON_SL ? "stop_loss" : why==DEAL_REASON_TP ? "take_profit" :
      (why==DEAL_REASON_CLIENT || why==DEAL_REASON_MOBILE || why==DEAL_REASON_WEB) ? "manual" : "";
   // Time of the delayed history read, NOT of the callback, effective time
   // or terminal send. A late/newer revision cannot be backdated.
   long seen=Observed();
   if(seen<=0 || seen<last_deal_observation) return Gap("host_clock_regressed");
   last_deal_observation=seen;
   return "D\t"+U64(id)+"\t"+U64(order)+"\t"+U64(pos)+"\t"+sym+"\t"+I64(effective)+"\t"+I64(seen)
     +"\t"+(type==DEAL_TYPE_BUY ? "buy" : "sell")+"\t"+entry+"\t"+DoubleToString(volume,10)
     +"\t"+DoubleToString(price,10)+"\t"+reason;
}

void OnTradeTransaction(const MqlTradeTransaction &trans,
                        const MqlTradeRequest &request,
                        const MqlTradeResult &result)
{
   // Avoid blocking (including file or history I/O) in the native callback.
   if(trans.symbol!="" && trans.symbol!=CaptureSymbol) return;
   if(trans.type==TRADE_TRANSACTION_DEAL_ADD || trans.type==TRADE_TRANSACTION_DEAL_UPDATE)
   {
      if(trans.deal!=0) Add(trans.deal,"");
      else Add(0,Gap("deal_reference_missing"));
   }
   else if(trans.type==TRADE_TRANSACTION_DEAL_DELETE) Add(0,Gap("broker_removed_history"));
   else if(trans.symbol==CaptureSymbol && (trans.type==TRADE_TRANSACTION_ORDER_ADD ||
           trans.type==TRADE_TRANSACTION_ORDER_UPDATE || trans.type==TRADE_TRANSACTION_ORDER_DELETE ||
           trans.type==TRADE_TRANSACTION_POSITION))
   {
      string kind=trans.type==TRADE_TRANSACTION_ORDER_ADD ? "order_add" : trans.type==TRADE_TRANSACTION_ORDER_UPDATE ?
        "order_update" : trans.type==TRADE_TRANSACTION_ORDER_DELETE ? "order_delete" : "position";
      if(!MathIsValidNumber(trans.price_sl) || !MathIsValidNumber(trans.price_tp) ||
         MathAbs(trans.price_sl)>=1e15 || MathAbs(trans.price_tp)>=1e15)
      {
         Add(0,Gap("snapshot_fields_unreadable"));
         return;
      }
      // Preserve raw callback evidence, not a synthesized submission, SL/TP
      // revision, or effective time. Position here is NOT DEAL_POSITION_ID.
      Add(0,"S\t"+kind+"\t"+trans.symbol+"\t"+U64(trans.order)+"\t"+U64(trans.position)+"\t"+
           I64(Observed())+"\t"+DoubleToString(trans.price_sl,10)+"\t"+DoubleToString(trans.price_tp,10));
   }
}

void Flush()
{
   int take=queued < FLUSH_LIMIT ? queued : FLUSH_LIMIT;
   if(take==0 && !lost) return;
   string body="";
   int count=0;
   if(lost) { body=Gap("local_queue_overflow")+"\r\n"; count++; }
   for(int i=0;i<take;i++)
   {
      int slot=(head+i)%QUEUE_LIMIT;
      // Cache the first successful read in memory. A failed file publish
      // cannot shift the known observation time on retry.
      if(queue[slot].deal!=0)
      {
         queue[slot].line=ReadDeal(queue[slot].deal);
         queue[slot].deal=0;
      }
      if(queue[slot].line!="") { body+=queue[slot].line+"\r\n"; count++; }
   }
   if(count>0)
   {
      string stem=base+epoch+"-"+IntegerToString(sequence,10,'0');
      int h=FileOpen(stem+".pending",FILE_WRITE|FILE_TXT|FILE_ANSI|FILE_COMMON,0,CP_UTF8);
      if(h==INVALID_HANDLE) return;
      string raw="LIFELOG-MT5-1\t"+SourceAlias+"\t"+CaptureSymbol+"\t"+epoch+"\t"+IntegerToString(sequence)+"\t"+
        IntegerToString(count)+"\r\n"+body+"END\t"+IntegerToString(count)+"\r\n";
      uint written=FileWriteString(h,raw);
      FileFlush(h);
      FileClose(h);
      if(written!=(uint)StringLen(raw) || !FileMove(stem+".pending",FILE_COMMON,stem+".llmt5",FILE_COMMON)) return;
      sequence++;
   }
   head=(head+take)%QUEUE_LIMIT;
   queued-=take;
   lost=false;
}
int OnInit()
{
   // Terminal tester time is simulated broker time, not an observation clock.
   if(MQLInfoInteger(MQL_TESTER) || !SafeToken(SourceAlias,true) || !SafeToken(CaptureSymbol,false)) return INIT_PARAMETERS_INCORRECT;
   FolderCreate("LifeLogMT5",FILE_COMMON);
   base="LifeLogMT5\\"+SourceAlias+"-";
   local_lock=base+"collector.lock";
   // No FILE_SHARE flags: refuse a second writer for this alias.
   handle_lock=FileOpen(local_lock,FILE_READ|FILE_WRITE|FILE_BIN|FILE_COMMON);
   if(handle_lock==INVALID_HANDLE) return INIT_FAILED;
   MathSrand((int)(GetMicrosecondCount()+GetTickCount()));
   epoch=StringFormat("%I64x%08x",(long)TimeGMT(),(uint)(MathRand()*32768+MathRand()));
   was_connected=(bool)TerminalInfoInteger(TERMINAL_CONNECTED);
   Add(0,Gap("collector_started_history_unverified"));
   if(!was_connected) Add(0,Gap("terminal_disconnected"));
   if(!EventSetTimer(1)) { FileClose(handle_lock); handle_lock=INVALID_HANDLE; return INIT_FAILED; }
   return INIT_SUCCEEDED;
}

bool ValidPrice(const double value)
{
   return MathIsValidNumber(value) && value>0 && value<1e15;
}
void CollectFrame(const ENUM_TIMEFRAMES frame,const string code,const int slot)
{
   MqlRates rates[3];
   // Position zero is unclosed. Read only the three most recent closed
   // bars, and timestamp the actual returned snapshot (never broker close).
   int n=CopyRates(CaptureSymbol,frame,1,3,rates);
   long seen=Observed();
   if(seen<=0 || seen<last_bar_observation) { Add(0,Gap("host_clock_regressed")); return; }
   last_bar_observation=seen;
   if(n<1)
   {
      if(!series_not_ready[slot] && Add(0,Gap("market_series_unready"))) series_not_ready[slot]=true;
      return;
   }
   series_not_ready[slot]=false;
   long newest=(long)rates[n-1].time;
   int seconds=PeriodSeconds(frame);
   if(latest_open[slot]>0 && newest-latest_open[slot] > 3*seconds)
      Add(0,Gap("market_window_gap_or_closed_session"));
   latest_open[slot]=newest;
   string next[3];
   for(int i=0;i<n && i<3;i++)
   {
      MqlRates value;
      value=rates[i];
      if(value.time<=0 || !ValidPrice(value.open) || !ValidPrice(value.high) || !ValidPrice(value.low) ||
         !ValidPrice(value.close) || value.low>MathMin(value.open,value.close) || value.high<MathMax(value.open,value.close))
      {
         Add(0,Gap("market_fields_unreadable"));
         continue;
      }
      string prices=DoubleToString(value.open,10)+"\t"+DoubleToString(value.high,10)+"\t"+
         DoubleToString(value.low,10)+"\t"+DoubleToString(value.close,10);
      string stamp=I64((long)value.time*1000);
      string key=stamp+"\t"+prices;
      bool same=false;
      for(int j=0;j<3;j++) if(bar_cache[slot*3+j]==key) same=true;
      if(same || Add(0,"B\t"+code+"\t"+CaptureSymbol+"\t"+stamp+"\t"+I64(seen)+"\t"+prices))
         next[i]=key;
   }
   for(int j=0;j<3;j++) bar_cache[slot*3+j]=next[j];
}

void OnTimer()
{
   bool connected=(bool)TerminalInfoInteger(TERMINAL_CONNECTED);
   if(connected!=was_connected)
   {
      Add(0,Gap(connected ? "terminal_reconnected_history_unverified" : "terminal_disconnected"));
      was_connected=connected;
   }
   if(CaptureClosedBars && connected && GetTickCount64()>=next_bar_poll)
   {
      next_bar_poll=GetTickCount64()+15000;
      CollectFrame(PERIOD_M5,"M5",0);
      CollectFrame(PERIOD_M15,"M15",1);
      CollectFrame(PERIOD_H1,"H1",2);
   }
   Flush();
}
void OnDeinit(const int reason)
{
   EventKillTimer();
   if(handle_lock!=INVALID_HANDLE)
   {
      Add(0,Gap("collector_stopped"));
      // Bounded flush, no unbounded wait or attempt to repair native gaps.
      for(int i=0;i<QUEUE_LIMIT/FLUSH_LIMIT+1 && (queued>0 || lost);i++) Flush();
      FileClose(handle_lock);
      handle_lock=INVALID_HANDLE;
   }
}
