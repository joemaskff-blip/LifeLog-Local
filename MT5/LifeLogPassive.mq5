#property strict
#property version "2.01"
#property description "Read-only passive MT5 evidence collector; no trading permissions required."
input string ProfileAlias="demo";
input string ScopeBinding="";      // 32 lowercase hex characters, chosen once per account/terminal
input string CaptureSymbols="";    // explicit comma-separated Market Watch symbols
input bool CaptureMarket=true;
input bool CaptureFinancials=false;  // opt-in; LifeLog 0.30.0+ required
#define STREAMS 8
#define QUEUE 256
#define DEALQUEUE 512
#define PACK 64
#define BACKFILL 160

string instruments[], aliases[STREAMS], rows[STREAMS][QUEUE], quotes[STREAMS], active[STREAMS][3], closed[STREAMS][9];
int head[STREAMS], used[STREAMS], serial[STREAMS], count=0;
bool clipped[STREAMS], waiting[STREAMS][3], link_was=false, suspended=false, try_history=true;
ulong ticket[DEALQUEUE], poll_next=0, close_next=0, flush_next=0;
int read_head=0, read_count=0, lockfile=INVALID_HANDLE;
long login_anchor=0,last_market_observation=0;
long last_closed[STREAMS][3];
string server_anchor, epoch, base="LifeLogMT5\\";

string U64(const ulong n){return StringFormat("%I64u",n);}
string I64(const long n){return StringFormat("%I64d",n);}
long Observe(){long t=(long)TimeGMT();return t>0 ? t*1000+999 : 0;}
string BasisGap(const string why){return "G\t"+why+"\t"+I64(Observe());}
string Today()
{
   MqlDateTime d;
   if(!TimeToStruct(TimeGMT(),d)) return "";
   return StringFormat("%04d%02d%02d",d.year,d.mon,d.day);
}
bool Binding()
{
   if(StringLen(ScopeBinding)!=32) return false;
   for(int i=0;i<32;i++)
   {
      ushort c=StringGetCharacter(ScopeBinding,i);
      if(!(c>='0' && c<='9') && !(c>='a' && c<='f')) return false;
   }
   return true;
}
bool Token(const string s,const bool alias)
{
   int n=StringLen(s);
   if(n<1 || n>(alias ? 24 : 32)) return false;
   for(int i=0;i<n;i++)
   {
      ushort c=StringGetCharacter(s,i);
      bool letter=((c>='a' && c<='z') || (c>='A' && c<='Z'));
      if(i==0 && alias && !letter) return false;
      if(!letter && !(c>='0' && c<='9') && c!='-' && c!='_' && (alias || (c!='.' && c!='#'))) return false;
   }
   return true;
}
int Slot(const string s)
{
   for(int i=0;i<count;i++) if(instruments[i]==s) return i;
   return -1;
}
bool Push(const int s,const string line)
{
   if(used[s]>=QUEUE) { clipped[s]=true;return false; }
   rows[s][(head[s]+used[s])%QUEUE]=line;
   used[s]++;
   return true;
}
void AllGap(const string why)
{
   for(int i=0;i<count;i++) Push(i,BasisGap(why));
}
void Enqueue(const ulong Deal)
{
   if(Deal==0) { AllGap("deal_reference_missing");return; }
   for(int i=0;i<read_count;i++) if(ticket[(read_head+i)%DEALQUEUE]==Deal) return;
   if(read_count>=DEALQUEUE)
   {
      for(int i=0;i<count;i++) clipped[i]=true;
      return;
   }
   ticket[(read_head+read_count)%DEALQUEUE]=Deal;
   read_count++;
}
void Backfill()
{
   // HistorySelect uses server time. Reconnect reads up to the bounded tail
   // of today's recent history; copying time is the first observation here.
   datetime now=TimeCurrent();
   if(now<=0 || !HistorySelect(now-24*60*60,now))
   {AllGap("history_backfill_unavailable");return;}
   AllGap("history_reconnect_backfill_read");
   int total=HistoryDealsTotal();
   if(total>BACKFILL) AllGap("history_backfill_truncated");
   int first=total>BACKFILL ? total-BACKFILL : 0;
   for(int i=first;i<total;i++)
   {
      ulong id=HistoryDealGetTicket(i);
      if(id!=0 && Slot(HistoryDealGetString(id,DEAL_SYMBOL))>=0) Enqueue(id);
   }
}
bool Price(const double p){return MathIsValidNumber(p) && p>=0.0000000001 && p<1e15;}
string Maybe(const double p){return Price(p) ? DoubleToString(p,10) : "";}
bool Money(const double amount){return MathIsValidNumber(amount) && MathAbs(amount)<1e12;}
bool Currency(const string code)
{
   int n=StringLen(code);
   if(n<2 || n>8) return false;
   for(int i=0;i<n;i++)
   {
      ushort c=StringGetCharacter(code,i);
      if(!(c>='A' && c<='Z') && !(i>0 && c>='0' && c<='9')) return false;
   }
   return true;
}
void RecordDeal(const ulong id)
{
   // Selecting by ticket resets the history list, so this is NOT called
   // inside the reconnect range-enumeration loop.
   if(!HistoryDealSelect(id)) {AllGap("deal_unreadable");return;}
   int s=Slot(HistoryDealGetString(id,DEAL_SYMBOL));
   if(s<0) return;
   ENUM_DEAL_TYPE type=(ENUM_DEAL_TYPE)HistoryDealGetInteger(id,DEAL_TYPE);
   if(type!=DEAL_TYPE_BUY && type!=DEAL_TYPE_SELL) return;
   ulong oid=(ulong)HistoryDealGetInteger(id,DEAL_ORDER);
   ulong pos=(ulong)HistoryDealGetInteger(id,DEAL_POSITION_ID);
   long raw=HistoryDealGetInteger(id,DEAL_TIME_MSC);
   double v=HistoryDealGetDouble(id,DEAL_VOLUME), price=HistoryDealGetDouble(id,DEAL_PRICE);
   ENUM_DEAL_ENTRY e=(ENUM_DEAL_ENTRY)HistoryDealGetInteger(id,DEAL_ENTRY);
   string entry=e==DEAL_ENTRY_IN ? "in" : e==DEAL_ENTRY_OUT ? "out" : e==DEAL_ENTRY_INOUT ? "inout" : e==DEAL_ENTRY_OUT_BY ? "out_by" : "";
   ENUM_DEAL_REASON why=(ENUM_DEAL_REASON)HistoryDealGetInteger(id,DEAL_REASON);
   string cause=why==DEAL_REASON_SL ? "stop_loss" : why==DEAL_REASON_TP ? "take_profit" :
      (why==DEAL_REASON_CLIENT || why==DEAL_REASON_MOBILE || why==DEAL_REASON_WEB) ? "manual" : "";
   long seen=Observe();
   if(!oid || !pos || !Price(v) || !Price(price) || raw<=0 || entry=="" || seen<=0)
   {Push(s,BasisGap("deal_fields_unreadable"));return;}
   if(seen<last_market_observation) {Push(s,BasisGap("host_clock_regressed"));return;}
   last_market_observation=seen;
   bool saved=Push(s,"D\t"+U64(id)+"\t"+U64(oid)+"\t"+U64(pos)+"\t"+instruments[s]+"\t"+I64(raw)+"\t"+I64(seen)
      +"\t"+(type==DEAL_TYPE_BUY ? "buy" : "sell")+"\t"+entry+"\t"+DoubleToString(v,10)+"\t"+DoubleToString(price,10)+"\t"+cause);
   if(saved && CaptureFinancials)
   {
      string currency=AccountInfoString(ACCOUNT_CURRENCY);
      double gross=0,commission=0,swap=0,fee=0;
      if(Currency(currency) && HistoryDealGetDouble(id,DEAL_PROFIT,gross)
         && HistoryDealGetDouble(id,DEAL_COMMISSION,commission)
         && HistoryDealGetDouble(id,DEAL_SWAP,swap)
         && HistoryDealGetDouble(id,DEAL_FEE,fee)
         && Money(gross) && Money(commission) && Money(swap) && Money(fee))
      {
         long financial_seen=Observe();
         if(financial_seen>=seen)
            Push(s,"F\t"+U64(id)+"\t"+instruments[s]+"\t"+I64(raw)+"\t"+I64(seen)+"\t"+I64(financial_seen)+"\t"+currency
                 +"\t"+DoubleToString(gross,8)+"\t"+DoubleToString(commission,8)+"\t"+DoubleToString(swap,8)+"\t"+DoubleToString(fee,8));
      }
   }
}
bool Frozen()
{
   if(suspended) return true;
   if((bool)TerminalInfoInteger(TERMINAL_CONNECTED) &&
     (AccountInfoInteger(ACCOUNT_LOGIN)!=login_anchor || AccountInfoString(ACCOUNT_SERVER)!=server_anchor))
   {AllGap("account_binding_changed");suspended=true;read_count=0;}
   return suspended;
}
void OnTradeTransaction(const MqlTradeTransaction &trans,const MqlTradeRequest &request,const MqlTradeResult &result)
{
   if(Frozen()) return;
   int s=Slot(trans.symbol);
   if(trans.symbol!="" && s<0) return;
   if(trans.type==TRADE_TRANSACTION_DEAL_ADD || trans.type==TRADE_TRANSACTION_DEAL_UPDATE) {Enqueue(trans.deal);return;}
   if(trans.type==TRADE_TRANSACTION_DEAL_DELETE)
   {
      if(s>=0) Push(s,BasisGap("broker_removed_history"));else AllGap("broker_removed_history");
      return;
   }
   if(s<0) return;
   string kind="";
   if(trans.type==TRADE_TRANSACTION_ORDER_ADD) kind="order_add";
   if(trans.type==TRADE_TRANSACTION_ORDER_UPDATE) kind="order_update";
   if(trans.type==TRADE_TRANSACTION_ORDER_DELETE) kind="order_delete";
   if(trans.type==TRADE_TRANSACTION_POSITION) kind="position";
   if(kind=="") return;
   if(!MathIsValidNumber(trans.price_sl) || !MathIsValidNumber(trans.price_tp) ||
      MathAbs(trans.price_sl)>=1e15 || MathAbs(trans.price_tp)>=1e15)
   {Push(s,BasisGap("snapshot_fields_unreadable"));return;}
   Push(s,"S\t"+kind+"\t"+instruments[s]+"\t"+U64(trans.order)+"\t"+U64(trans.position)+"\t"+I64(Observe())
      +"\t"+DoubleToString(trans.price_sl,10)+"\t"+DoubleToString(trans.price_tp,10));
}
void Quote(const int s)
{
   MqlTick quote;
   if(!SymbolInfoTick(instruments[s],quote)) return;
   string b=Maybe(quote.bid),a=Maybe(quote.ask),l=Maybe(quote.last);
   if(quote.time_msc<=0 || (b=="" && a=="" && l=="") || (b!="" && a!="" && quote.bid>quote.ask)) return;
   long seen=Observe();
   if(seen<=0 || seen<last_market_observation){Push(s,BasisGap("host_clock_regressed"));return;}
   last_market_observation=seen;
   string terms=b+"\t"+a+"\t"+l, key=I64(quote.time_msc)+"\t"+terms;
   if(quotes[s]!=key && Push(s,"Q\t"+instruments[s]+"\t"+I64(quote.time_msc)+"\t"+I64(seen)+"\t"+terms))
      quotes[s]=key;
}
void Frame(const int s,const int slot,const ENUM_TIMEFRAMES period,const string code,const bool settled)
{
   MqlRates arr[3];
   int received=CopyRates(instruments[s],period,settled ? 1 : 0,settled ? 3 : 1,arr);
   long seen=Observe();
   if(seen<=0 || seen<last_market_observation){Push(s,BasisGap("host_clock_regressed"));return;}
   last_market_observation=seen;
   if(received<1)
   {
      if(!waiting[s][slot] && Push(s,BasisGap("market_series_unready"))) waiting[s][slot]=true;
      return;
   }
   waiting[s][slot]=false;
   if(settled)
   {
      long last=(long)arr[received-1].time;
      if(last_closed[s][slot]>0 && last-last_closed[s][slot] > 3*PeriodSeconds(period))
         Push(s,BasisGap("market_window_gap_or_closed_session"));
      last_closed[s][slot]=last;
   }
   string next[3];
   for(int i=0;i<received && i<3;i++)
   {
      MqlRates row;row=arr[i];
      if(row.time<=0 || !Price(row.open) || !Price(row.high) || !Price(row.low) || !Price(row.close)
          || row.low>MathMin(row.open,row.close) || row.high<MathMax(row.open,row.close))
      {Push(s,BasisGap("market_fields_unreadable"));continue;}
      string prices=Maybe(row.open)+"\t"+Maybe(row.high)+"\t"+Maybe(row.low)+"\t"+Maybe(row.close);
      string origin=I64((long)row.time*1000), key=origin+"\t"+prices;
      bool known=!settled && active[s][slot]==key;
      if(settled) for(int j=0;j<3;j++) if(closed[s][slot*3+j]==key) known=true;
      if(known || Push(s,(settled ? "B\t" : "U\t")+code+"\t"+instruments[s]+"\t"+origin+"\t"+I64(seen)+"\t"+prices))
      {
         next[i]=key;
         if(!settled) active[s][slot]=key;
      }
   }
   if(settled) for(int j=0;j<3;j++) closed[s][slot*3+j]=next[j];
}
void Flush(const int s)
{
   int amount=used[s]<PACK ? used[s] : PACK, n=amount+(clipped[s] ? 1 : 0);
   if(n==0) return;
   string day=Today();
   if(day=="") return;
   string shard=base+aliases[s]+"\\"+day;
   FolderCreate(shard,FILE_COMMON);
   string stem=shard+"\\"+aliases[s]+"-"+epoch+"-"+IntegerToString(serial[s],10,'0');
   string raw="LIFELOG-MT5-2\t"+aliases[s]+"\t"+instruments[s]+"\t"+epoch+"\t"+IntegerToString(serial[s])
       +"\t"+IntegerToString(n)+"\t"+ScopeBinding+"\r\n";
   if(clipped[s]) raw+=BasisGap("local_queue_overflow")+"\r\n";
   for(int i=0;i<amount;i++) raw+=rows[s][(head[s]+i)%QUEUE]+"\r\n";
   raw+="END\t"+IntegerToString(n)+"\r\n";
   int h=FileOpen(stem+".pending",FILE_WRITE|FILE_TXT|FILE_ANSI|FILE_COMMON,0,CP_UTF8);
   if(h==INVALID_HANDLE) return;
   uint written=FileWriteString(h,raw);
   FileFlush(h);FileClose(h);
   if(written!=(uint)StringLen(raw) || !FileMove(stem+".pending",FILE_COMMON,stem+".llmt5",FILE_COMMON)) return;
   serial[s]++;head[s]=(head[s]+amount)%QUEUE;used[s]-=amount;clipped[s]=false;
}
int OnInit()
{
   if(MQLInfoInteger(MQL_TESTER) || !Token(ProfileAlias,true) || !Binding()) return INIT_PARAMETERS_INCORRECT;
   count=StringSplit(CaptureSymbols,',',instruments);
   if(count<1 || count>STREAMS) return INIT_PARAMETERS_INCORRECT;
   for(int s=0;s<count;s++)
   {
      StringTrimLeft(instruments[s]);StringTrimRight(instruments[s]);
      if(!Token(instruments[s],false)) return INIT_PARAMETERS_INCORRECT;
      for(int j=0;j<s;j++) if(instruments[s]==instruments[j]) return INIT_PARAMETERS_INCORRECT;
      aliases[s]=ProfileAlias+"-"+IntegerToString(s+1);serial[s]=1;
   }
   // Local equality guard only. Account data is never persisted or printed.
   login_anchor=AccountInfoInteger(ACCOUNT_LOGIN);
   server_anchor=AccountInfoString(ACCOUNT_SERVER);
   if(login_anchor<=0 || server_anchor=="") return INIT_FAILED;
   FolderCreate("LifeLogMT5",FILE_COMMON);
   lockfile=FileOpen(base+ProfileAlias+".lock",FILE_COMMON|FILE_READ|FILE_WRITE|FILE_BIN);
   if(lockfile==INVALID_HANDLE) return INIT_FAILED;
   for(int i=0;i<count;i++) FolderCreate(base+aliases[i],FILE_COMMON);
   MathSrand((int)(GetMicrosecondCount()+GetTickCount()));
   epoch=StringFormat("%I64x%08x",(long)TimeGMT(),(uint)(MathRand()*32768+MathRand()));
   AllGap("collector_started_history_unverified");
   if(!EventSetTimer(1)){FileClose(lockfile);lockfile=INVALID_HANDLE;return INIT_FAILED;}
   return INIT_SUCCEEDED;
}
void OnTimer()
{
   bool linked=(bool)TerminalInfoInteger(TERMINAL_CONNECTED);
   Frozen();
   if(linked!=link_was && !suspended)
   {
      AllGap(linked ? "terminal_reconnected_history_unverified" : "terminal_disconnected");
      if(linked) try_history=true;
      link_was=linked;
   }
   if(linked && !suspended)
   {
      if(try_history) {try_history=false;Backfill();}
      for(int i=0;i<24 && read_count>0;i++)
      {
         ulong id=ticket[read_head];read_head=(read_head+1)%DEALQUEUE;read_count--;RecordDeal(id);
      }
      ulong t=GetTickCount64();
      if(CaptureMarket && t>=poll_next)
      {
         poll_next=t+5000;
         bool settled=t>=close_next;
         if(settled) close_next=t+15000;
         for(int s=0;s<count;s++)
         {
            Quote(s);Frame(s,0,PERIOD_M5,"M5",false);Frame(s,1,PERIOD_M15,"M15",false);Frame(s,2,PERIOD_H1,"H1",false);
            if(settled){Frame(s,0,PERIOD_M5,"M5",true);Frame(s,1,PERIOD_M15,"M15",true);Frame(s,2,PERIOD_H1,"H1",true);}
         }
      }
   }
   ulong now=GetTickCount64();
   if(now>=flush_next)
   {
      flush_next=now+30000;
      for(int i=0;i<count;i++) Flush(i);
   }
}
void OnDeinit(const int reason)
{
   EventKillTimer();
   if(lockfile==INVALID_HANDLE) return;
   AllGap("collector_stopped");
   for(int s=0;s<count;s++) for(int i=0;i<QUEUE/PACK+1 && (used[s]>0 || clipped[s]);i++) Flush(s);
   FileClose(lockfile);
   lockfile=INVALID_HANDLE;
}
