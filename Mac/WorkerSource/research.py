"""Prospective, local descriptive behavioral studies. No interventions or network."""
import datetime as dt
import hashlib
import importlib.util
import json
import math
import re
import secrets
import sqlite3
import sys
import uuid
from pathlib import Path

METRICS = {"foreground_minutes": 1440.0, "observed_events": 1_000_000.0}
POLICY = "lifelog.descriptive-study.v1"
MAX_STUDIES = 100
MIN_PAIRS = 6
MIN_COVERAGE = 0.70
MIN_CONCORDANCE = 0.70
MAX_COVERAGE_GAP = 0.20
DAY = 86_400_000
ZONE = dt.timezone(dt.timedelta(hours=8))
ID = re.compile(r"[a-f0-9]{32}\Z")
DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")
CORE = {"title","metric","axis","design","start_day","end_day","direction","min_effect"}
OPTIONAL = {"category","device","exposure_metric","exposure_threshold","exposure_category","exposure_device","protocol_note","research_question","counterexample_condition","competing_explanation"}
CAVEATS = {
    "observational": (
        "Observed differences are descriptive associations, not evidence that one behavior caused another.",
        "Weekdays, concurrent changes, selection and coverage may explain the pattern.",
    ),
    "voluntary_randomized": (
        "Results compare preassigned calendar conditions; actual adherence and carryover are unknown.",
        "One person's voluntary trial does not establish a general effect or a recommendation.",
    ),
}
BOUNDARIES = (
    "Day boundaries use Asia/Shanghai (+08:00); later days never enter this study.",
    "Only CP21 days with observed coverage contribute. Missing or partial days are not zero.",
    "Foreground time is not attention; observed events are not a count of every action.",
    "Archives can be corrected later; current exact input values are fingerprinted.",
)


def require(ok, message="研究记录或参数不完整"):
    if not ok:
        raise ValueError(message)


def day(value):
    require(isinstance(value,str) and DATE.fullmatch(value),"需要明确日期 YYYY-MM-DD")
    return dt.date.fromisoformat(value)


def days(a,b):
    return [a+dt.timedelta(days=i) for i in range((b-a).days+1)]


def now_day(clock):
    require(type(clock) is int and clock>0,"研究时钟不可用")
    return dt.datetime.fromtimestamp(clock/1000,ZONE).date()


def canonical(x):
    return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False)


def sha(x):
    return hashlib.sha256(canonical(x).encode()).hexdigest()


def label(value,cap):
    require(isinstance(value,str) and 0<len(value)<=cap and value==value.strip() and value.isprintable(),
            "研究标题或筛选项格式不支持")
    return value


def number(x,cap,*,positive=False):
    require(type(x) in (int,float) and 0<=x<=cap and (not positive or x>0)
            and math.isfinite(x),"数值必须是有效量级")
    return float(x)


def plan(value,clock):
    require(isinstance(value,dict) and CORE<=set(value)<=CORE|OPTIONAL,"研究方案字段无效")
    a,b=day(value["start_day"]),day(value["end_day"])
    n=(b-a).days+1
    today=now_day(clock)
    require(today<a<=today+dt.timedelta(days=365) and 14<=n<=56 and n%2==0,
            "研究须提前登记，明天或之后开始，为 14–56 个偶数自然日")
    metric,axis,design,direction=(value[k] for k in ("metric","axis","design","direction"))
    require(isinstance(metric,str) and metric in METRICS and axis in ("time_series","paired")
            and isinstance(design,str) and design in CAVEATS and direction in ("increase","decrease"),"不支持的研究方式或指标")
    require(design!="voluntary_randomized" or axis=="paired","自愿随机试验必须预先确定成对日期")
    result=dict(title=label(value["title"],72),metric=metric,axis=axis,design=design,
                start_day=a.isoformat(),end_day=b.isoformat(),direction=direction,
                min_effect=number(value["min_effect"],METRICS[metric],positive=True))
    for key in ("category","device","exposure_category","exposure_device"):
        if value.get(key) is not None:result[key]=label(value[key],80)
    for key in ("protocol_note","research_question","counterexample_condition","competing_explanation"):
        if value.get(key) is not None:result[key]=label(value[key],240)
    exposure=value.get("exposure_metric")
    if axis=="paired" and design=="observational":
        require(isinstance(exposure,str) and exposure in METRICS,"观察配对需要前一天已记录的暴露指标")
        result.update(exposure_metric=exposure,exposure_threshold=number(value.get("exposure_threshold"),METRICS[exposure]))
    else:
        require(exposure is None and value.get("exposure_threshold") is None
                and not {"exposure_category","exposure_device"} & result.keys(),
                "仅观察配对接受暴露指标，随机分组不代表实际执行")
    return result


def fixed_pairs(p,random_bit):
    sequence=days(day(p["start_day"]),day(p["end_day"]))
    if p["axis"]=="time_series":
        n=len(sequence)//2
        return [(a.isoformat(),b.isoformat()) for a,b in zip(sequence[:n],sequence[n:])]
    if p["design"]=="voluntary_randomized":
        pairs=[]
        for i in range(0,len(sequence),2):
            a,b=sequence[i:i+2]
            if random_bit():a,b=b,a
            pairs.append((a.isoformat(),b.isoformat()))
        return pairs
    # Reserve pairs before any read. Their baseline/comparison roles are
    # determined only after closing by the preregistered previous-day threshold.
    # The first time pair is unavailable because it would consult pre-plan exposure.
    return [(a.isoformat(),b.isoformat()) for a,b in zip(sequence[2::2],sequence[3::2])]


def setup(con):
    con.execute("""CREATE TABLE IF NOT EXISTS behavioral_studies(
      id TEXT PRIMARY KEY, registered INTEGER NOT NULL, payload TEXT NOT NULL,
      prereg_sha256 TEXT NOT NULL)""")


def exists(con):
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='behavioral_studies'").fetchone() is not None


def commit(con,value,clock,*,confirmed,randomize=False,random_bit=None,previous=None):
    p=plan(value,clock)
    require(confirmed is True,"需要本人确认自愿登记")
    if p["design"]=="voluntary_randomized":
        require(randomize is True,"需明确同意生成不执行的随机日期分组")
    else:
        require(randomize is False,"观察研究不分配日期")
    pairs=fixed_pairs(p,random_bit or (lambda:secrets.randbits(1)))
    study_id=uuid.uuid4().hex
    sealed=dict(version=POLICY,study_id=study_id,registered_ms=clock,plan=p,pairs=pairs)
    with con:
        con.execute("BEGIN IMMEDIATE")
        setup(con)
        if previous is not None:
            require(isinstance(previous,str) and ID.fullmatch(previous),"修订来源无效")
            source,_=by_id(con,previous)
            require(source["registered_ms"]<=clock,"修订不得早于以前的方案")
            sealed["previous_id"]=previous
            sealed["previous_sha256"]=source["prereg_sha256"]
        digest=sha(sealed)
        require(con.execute("SELECT count(*) FROM behavioral_studies").fetchone()[0]<MAX_STUDIES,
                "已有研究达到上限")
        con.execute("INSERT INTO behavioral_studies VALUES(?,?,?,?)",(study_id,clock,canonical(sealed),digest))
    return unpack((study_id,clock,canonical(sealed),digest))


def unpack(row):
    ident,registered,raw,digest=row
    sealed=json.loads(raw)
    require(isinstance(sealed,dict) and sealed["version"]==POLICY and sealed["study_id"]==ident
            and sealed["registered_ms"]==registered and sha(sealed)==digest,"登记校验不通过")
    result=dict(study_id=ident,registered_ms=registered,prereg_sha256=digest,**sealed["plan"])
    if "previous_id" in sealed:
        result["previous_id"]=sealed["previous_id"]
        result["previous_sha256"]=sealed["previous_sha256"]
    if result["design"]=="voluntary_randomized":
        result["schedule"]=[dict(baseline_day=a,comparison_day=b) for a,b in sealed["pairs"]]
    return result,sealed["pairs"]


def list_studies(con):
    if not exists(con):
        return []
    return [unpack(row)[0] for row in con.execute(
        "SELECT id,registered,payload,prereg_sha256 FROM behavioral_studies ORDER BY registered DESC,id LIMIT ?",
        (MAX_STUDIES,))]


ATTEST_STATES=frozenset(('followed','not_followed','unsure'))


def by_id(con,ident):
    require(isinstance(ident,str) and ID.fullmatch(ident),"研究编号无效")
    require(exists(con),"尚未登记研究")
    row=con.execute("SELECT id,registered,payload,prereg_sha256 FROM behavioral_studies WHERE id=?",
                    (ident,)).fetchone()
    require(row is not None,"未找到研究")
    return unpack(row)


def adherence(con,study):
    schedule=study.get("schedule",[])
    if not schedule:
        return dict(method="none",recorded=0,latest=[],unreported=None)
    table=con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='behavioral_adherence_v1'").fetchone()
    rows=[] if not table else con.execute(
        "SELECT seq,day,recorded_ms,state FROM behavioral_adherence_v1 WHERE study_id=? ORDER BY seq",
        (study["study_id"],)).fetchall()
    planned={a["comparison_day"] for a in schedule}
    known={}
    for _,key,when,state in rows:
        require(key in planned and state in ATTEST_STATES and key==now_day(when).isoformat(),"自愿执行记录不完整")
        known[key]=dict(day=key,recorded_ms=when,state=state)
    return dict(method="voluntary_self_report_not_verified",recorded=len(known),
                latest=[known[d] for d in sorted(known)],unreported=len(planned)-len(known))


def attest(con,ident,key,state,confirmed,clock):
    require(confirmed is True,"需本人确认自愿记录")
    day(key)
    require(isinstance(state,str) and state in ATTEST_STATES and key==now_day(clock).isoformat(),
            "只能确认今天的自愿干预安排")
    with con:
        con.execute("BEGIN IMMEDIATE")
        study,_=by_id(con,ident)
        require(any(r["comparison_day"]==key for r in study.get("schedule",[])),"今天不是这一方案的干预日")
        con.execute("""CREATE TABLE IF NOT EXISTS behavioral_adherence_v1(
            seq INTEGER PRIMARY KEY, study_id TEXT NOT NULL, day TEXT NOT NULL,
            recorded_ms INTEGER NOT NULL, state TEXT NOT NULL)""")
        history=con.execute("SELECT state FROM behavioral_adherence_v1 WHERE study_id=? AND day=? ORDER BY seq DESC LIMIT 21",
                            (ident,key)).fetchall()
        if not history or history[0][0]!=state:
            require(len(history)<20,"当天的修订已达上限")
            con.execute("INSERT INTO behavioral_adherence_v1(study_id,day,recorded_ms,state) VALUES(?,?,?,?)",
                        (ident,key,clock,state))
        return adherence(con,study)


def chosen_values(snapshot,metric,first,last):
    require(isinstance(snapshot,dict) and isinstance(snapshot.get("days"),list)
            and len(snapshot["days"])<=(last-first).days+1,"日统计输出超出研究范围")
    collected={}
    for row in snapshot["days"]:
        require(isinstance(row,dict),"日统计格式无效")
        key=row.get("day")
        require(first<=day(key)<=last and key not in collected,"日统计日期重复或超出范围")
        status=row.get("status")
        require(status in ("observed","partial","unknown"),"日统计覆盖状态未知")
        raw=row.get("observed_ms") if metric=="foreground_minutes" else row.get("events")
        value=None
        if status=="observed" and raw is not None:
            if metric=="foreground_minutes":
                require(type(raw) is int and 0<=raw<=DAY,"前台时长无效")
                value=raw/60000
            else:
                require(type(raw) is int,"观察事件计数无效")
                value=number(raw,METRICS[metric])
        collected[key]=dict(status=status,value=value)
    return collected


def statistic(study,pairs,clock,load):
    first,last=day(study["start_day"]),day(study["end_day"])
    today=now_day(clock)
    base=dict(status="pending",history_locked=True,total_pairs=len(pairs),observed_pairs=None,
              missing_pairs=None,effect=None,expected_direction_count=None,opposite_direction_count=None,
              neutral_count=None,refs=[],pair_audit=[],evidence_sha256=None,coverage_imbalance=None,scope_days=0,
              verified_adherence=None,threshold=study["min_effect"],causal_claim=False,input_truncated=False,source="cp21_observed_day_metrics",
              caveats=list(CAVEATS[study["design"]]+BOUNDARIES))
    # Avoid optional early stopping/p-hacking: no outcome read before the
    # registered end day has completely passed in the journal's timezone.
    if today<=last:
        return base
    base.update(history_locked=False,scope_days=(last-first).days+1)
    snapshot=load(first,last,study.get("category"),study.get("device"))
    outcome=chosen_values(snapshot,study["metric"],first,last)
    clipped=snapshot.get("truncated") is True
    exposure={}
    lagged=study["axis"]=="paired" and study["design"]=="observational"
    if lagged:
        stage=load(first,last,study.get("exposure_category"),study.get("exposure_device"))
        exposure=chosen_values(stage,study["exposure_metric"],first,last)
        clipped=clipped or stage.get("truncated") is True
    compare=0
    control=0
    contrasts=[]
    provenance=[]
    unknown=0
    audit=[]
    expected=1 if study["direction"]=="increase" else -1
    margin=study["min_effect"]
    for a,b in pairs:
        if lagged:
            xa=(day(a)-dt.timedelta(days=1)).isoformat()
            xb=(day(b)-dt.timedelta(days=1)).isoformat()
            va=exposure.get(xa,{}).get("value")
            vb=exposure.get(xb,{}).get("value")
            t=study["exposure_threshold"]
            if va is None or vb is None or (va>t)==(vb>t):
                unknown+=1
                audit.append(dict(baseline_day=a,comparison_day=b,exposure_days=[xa,xb],
                                  exposure_values=[va,vb],verdict="exposure_unresolved",difference=None))
                continue
            if va>t:
                a,b=b,a
                xa,xb=xb,xa
                va,vb=vb,va
            source_days=[xa,xb]
            values=[va,vb]
        else:
            source_days=[]
            values=[]
        x,y=outcome.get(a,{}).get("value"),outcome.get(b,{}).get("value")
        control+=int(x is not None)
        compare+=int(y is not None)
        row=dict(baseline_day=a,comparison_day=b,exposure_days=source_days,
                 exposure_values=values,baseline_value=x,comparison_value=y,
                 baseline_coverage=outcome.get(a,{}).get("status","unknown"),
                 comparison_coverage=outcome.get(b,{}).get("status","unknown"))
        if x is None or y is None:
            audit.append(dict(row,verdict="outcome_missing",difference=None))
            continue
        difference=y-x
        signed=difference*expected
        verdict="supports" if signed>=margin else "counterexample" if signed<=-margin else "below_threshold"
        audit.append(dict(row,verdict=verdict,difference=round(difference,6)))
        contrasts.append(difference)
        provenance.append(dict(baseline_day=a,comparison_day=b,exposure_days=source_days))
    n=len(contrasts)
    imbalance=abs(control-compare)/len(pairs)
    base.update(observed_pairs=n,missing_pairs=len(pairs)-n,refs=provenance,
                pair_audit=[] if clipped else audit,
                evidence_sha256=sha(dict(outcome=outcome,exposure=exposure)),
                coverage_imbalance=round(imbalance,4),unresolved_exposure_pairs=unknown,
                status="insufficient_evidence",input_truncated=clipped)
    if clipped or n<MIN_PAIRS or n/len(pairs)<MIN_COVERAGE or imbalance>MAX_COVERAGE_GAP:
        return base
    positive=sum(d*expected>0 for d in contrasts)
    negative=sum(d*expected<0 for d in contrasts)
    ordered=sorted(contrasts)
    median=float((ordered[(n-1)//2]+ordered[n//2])/2)
    status="inconclusive"
    if median*expected>=margin and positive/n>=MIN_CONCORDANCE:
        status="supports_direction"
    elif median*expected<=-margin and negative/n>=MIN_CONCORDANCE:
        status="opposite_direction"
    return dict(base,status=status,effect=round(median,6),expected_direction_count=positive,
                opposite_direction_count=negative,neutral_count=n-positive-negative)


def stats_module():
    name="_lifelog_behavior_stats"
    if name in sys.modules:return sys.modules[name]
    path=Path(__file__).resolve().with_name("statistics.py")
    require(path.is_file(),"当前版本不含可验证的日统计")
    spec=importlib.util.spec_from_file_location(name,path)
    candidate=importlib.util.module_from_spec(spec)
    sys.modules[name]=candidate
    try:
        spec.loader.exec_module(candidate)
    except Exception:
        del sys.modules[name]
        raise
    return candidate


def observation_module():
    path=Path(__file__).resolve().with_name("research_observations.py")
    spec=importlib.util.spec_from_file_location("_lifelog_research_observations",path)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def dashboard_loader(con,home,api):
    def load(first,last,category,device):
        payload=dict(mode="dashboard",**{"from":first.isoformat()},through=last.isoformat(),limit=0)
        if category is not None:payload["category"]=category
        if device is not None:payload["device"]=device
        return stats_module().run(con,home,api,payload)
    return load


def finite_examples():
    # Independent in-memory structures only: no synthetic events enter a vault.
    origin=dt.date(2030,1,1)
    clock=int(dt.datetime(2030,2,5,tzinfo=ZONE).timestamp()*1000)
    register=int(dt.datetime(2029,12,31,tzinfo=ZONE).timestamp()*1000)
    script=dict(title="合成研究",metric="foreground_minutes",axis="time_series",design="observational",
                start_day=origin.isoformat(),end_day=(origin+dt.timedelta(days=19)).isoformat(),
                direction="increase",min_effect=10)
    db=sqlite3.connect(":memory:")
    try:
        study,pairs=commit(db,script,register,confirmed=True)
        study=dict(study,study_id="synthetic-example")
    finally:
        db.close()
    definitions={
        "positive":[25]*10,"noise":[7,-8,11,-3,1,-7,9,3,4,-3],
        "reversal":[-25]*10,"missing":[None]*8+[25,25],
    }
    series=[]
    for case,delta in definitions.items():
        values=[60]*10+[60+x if x is not None else None for x in delta]
        fake=[dict(day=(origin+dt.timedelta(days=i)).isoformat(),status="observed" if v is not None else "unknown",
                   observed_ms=v*60000 if v is not None else None,events=None) for i,v in enumerate(values)]
        analytical=statistic(study,pairs,clock,lambda *_:dict(days=fake))
        series.append(dict(scenario=case,status=analytical["status"],effect=analytical["effect"],
                           observed_pairs=analytical["observed_pairs"],missing_pairs=analytical["missing_pairs"]))
    return dict(synthetic=True,examples=series)


def run(con,home,args,payload,api):
    require(isinstance(payload,dict),"研究请求格式无效")
    mode=payload.get("mode")
    if mode=="list":
        require(set(payload)=={"mode"})
        return dict(studies=list_studies(con))
    if mode=="commit":
        require({"mode","plan","confirmed"}<=set(payload)<={"mode","plan","confirmed","randomize","previous_id"})
        value=payload["plan"]
        require(isinstance(value,dict),"无效研究方案")
        for tag in ("","exposure_"):
            if any(value.get(tag+k) is not None for k in ("category","device")):
                stats_module().filters({k:value.get(tag+k) for k in ("category","device")})
        summary,_=commit(con,value,api.now(),confirmed=payload["confirmed"],
                         randomize=payload.get("randomize",False),previous=payload.get("previous_id"))
        return dict(study=summary)
    if mode=="attest":
        require(set(payload)=={"mode","study_id","day","state","confirmed"})
        return dict(adherence=attest(con,payload["study_id"],payload["day"],payload["state"],payload["confirmed"],api.now()))
    if mode=="adherence":
        require(set(payload)=={"mode","study_id"})
        study,_=by_id(con,payload["study_id"])
        return dict(adherence=adherence(con,study))
    if mode=="example":
        require(set(payload)=={"mode"})
        return finite_examples()
    if mode in ("theme_timeline","event_windows","switchbacks"):
        module=observation_module()
        stats=stats_module()
        fn={"theme_timeline":module.timeline,"event_windows":module.windows,"switchbacks":module.switchbacks}[mode]
        return {mode:fn(con,api,stats,payload)}
    if mode=="analyze":
        require(set(payload)=={"mode","study_id"} and isinstance(payload["study_id"],str)
                and ID.fullmatch(payload["study_id"]))
        owned=not con.in_transaction
        if owned:con.execute("BEGIN")
        try:
            require(exists(con),"尚未登记研究")
            row=con.execute("SELECT id,registered,payload,prereg_sha256 FROM behavioral_studies WHERE id=?",
                            (payload["study_id"],)).fetchone()
            require(row is not None,"未找到研究")
            study,pairs=unpack(row)
            return dict(study=study,analysis=statistic(study,pairs,api.now(),dashboard_loader(con,home,api)))
        finally:
            if owned:con.rollback()

    raise ValueError("研究请求模式无效")
