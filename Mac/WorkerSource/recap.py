"""Render observed activity from approved, time-stamped evidence only."""
from bisect import bisect_right
from collections import Counter, defaultdict
import re

REMOTE = {'uu远程','向日葵远程控制','teamviewer','anydesk','rustdesk','远程桌面'}
BROWSER = {'dia','safari','google chrome','firefox','microsoft edge'}
ASSISTANT = {'chatgpt','claude','豆包','deepseek','gemini'}
PRIVATE = re.compile(r'密码|验证码|密钥|口令|token\s*[=:]|password|\d{10,}|[\w.+-]+@[\w.-]+',re.I)


def clip(text, size=60):
    text=' '.join(text.split())
    return text[:size]+('…' if len(text)>size else '')


def collect(events, clock, allowed, eligible, day):
    # Only foreground starts in the committed day. Never transfer a
    # phone session to a computer merely because their times overlap.
    opens=[]
    for e in events.values():
        if e['kind']!='open' or not allowed(e) or not eligible(e.get('flags','')):continue
        name=e.get('app','').strip()
        if name.lower() in ('','loginwindow','securityagent','通知中心') or PRIVATE.search(name):continue
        if e.get('device') not in ('Mac','iPhone'):continue
        if clock(e['at'])[:10]!=day:continue
        opens.append([e['at'],e['device'],clip(name,32),e['id']])
    return sorted(opens)[:12000]


def activity(opens, rows, clock, evidence, gaps=None):
    lines=[]; refs=set()
    by_device=defaultdict(list)
    for at,device,name,ref in opens:
        by_device[device].append((at,name,ref))
    mac=by_device['Mac']; times=[x[0] for x in mac]
    remote=[]; trials=[]; controls=[]; support=set()
    phone=by_device['iPhone']
    anchors=[t for t,name,_ in phone if name.casefold() in REMOTE]
    def interrupted(a,b):
        return bool(gaps and bisect_right(gaps,b)>bisect_right(gaps,a-1))
    for t,name,ref in phone:
        target=name.casefold() in REMOTE
        sample=trials if target else controls
        if sample and t-sample[-1][0]<120000:continue
        if not target and bisect_right(anchors,t+120000)>bisect_right(anchors,t-120001):continue
        j=bisect_right(times,t)
        if j and t-times[j-1]<60000:continue
        if gaps is not None:
            if not j or not times or times[-1]<t+30000 or interrupted(t-60000,t+30000):continue
            support.update((mac[j-1][2],mac[bisect_right(times,t+29999)][2]))
        hit=j<len(mac) and times[j]-t<=30000
        sample.append((t,ref,hit))
        support.add(ref)
        if hit:
            support.add(mac[j][2])
            if target:remote.append((t,name,mac[j][1],times[j]-t,ref,mac[j][2]))
    for hour in range(0,24,6):
        devices=[]
        for device in ('Mac','iPhone'):
            seq=[x for x in by_device[device] if hour<=((x[0]//3600000+8)%24)<hour+6]
            if not seq:continue
            counts=Counter(x[1] for x in seq)
            top=[n for n,_ in counts.most_common(3)]
            refs.update(x[2] for x in seq if x[1] in top)
            devices.append(device+' 前台有'+'、'.join(top))
        if devices:lines.append(f'{hour:02d}–{hour+6:02d} 时  '+'；'.join(devices))
    if len(remote)>=2 and len(remote)*2>=len(trials):
        refs.update(support)
        t,name,app,delay,_,_=remote[0]

        lines.append(f'在 Mac 至少一分钟未出现新前台记录后，iPhone 出现远程工具的 {len(trials)} 个时段中，有 {len(remote)} 次在随后 30 秒内出现 Mac 前台记录。例如 {clock(t)[11:19]} {name}，约 {round(delay/1000)} 秒后出现 {app}。仅为时间顺序，不能确认远程操作。')
        if len(controls)>=10:
            count=sum(x[2] for x in controls)
            lines.append(f'同日其他手机应用按同样条件取样，排除远程工具前后两分钟，有 {count}/{len(controls)} 次也出现该顺序。样本仅覆盖有记录的时段。')
    # Count ordered foreground markers, not sessions, attention or prompts.
    returns=0
    for a,b,c in zip(mac,mac[1:],mac[2:]):
        if (a[1]==c[1] and a[1].casefold() in BROWSER and b[1].casefold() in ASSISTANT
                and not interrupted(a[0],c[0]) and a[0]<b[0]<c[0] and c[0]-a[0]<=120000):
            returns+=1;refs.update((a[2],b[2],c[2]))
    if returns>=3:
        lines.append(f'Mac 有 {returns} 组连续前台记录在两分钟内从浏览器切到 AI 工具、再回到同一浏览器。')
    seen=set(); works={}; voices=[]; titles=[]; projects=defaultdict(list)
    for r in sorted(rows,key=lambda r:(r['at'],r['id'])):
        text=r['excerpt']; kind=r['kind']
        if PRIVATE.search(text) or (kind,text) in seen:continue
        seen.add((kind,text))
        if kind in ('voice','note'):
            voices.append(r)
        if kind=='image':
            cfg=evidence.configuration(r)
            if cfg:projects[cfg[0]].append(r)
        if kind!='web':continue
        info=evidence.credit(text)
        if info:
            works.setdefault(info[0],[]).append((info[1],r['id']))
        elif re.match(r'^(?:Release |GitHub - |Releases · )',text) and '/' in text:
            titles.append(r)
    for author,books in sorted(works.items(),key=lambda x:-len(x[1]))[:2]:
        names=list(dict.fromkeys(b[0] for b in books))[:3]
        refs.update(b[1] for b in books)
        lines.append('网页标题出现 '+author+' 的'+'、'.join('《'+clip(n,48)+'》' for n in names)+'。')
    if titles:
        entry=titles[0];refs.add(entry['id'])
        lines.append(clock(entry['at'])[11:16]+' 项目页面标题含「'+clip(entry['excerpt'],54)+'」。')
    for name,events in projects.items():
        if events[-1]['at']-events[0]['at']>90000 and evidence.shared_config(events[0],events[-1]):
            refs.update((events[0]['id'],events[-1]['id']))
            _,first,second=evidence.shared_config(events[0],events[-1])
            lines.append('不同时间的截图都有「'+name+'」的配置文字「'+first+'」「'+second+'」，无法确认是否已修改。')
            break
    # Keep the two modalities distinct; never promote an imported text note to ASR.
    picks=[]
    for k in ('voice','note'):
        # Keep the strongest excerpt per local six-hour period. Repeated
        # transcription bursts in one period cannot erase later observations.
        periods={}
        for v in voices:
            if v['kind']!=k:continue
            period=((v['at']//3600000+8)%24)//6
            old=periods.get(period)
            if old is None or len(old['excerpt'])<len(v['excerpt']):
                periods[period]=v
        picks.extend(periods.values())
    for v in sorted(picks,key=lambda r:r['at']):
        t=v['at'];refs.add(v['id'])
        line=clock(t)[11:19]+' '+v['device']+evidence.LABEL[v['kind']]+'「'+clip(v['excerpt'],76)+'」'
        if v['device']=='iPhone' and re.search(r'录音|说话|语音|听写|转写|收音|麦克风|同步|文件|快捷指令',v['excerpt']):
            j=bisect_right(times,t)
            nearby=[x for x in mac[j:j+4] if x[0]-t<=30000]
            if nearby and not interrupted(t,nearby[-1][0]):
                refs.update(x[2] for x in nearby)
                line+='。Mac 随后出现'+'、'.join(f'{x[1]}（约 {round((x[0]-t)/1000)} 秒后）' for x in nearby)+'，是否相关未知。'
        lines.append(line)
    # Store only the day-level identifiers needed to corroborate explicit
    # project names; a foreground count alone never becomes a research topic.
    named={}
    for name,events in projects.items():
        if len(events)>1 and evidence.shared_config(events[0],events[-1]):
            named[name]=[events[0]['id'],events[-1]['id']]
    apps={}
    for _,name,ref in mac:apps.setdefault(name.casefold(),ref)
    return dict(lines=lines,refs=sorted(refs),configured=named,apps=apps)


def themes(rows, evidence, activities=None):
    # Require distinct credits plus a shared title term. Show only literal
    # evidence. Duplicate samples count once per calendar day.
    authors=defaultdict(dict)
    for r in sorted(rows,key=lambda x:(x['at'],x['id'])):
        if r['kind']!='web' or PRIVATE.search(r['excerpt']):continue
        info=evidence.credit(r['excerpt'])
        if not info:continue
        works=authors[info[0]]
        if info[1] not in works and len(works)>=24:continue
        works.setdefault(info[1],(info,{}))[1].setdefault(r['day'],r['id'])
    ranked=[]
    for author,works in authors.items():
        for info,days in works.values():
            if len(days)<2:continue
            other=[(w,d) for w,d in works.values() if evidence.work_link(info,w)]
            if not other:continue
            other=other[:2]
            refs=list(days.values())+[ref for w,d in other for ref in d.values()]
            dates='、'.join(day[5:] for day in sorted(days))
            line=f'{dates} 的网页样本都有 {author} 的《{clip(info[1],48)}》。另有'+'、'.join('《'+clip(w[1],40)+'》' for w,d in other)+'。'
            ranked.append((len(days),author,dict(lines=[line],refs=refs)))
            break
    result=[r for _,_,r in sorted(ranked,key=lambda t:(-t[0],t[1]))[:2]]
    result.extend(project_topic(activities or {},rows))
    result.extend(speech_topic(rows))
    return result


def project_topic(activities,rows):
    releases=[]
    for r in rows:
        if r['kind']!='web' or PRIVATE.search(r['excerpt']):continue
        match=re.match(r'^Release ([A-Za-z][\w.-]{3,31})\b[^·|\n]{0,60}?\b(v?\d+\.\d+(?:\.\d+)?)\b',r['excerpt'])
        if not match:continue
        repo=re.search(r'(?:^|[ ·|])([\w.-]+/'+re.escape(match[1])+r'(?:[-_.][\w.-]+)?)(?=\s|$)',r['excerpt'],re.I)
        if repo:releases.append((r,match[1],match[2],repo[1]))
    releases.sort(key=lambda x:x[0]['at'])
    for day,item in sorted(activities.items()):
        for name,refs in item.get('configured',{}).items():
            active=[(d,v['apps'][name.casefold()]) for d,v in sorted(activities.items())
                    if name.casefold() in v.get('apps',{})]
            if len(active)<2:continue
            for r,project,version,repo in releases:
                if name.casefold()!=project.casefold() or day==r['day']:continue
                dates='、'.join(d[5:] for d,_ in active)
                pages={};seen=list(refs)+[i for _,i in active]
                for entry,_,v,slug in releases:
                    if slug.casefold()!=repo.casefold() or v in pages:continue
                    pages[v]=entry['day'][5:]+' 的 '+v
                    seen.append(entry['id'])
                    if len(pages)==4:break
                line=f'{name} 的配置文字出现在 {day[5:]} 的截图中。同一仓库的版本页标题按采样顺序有'+'、'.join(pages.values())+'。'
                for x in sorted(rows,key=lambda y:y['at']):
                    if (x['kind']=='web' and x['device']==r['device']=='Mac' and r['day']==x['day']
                            and 1000<=x['at']-r['at']<=1800000 and not PRIVATE.search(x['excerpt'])
                            and re.match(r'^GitHub - '+re.escape(repo)+r'(?=[:\s]|$)',x['excerpt'],re.I)):
                        seen.append(x['id'])
                        line+=f'Mac 出现 {version} 版本页约 {round((x["at"]-r["at"])/1000)} 秒后出现该仓库主页。'
                        break
                line+=f'Mac 在 {dates} 有同名应用前台记录。无法确认具体修改或安装。'
                return [dict(lines=[line],refs=seen)]
    return []


def speech_topic(rows):
    # Juxtapose direct observations only. No attribution to a device,
    # application, bug, intent, or shared recording session.
    questions=[]; observations=[]
    for r in rows:
        if r['kind'] not in ('voice','note'):continue
        text=r['excerpt']
        if PRIVATE.search(text) or len(text)>140:continue
        if r['kind']=='voice' and re.search(r'能否|能不能|有没有|[吗么？?]',text) and re.search(
                r'听[得到见]{1,2}.{0,6}(?:说话|声音)|收音|录音|麦克风', text):
            questions.append(r)
        if r['kind']=='note' and re.search(r'说话|录音|语音|听写|转写|收音|麦克风',text) and re.search(
                r'停顿|断句|中断|截断|没录|没听|录不|识别错',text):
            observations.append(r)
    for v in sorted(questions,key=lambda v:v['at'],reverse=True)[:32]:
        for n in sorted(observations,key=lambda v:v['at'],reverse=True)[:32]:
            if not 0<n['at']-v['at']<=86400000:continue
            if v['excerpt']==n['excerpt'] or v['device']!=n['device']:continue
            literal=next((w for w in ('录音','听写','转写','收音','麦克风','说话','语音')
                          if w in v['excerpt'] and w in n['excerpt']),None)
            if not literal:continue
            line=(f'待核对，两条原文都有「{literal}」。{v["day"][5:]} {v["device"]} 语音转写「{v["excerpt"]}」。'
                  f'{n["day"][5:]} {n["device"]} 随记「{n["excerpt"]}」。'
                  '缺少共同任务标识，不合并为同一事件。')
            return [dict(lines=[line],refs=[v['id'],n['id']])]
    return []
