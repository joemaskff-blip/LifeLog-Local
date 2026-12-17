"""Offline CP40-R2 page A/B. Nothing here installs models or writes the live DB.

Synthetic: python3 -B bench_cp40_r2_selection.py --synthetic --output NEW.jsonl
Private: --store CLONE/Unlocked/Records --live-store LIVE/Unlocked/Records
         --manifest cases.jsonl --output NEW.jsonl
Private files are *basenames* inside an independently mounted encrypted clone.
An empty private .cp40-r2-isolated marker is required; unlink it to interrupt.
Each JSONL input selects {ref,baseline:failed|partial|ready|new,offset:0,
input_sha256?:...}; no custom input text or raw output is accepted or saved.
One row per source/page pair; provide the failed cursor, not just page zero,
when the historic failure occurred later. Selection is not comprehension.
"""
import argparse
from collections import Counter
import contextlib
import fcntl
import hashlib
import importlib.util
import json
import os
import plistlib
import subprocess
from pathlib import Path
import re
import resource
import sqlite3
import stat
import sys
import tempfile
import time
from types import SimpleNamespace

# The local orchestrator invokes Python in isolated mode (-IB).
if __name__=='__main__':sys.path.insert(0,str(Path(__file__).resolve().parent))

from WorkerSource import (lifelog as api, statistics, understanding_model as current,
                          understandings as rules, background_understanding as bg)

PIN='a591fe61f79525aceb1fbdd2c17140e6fbd7a10ae36213b25fd97f5826aaf5a3'
BASE_PATH=Path('/Applications/LifeLog.app/Contents/Resources/understanding_model.py')
FIXTURES=[
    ('image','关闭\n搜索\n确认付款 130 元\n确认付款 130 元\n2026年12月20日\n暂不付款。',('130 元','暂不付款')),
    ('image','首页\n首页\n搜索\n菜单\n返回\n关闭',()),
    ('note','会议改到周五，\n不再电话通知。',('会议改到周五，\n不再电话通知。',)),
    ('voice','不是已经决定了，\n还需要核对清单。',('不是已经决定了，\n还需要核对清单。',)),
    ('note','我决定暂时保留旧方案。',('暂时保留旧方案',)),
    ('image','\n'.join(['首页','菜单','文件','取消','修改','视图','转发','关闭','订单 #F-8','金额 ¥31','12月18日','拒绝签收。']),('#F-8','¥31','拒绝签收')),
]


def baseline(path):
    # Load precisely the bytes verified, not an adjacent pyc or an import
    # through an untrusted temporary directory on sys.path.
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=PIN:raise ValueError('policy_unverified')
    mod=importlib.util.module_from_spec(importlib.util.spec_from_loader('cp40004',loader=None))
    mod.__file__=str(path)
    exec(compile(raw,'pinned_40004','exec'),mod.__dict__)
    for key in ('WEIGHT_SHA','WEIGHT_BYTES','RUNTIME_SHA','MAX_TIMEOUT','OUTPUT_TOKENS','MODEL'):
        if getattr(mod,key)!=getattr(current,key):raise ValueError('runtime_mismatch')
    return mod


def measure(engine,home,data,offset,check,anchors=(),invoke=None):
    root,text,_,channel,_=data
    new=engine is current
    rows,nxt,state=(engine.selection_window(text,offset,root,channel)
                    if new else engine.semantic_window(text,offset))
    t=time.monotonic()
    usage=resource.getrusage(resource.RUSAGE_CHILDREN)
    metrics=dict(candidates=len(rows),id_range=[1,len(rows)] if rows else [],next_offset=nxt,
                 calls=0,selected=0,anchors_found=0,exact=0,short=0,generic=0)
    last_issue=None
    def heartbeat():
        check()
        if time.monotonic()-t>=current.MAX_TIMEOUT:raise engine.Cancelled('bounded_model_page_timeout')
    def request(page):
        nonlocal last_issue
        heartbeat()
        metrics['calls']+=1
        raw=(invoke or engine.local_run)(home,page,heartbeat)
        heartbeat()
        # Classify a rejected v5 response without changing baseline parsing.
        try:current.validate(raw,page,'case',root,channel,rules)
        except (current.Rejected,UnicodeError) as exc:last_issue=current.failure_code(exc)
        return raw
    try:
        if state=='ready':
            evidence,ledger=engine.infer_page(request,rows,'case',root,channel,rules)
            heartbeat()
            exact=sum(e['quote']==text[slice(*e['span'])] and e['ref']=='case' for e in evidence)
            if exact!=len(evidence):raise ValueError('invalid_receipt')
            trace=getattr(rows,'trace',())
            metrics.update(selected=len(evidence),exact=exact,short=sum(len(e['quote'])<8 for e in evidence),
                           generic=sum(e['cues']==['other_observation'] for e in evidence),
                           review=ledger['recheck_state'],recheck_issue=last_issue,
                           chrome=sum(item['state']=='interface_control' for item in trace),
                           repeated=sum(item['state']=='duplicate_line' for item in trace),
                           anchors_found=sum(any(a in e['quote'] for e in evidence) for a in anchors))
            state='validated' if evidence else 'no_valid_evidence' if rows else 'no_content_candidates'
    except (engine.Cancelled,engine.Rejected,engine.Unavailable,UnicodeError,OSError) as e:
        cls=(current.Cancelled if isinstance(e,engine.Cancelled) else
             current.Unavailable if isinstance(e,engine.Unavailable) else
             current.Rejected if isinstance(e,engine.Rejected) else type(e))
        state=last_issue or current.failure_code(cls(*e.args) if cls is not type(e) else e)
        if state in ('user_interrupted','vault_replaced','privacy_revoked','model_busy'):
            raise ValueError('interrupted') from None
    check()
    end=resource.getrusage(resource.RUSAGE_CHILDREN)
    metrics.update(result=state,elapsed_ms=round((time.monotonic()-t)*1000),
                   child_cpu_ms=round((end.ru_utime-usage.ru_utime+end.ru_stime-usage.ru_stime)*1000),
                   children_peak_rss_bytes_so_far=int(end.ru_maxrss)*(1 if sys.platform=='darwin' else 1024))
    return metrics


def mounted_encryption(root,info):
    """Attached images are validated by their live image record, never a
    volume name, formatted string, numeric truthiness or a different image."""
    image=root/api.vault.IMAGE
    target=root/api.vault.MOUNT
    if not isinstance(info,dict) or not isinstance(info.get('images'),list):return False
    authenticated=[]
    for entry in info['images']:
        if not isinstance(entry,dict):return False
        path=entry.get('image-path')
        if not isinstance(path,str) or not path or not Path(path).is_absolute():return False
        image_match=Path(path).resolve()==image
        parts=entry.get('system-entities',[])
        if not isinstance(parts,list):return False
        matching=[]
        for part in parts:
            if not isinstance(part,dict):return False
            name=part.get('mount-point')
            if name is None:continue
            if not isinstance(name,str) or not Path(name).is_absolute():return False
            if Path(name).resolve()==target:matching.append(Path(name))
        if not image_match and not matching:continue
        if not image_match or len(matching)!=1 or entry.get('image-encrypted') is not True:return False
        if not image.samefile(path) or not target.samefile(matching[0]):return False
        authenticated.append(True)
    return len(authenticated)==1


def mounted_receipt(root):
    raw=subprocess.run(['/usr/bin/hdiutil','info','-plist'],stdout=subprocess.PIPE,
                       stderr=subprocess.DEVNULL,stdin=subprocess.DEVNULL,timeout=8,check=True)
    if not mounted_encryption(root,plistlib.loads(raw.stdout)):raise ValueError('no_volume')


def verified_store(path):
    home=path.absolute()
    if home.resolve(strict=True)!=home:raise ValueError('canonical_path_required')
    root=home.parent.parent
    anchor=root/'Identity'
    if not stat.S_ISREG(anchor.lstat().st_mode) or anchor.stat().st_size!=32:raise ValueError('identity_bad')
    key=anchor.read_text('ascii')
    if not bg.LEASE.fullmatch(key):raise ValueError('identity_bad')
    image=root/api.vault.IMAGE
    if image.is_symlink() or not image.is_dir():raise ValueError('image_alias')
    args=SimpleNamespace(home=home,cmd='statistics',vault_id=key)
    def pin():
        session=current.session_stamp(home,api,args)
        volume=(root/api.vault.MOUNT).stat()
        if volume.st_uid not in (0,os.getuid()) or volume.st_dev==root.stat().st_dev:raise ValueError('no_volume')
        ids=[]
        for obj in (root,image,anchor,home,home/api.vault.MARK,home/'LifeLog.sqlite3'):
            st=obj.lstat()
            if st.st_uid!=os.getuid() or stat.S_ISLNK(st.st_mode):raise ValueError('identity_bad')
            if obj in (home,home/api.vault.MARK,home/'LifeLog.sqlite3') and st.st_dev!=volume.st_dev:
                raise ValueError('no_volume')
            ids.append((st.st_dev,st.st_ino))
        if anchor.read_text('ascii')!=key or api.incomplete(home):raise ValueError('identity_bad')
        return (ids,session)
    initial=pin()
    # isencrypted may refuse an already attached image. The mounted-image
    # record must affirm encryption on this exact source/mount pair.
    mounted_receipt(root)
    def verify():
        if pin()!=initial:raise ValueError('changed')
    verify()
    return home,verify


def filename(home,name):
    if not re.fullmatch(r'[a-zA-Z0-9_-]{1,80}\.jsonl',name):raise ValueError('bad_name')
    return home/name


def private_inputs(home,manifest):
    with os.fdopen(bg.private_fd(filename(home,manifest)),'rb') as f:
        lines=f.read(256001)
    if len(lines)>256000:raise ValueError('size')
    cases=[]
    seen=set()
    for line in lines.splitlines():
        obj=json.loads(line)
        if not isinstance(obj,dict) or set(obj)-{'ref','offset','baseline','input_sha256'}:raise ValueError('invalid')
        ref,off=current.validate_request(obj)
        if obj['baseline'] not in ('failed','partial','ready','new') or (ref,off) in seen:raise ValueError('invalid')
        if 'input_sha256' in obj and not rules.HEX.fullmatch(obj['input_sha256']):raise ValueError('invalid')
        seen.add((ref,off));cases.append(obj)
    if not 1<=len(cases)<=512:raise ValueError('count')
    return cases


def read_source(home,ref,verify):
    verify()
    uri=(home/'LifeLog.sqlite3').as_uri()+'?mode=ro'
    with contextlib.closing(sqlite3.connect(uri,uri=True,timeout=.2)) as con:
        con.row_factory=sqlite3.Row
        con.execute('PRAGMA query_only=ON')
        con.execute('PRAGMA trusted_schema=OFF')
        con.execute('PRAGMA temp_store=MEMORY')
        con.execute('BEGIN')
        if api.visibility_module().current(con) is None:raise ValueError('unverified_visibility')
        data=rules.extract(con,home,api,statistics,ref)
    verify()
    return data


def private_case(home,verify,live,live_verify,obj):
    ref=obj['ref']
    def visible():
        original=read_source(live,ref,live_verify)
        if not original or original[0]['record_kind'] not in ('image','note','voice'):return None
        if obj.get('input_sha256',original[-1])!=original[-1]:return None
        item=read_source(home,ref,verify)
        if not item or item[-1]!=original[-1]:return None
        return item
    fences=api.visibility_module()
    def snapshot(store):
        uri=(store/'LifeLog.sqlite3').as_uri()+'?mode=ro'
        db=handles.enter_context(contextlib.closing(sqlite3.connect(uri,uri=True,timeout=.15)))
        db.execute('PRAGMA query_only=ON')
        db.execute('PRAGMA trusted_schema=OFF')
        return db
    handles=contextlib.ExitStack()
    try:
        live_db=snapshot(live)
        clone_db=snapshot(home)
        def versions():
            verify();live_verify()
            try:fd=os.open(live/'.Qwen-selection.lock',os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC)
            except FileNotFoundError:pass
            else:
                try:
                    st=os.fstat(fd)
                    if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1:raise ValueError('invalid_lock')
                    fcntl.flock(fd,fcntl.LOCK_SH|fcntl.LOCK_NB)
                finally:os.close(fd)
            return (fences.current(live_db),fences.current(clone_db))
        prior=versions()
        if None in prior:raise ValueError('missing_privacy_gate')
        initial=visible()
        def check():
            if versions()!=prior:raise ValueError('privacy_revoked')
        check()
    except BaseException:
        handles.close()
        raise
    check.close=handles.close
    return initial,check


def evaluate(args):
    args.stage='verify_baseline'
    old=baseline(args.baseline)
    with contextlib.ExitStack() as stack:
        if args.synthetic:
            if args.manifest or args.live_store:raise ValueError('mixed_modes')
            home=Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
            target=Path(args.output)
            cases=[dict(baseline='synthetic') for x in FIXTURES]
            verify=lambda:None
        else:
            if not args.manifest or not args.live_store:raise ValueError('no_live_gate')
            args.stage='verify_clone'
            home,clone_check=verified_store(args.store)
            args.stage='verify_live'
            live,live_check=verified_store(args.live_store)
            if home.stat().st_dev==live.stat().st_dev:raise ValueError('not_isolated')
            args.stage='verify_marker'
            mark=home/'.cp40-r2-isolated'
            marker=stack.enter_context(os.fdopen(bg.private_fd(mark),'rb'))
            if marker.read(1):raise ValueError('marker')
            def verify():
                clone_check()
                if not os.path.samestat(mark.lstat(),os.fstat(marker.fileno())):raise ValueError('revoked')
            args.stage='verify_cases'
            cases=private_inputs(home,args.manifest)
            target=filename(home,args.output)
        verify()
        # One ephemeral process at a time; a concurrent application gets
        # precedence. Never take a write lock in the original store.
        args.stage='create_output'
        fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        out=stack.enter_context(os.fdopen(fd,'w'))
        count=Counter()
        for i,obj in enumerate(cases,1):
            verify()
            off=obj.get('offset',0)
            record=dict(case=i,prior=obj['baseline'],offset=off)
            if args.synthetic:
                kind,text,anchors=FIXTURES[i-1]
                channel=dict(image='ocr',voice='asr',note='captured_text')[kind]
                data=({'record_kind':kind},text,None,channel,None)
                check=verify
            else:
                args.stage='read_pair'
                data,check=private_case(home,verify,live,live_check,obj)
                stack.callback(check.close)
                anchors=()
            if not data:
                record.update(result='restricted_or_changed')
                count['not_replayed']+=1
            else:
                kind=data[0]['record_kind'];text=data[1]
                record.update(kind=kind,channel=data[3],chars=len(text),lines=len(text.splitlines()),
                              has_text=bool(text.strip()),anchors=len(anchors),model=current.MODEL_NAME,
                              weights=current.WEIGHT_SHA,runtime=current.RUNTIME_SHA,
                              old_policy=old.VERSION,new_policy=current.SELECTION_REVISION)
                for name,engine in (('before',old),('after',current)):
                    check()
                    args.stage='run_page'
                    stats=measure(engine,home,data,off,check,anchors)
                    count[name+'_'+stats['result']]+=1
                    count[name+'_selected']+=stats['selected']
                    count[name+'_anchors']+=stats['anchors_found']
                    record[name]=stats
                check()
            if not args.synthetic:check.close()
            verify()
            args.stage='write_pair'
            out.write(json.dumps(record,sort_keys=True)+'\n')
            out.flush();os.fsync(out.fileno())
        return dict(synthetic=args.synthetic,pairs=len(cases),counts=dict(count))


def main():
    parser=argparse.ArgumentParser()
    modes=parser.add_mutually_exclusive_group(required=True)
    modes.add_argument('--synthetic',action='store_true')
    modes.add_argument('--store',type=Path)
    parser.add_argument('--live-store',type=Path)
    parser.add_argument('--manifest')
    parser.add_argument('--output',required=True)
    parser.add_argument('--baseline',type=Path,default=BASE_PATH)
    args=parser.parse_args()
    try:print(json.dumps(evaluate(args),sort_keys=True))
    except (Exception,KeyboardInterrupt) as exc:
        # Only stable codes and our own source line; never include the
        # exception message, command line, paths, SQL, prompts or raw output.
        safe={'canonical_path_required','identity_bad','image_alias','no_volume','bad_name','size','invalid',
              'count','unverified_visibility','missing_privacy_gate','invalid_lock','privacy_revoked','changed',
              'marker','revoked','not_isolated','runtime_mismatch','policy_unverified','no_live_gate',
              'mixed_modes','invalid_receipt','interrupted','vault_replaced'}
        code=exc.args[0] if exc.args and isinstance(exc.args[0],str) and exc.args[0] in safe else 'unexpected'
        approved=(ValueError,TypeError,AttributeError,KeyboardInterrupt,FileNotFoundError,PermissionError,
                  FileExistsError,BlockingIOError,sqlite3.Error,OSError,KeyError,IndexError)
        category=next((kind.__name__ for kind in approved if isinstance(exc,kind)),'other')
        frame=exc.__traceback__;number=0
        while frame:
            if frame.tb_frame.f_code.co_filename==__file__:number=frame.tb_lineno
            frame=frame.tb_next
        print(json.dumps(dict(result='incomplete_or_interrupted',stage=getattr(args,'stage','start'),
                              category=category,code=code,line=number)))
        return 1
    return 0


if __name__=='__main__':sys.exit(main())
