#!/usr/bin/env python3
"""Explicit, one-request stdio bridge for scoped LifeLog counts. No network listener."""
from __future__ import annotations

from collections import Counter
import argparse
import contextlib
import datetime as dt
import fcntl
import hashlib
import hmac
import importlib.util
import json
import os
from pathlib import Path
import plistlib
import re
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time

KINDS = frozenset(('note','article','image','voice','activity'))
EVENTS = {'open':'activity','close':'activity', **{x:x for x in KINDS-{'activity'}}}
POLICY = 'lifelog.local-policy.v1'
OUT = 'lifelog.local-read.v1'
TOKEN = re.compile(r'[A-Za-z0-9_-]{43}\Z')
IDENTITY = re.compile(r'[0-9a-f]{32}\Z')
DATE = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}\Z')
MAX_INPUT = 8192
MAX_TTL = 600
MIN_GAP_MS = 1000
MAX_AUDIT = 1 << 20
SYNTHETIC = b'LIFELOG-SYNTHETIC-VAULT-CP12\n'


class GateDenied(ValueError):pass


def require(condition):
    if not condition:raise GateDenied()


def strict_json(raw):
    def object_pairs(pairs):
        out={}
        for k,v in pairs:
            require(k not in out)
            out[k]=v
        return out
    def reject(_):raise GateDenied()
    return json.loads(raw,object_pairs_hook=object_pairs,parse_constant=reject)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def date(value):
    require(isinstance(value,str) and DATE.fullmatch(value))
    return dt.date.fromisoformat(value)


def kinds(value):
    require(isinstance(value,list) and 0<len(value)<=len(KINDS))
    require(all(isinstance(k,str) and k in KINDS for k in value))
    require(len(set(value))==len(value))
    return set(value)


def canonical_dir_path(path):
    p=Path(path).absolute()
    # macOS exposes only these two system-owned aliases here. Match the
    # actual resolution against the literal /private equivalent; never
    # accept a link within the selected vault/control path.
    expected=(Path('/private').joinpath(*p.parts[1:])
              if sys.platform=='darwin' and len(p.parts)>2
              and p.parts[1] in ('var','tmp') else p)
    require(p.resolve(strict=True)==expected and expected.resolve(strict=True)==expected)
    return expected


def fixed_dir(path):
    p=canonical_dir_path(path)
    s=p.lstat()
    require(stat.S_ISDIR(s.st_mode) and s.st_uid==os.getuid() and not s.st_mode&0o077)
    return p


def private_fd(path, flags=os.O_RDONLY):
    fd=os.open(path,flags|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
    try:
        meta=os.fstat(fd)
        require(stat.S_ISREG(meta.st_mode) and meta.st_uid==os.getuid() and not meta.st_mode&0o077 and meta.st_nlink==1)
    except BaseException:
        os.close(fd)
        raise
    return fd


def read_private(path,limit=MAX_INPUT):
    with os.fdopen(private_fd(path),'rb') as f:
        raw=f.read(limit+1)
    require(len(raw)<=limit)
    return raw


def atomic_policy(path,data):
    with tempfile.NamedTemporaryFile(dir=path.parent,prefix='.read-policy-',delete=False) as f:
        try:
            f.write((json.dumps(data,sort_keys=True)+'\n').encode())
            f.flush();os.fsync(f.fileno())
            os.replace(f.name,path)
        finally:
            with contextlib.suppress(FileNotFoundError):os.unlink(f.name)


def load_worker(name):
    folder=Path(__file__).resolve().parent
    if folder.name=='Resources' and folder.parent.name=='Contents' and folder.parent.parent.suffix=='.app':
        path=folder/(name+'.py')  # Installed, signed bundle: no source-tree fallback.
    else:
        path=folder.parent/'Mac'/'WorkerSource'/(name+'.py')
    spec=importlib.util.spec_from_file_location('_ll_local_'+name,path)
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
    return mod


def typed_views():
    # -I intentionally ignores script/current directory. Load only this bundled
    # sibling, never an operator/client supplied import or search path.
    name='_lifelog_local_typed_views'
    if name not in sys.modules:
        spec=importlib.util.spec_from_file_location(name,Path(__file__).resolve().with_name('local_typed_views.py'))
        mod=importlib.util.module_from_spec(spec);sys.modules[name]=mod;spec.loader.exec_module(mod)
    return sys.modules[name]


class VaultGuard:
    def __init__(self,root,mode,app_pid=None):
        self.root=fixed_dir(root)
        self.root_id=self.identity_of(self.root)
        self.mode=mode
        self.app_pid=app_pid
        require(mode in ('live','synthetic'))

    @staticmethod
    def identity_of(path):
        meta=path.stat()
        return meta.st_dev,meta.st_ino

    def check(self):
        root=fixed_dir(self.root)
        require(self.identity_of(root)==self.root_id)
        identity=read_private(root/'Identity',32).decode('ascii')
        require(IDENTITY.fullmatch(identity))
        mounted=root/'Unlocked'
        store=fixed_dir(mounted/'Records')
        require(not os.path.lexists(store/'INCOMPLETE'))
        require(read_private(store/'.lifelog-id',32)==identity.encode('ascii'))
        meta=store.stat()
        if self.mode=='synthetic':
            require(self.app_pid is None)
            require(read_private(root/'.synthetic-local-read',64)==SYNTHETIC)
            session=read_private(root/'.synthetic-session',32).decode('ascii')
            require(IDENTITY.fullmatch(session))
        else:
            require(sys.platform=='darwin' and type(self.app_pid) is int and self.app_pid>1)
            volume=mounted.stat()
            require(os.path.ismount(mounted) and volume.st_dev!=root.stat().st_dev and volume.st_dev==meta.st_dev)
            require(not (root/'LifeLog.sparsebundle').is_symlink())
            p=subprocess.run(['/usr/bin/hdiutil','info','-plist'],check=True,timeout=3,
                             stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
            image=root/'LifeLog.sparsebundle'
            require(any(Path(i.get('image-path','')).resolve()==image
                        and any(part.get('mount-point') and Path(part['mount-point']).resolve()==mounted
                                for part in i.get('system-entities',[]))
                        for i in plistlib.loads(p.stdout).get('images',[])))
            enc=subprocess.run(['/usr/bin/hdiutil','isencrypted','-plist',str(image)],
                               check=True,timeout=3,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
            require(plistlib.loads(enc.stdout).get('encrypted') is True)
            with os.fdopen(private_fd(root/'Session.lock'),'rb') as lock:
                try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                except BlockingIOError:pass
                else:raise GateDenied()  # A stale unlocked mount without the active app is not authorized.
                status=os.fstat(lock.fileno())
            p=subprocess.run(['/bin/ps','-p',str(self.app_pid),'-o','lstart=','-o','comm='],
                             check=True,timeout=2,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
            row=p.stdout.decode().strip().split(None,5)
            require(len(row)==6 and Path(row[-1]).name=='LifeLog')
            session=digest(json.dumps([self.app_pid,row[:5],status.st_dev,status.st_ino]).encode())
        binding=[identity,meta.st_dev,meta.st_ino,session,self.mode]
        require(self.identity_of(fixed_dir(root))==self.root_id)
        require(self.identity_of(fixed_dir(store))==(meta.st_dev,meta.st_ino))
        return store,digest(json.dumps(binding,separators=(',',':')).encode())


def check_request(request):
    require(isinstance(request,dict) and set(request) in ({'token','day'},{'token','day','kinds'}))
    token=request['token']; require(isinstance(token,str) and TOKEN.fullmatch(token))
    day=date(request['day'])
    return token,day,kinds(request['kinds']) if 'kinds' in request else None


class Gate:
    def __init__(self,control,guard,clock=time.time):
        self.root=fixed_dir(control)
        self.guard=guard
        self.control_id=(self.root.stat().st_dev,self.root.stat().st_ino)
        self.clock=clock
        roots=(self.root,self.guard.root)
        require(roots[0]!=roots[1] and roots[0] not in roots[1].parents and roots[1] not in roots[0].parents)
        self.policy=self.root/'policy.json'

    def check_control(self):
        meta=fixed_dir(self.root).stat()
        require(self.control_id==(meta.st_dev,meta.st_ino))

    def audit(self,result,operation="scoped_count"):
        self.check_control()
        payload=(json.dumps(dict(at=int(self.clock()),operation=operation,result=result),
                            separators=(',',':'))+'\n').encode('ascii')
        with os.fdopen(private_fd(self.root/'audit.ndjson',os.O_WRONLY|os.O_APPEND|os.O_CREAT),'wb',buffering=0) as f:
            require(os.fstat(f.fileno()).st_size+len(payload)<=MAX_AUDIT)
            if f.write(payload)!=len(payload):raise GateDenied()
            os.fsync(f.fileno())

    def grant(self,token,start,end,allowed,ttl,typed_sha=None):
        self.check_control()
        require(isinstance(token,str) and TOKEN.fullmatch(token))
        require(0<ttl<=MAX_TTL and 0<=(end-start).days<31)
        _,binding=self.guard.check()
        now=int(self.clock()*1000)
        policy=dict(schema=POLICY,enabled=True,binding=binding,
                    token_sha256=digest(token.encode('ascii')),issued_ms=now,expires_ms=now+ttl*1000,
                    kinds=sorted(allowed),first=start.isoformat(),last=end.isoformat())
        if typed_sha is not None:
            plan=self.typed_plan(typed_sha)
            require(all(start<=date(e['day'])<=end and e['kind'] in allowed for e in plan[1]))
            policy['typed_projection_sha256']=typed_sha
        atomic_policy(self.policy,policy)

    def revoke(self):
        self.check_control()
        atomic_policy(self.policy,dict(schema=POLICY,enabled=False))

    def authorize(self,args):
        self.check_control()
        token,day,selected=args
        raw=read_private(self.policy)
        policy=strict_json(raw)
        require(isinstance(policy,dict) and policy.get('schema')==POLICY and policy.get('enabled') is True)
        want=policy.get('token_sha256')
        require(isinstance(want,str) and hmac.compare_digest(want,digest(token.encode('ascii'))))
        then,until=policy.get('issued_ms'),policy.get('expires_ms')
        require(type(then) is int and type(until) is int and 0<until-then<=MAX_TTL*1000
                and then<=int(self.clock()*1000)<until)
        start,end=date(policy['first']),date(policy['last'])
        require(0<=(end-start).days<31 and start<=day<=end)
        allowed=kinds(policy['kinds'])
        require(selected is None or selected<=allowed)
        store,binding=self.guard.check()
        require(binding==policy.get('binding'))
        return raw,store,selected or allowed

    def count(self,store,day,allowed):
        db=store/'LifeLog.sqlite3'
        dbinfo=db.lstat()
        require(stat.S_ISREG(dbinfo.st_mode) and dbinfo.st_nlink==1 and dbinfo.st_uid==os.getuid()
                and not dbinfo.st_mode&0o077)
        # A live SQLite shared reader must not create WAL state in the vault.
        # LifeLog currently uses the rollback journal. Reject an unfamiliar
        # journaling configuration rather than using stale immutable reads.
        require(not any(os.path.lexists(store/s) for s in ('LifeLog.sqlite3-wal','LifeLog.sqlite3-shm')))
        worker=load_worker('analysis')
        with contextlib.closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True,timeout=1)) as con:
            con.execute('PRAGMA query_only=ON')
            con.execute('PRAGMA trusted_schema=OFF')
            con.execute('PRAGMA temp_store=MEMORY')
            require(con.execute('PRAGMA user_version').fetchone()==(3,))
            require(con.execute('PRAGMA journal_mode').fetchone()[0]=='delete')
            con.execute('BEGIN')
            pair=worker.read_pair(store/'Daily',day.isoformat(),con)
            require(pair is not None)
            rows=pair[1].get('events')
            require(isinstance(rows,list) and len(rows)<=100_000)
            hidden={i for i, in con.execute("SELECT id FROM items WHERE flags<>'' LIMIT 100001")}
            if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ll_review'").fetchone():
                hidden.update(i for i, in con.execute("SELECT id FROM ll_review WHERE state IN ('隐藏','排除') LIMIT 100001"))
            require(len(hidden)<=100_000)
            count=Counter()
            for row in rows:
                k=EVENTS.get(row.get('kind'))
                if k in allowed and not row.get('flags') and row.get('id') not in hidden:
                    count[k]+=1
        return dict(schema=OUT,day=day.isoformat(),records=[dict(kind=k,count=count[k]) for k in sorted(allowed)],
                    total=sum(count.values()))

    def typed_plan(self,expected):
        mod=typed_views()
        require(isinstance(expected,str) and re.fullmatch(r'[0-9a-f]{64}',expected))
        raw=read_private(self.root/mod.PLAN_FILE,mod.MAX_PLAN)
        require(hmac.compare_digest(digest(raw),expected))
        return mod.plan(strict_json(raw),date)

    def authorize_typed(self,req):
        raw,store,allowed=self.authorize((req.token,req.first,req.kinds))
        policy=strict_json(raw)
        require(req.last<=date(policy['last']))
        views,approved=self.typed_plan(policy.get('typed_projection_sha256'))
        require(req.view in views)
        return raw,store,approved

    def typed_result(self,store,req,approved):
        db=store/'LifeLog.sqlite3'
        info=db.lstat()
        require(stat.S_ISREG(info.st_mode) and info.st_uid==os.getuid() and not info.st_mode&0o077 and info.st_nlink==1)
        require(not any(os.path.lexists(store/s) for s in ('LifeLog.sqlite3-wal','LifeLog.sqlite3-shm')))
        worker=load_worker('analysis')
        with contextlib.closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True,timeout=1)) as con:
            con.execute('PRAGMA query_only=ON')
            con.execute('PRAGMA trusted_schema=OFF')
            con.execute('PRAGMA temp_store=MEMORY')
            require(con.execute('PRAGMA user_version').fetchone()==(3,))
            require(con.execute('PRAGMA journal_mode').fetchone()[0]=='delete')
            con.execute('BEGIN')
            hidden={i for i, in con.execute("SELECT id FROM items WHERE flags<>'' LIMIT 100001")}
            if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ll_review'").fetchone():
                hidden.update(i for i, in con.execute("SELECT id FROM ll_review WHERE state<>'' LIMIT 100001"))
            require(len(hidden)<=100_000)
            documents={}
            for day in req.days():
                pair=worker.read_pair(store/'Daily',day,con)
                if pair:documents[day]=pair[1]
            return typed_views().render(req,approved,documents,hidden,EVENTS)

    def status(self):
        self.check_control()
        if not self.policy.exists():return dict(status='not_configured')
        p=strict_json(read_private(self.policy))
        if p.get('enabled') is not True:return dict(status='disabled')
        expires=p.get('expires_ms')
        if type(expires) is not int or int(self.clock()*1000)>=expires:return dict(status='expired')
        try:
            _,binding=self.guard.check()
            require(binding==p.get('binding'))
        except (OSError,ValueError,subprocess.SubprocessError):
            return dict(status='inactive_vault_or_session')
        expected=p.get('typed_projection_sha256')
        try:
            views=sorted(self.typed_plan(expected)[0]) if expected else []
        except (OSError,ValueError,TypeError,KeyError):
            return dict(status='typed_projection_changed',counts_only=True)
        return dict(status='configured',first=date(p['first']).isoformat(),last=date(p['last']).isoformat(),
                    expires_ms=expires,kinds=sorted(kinds(p['kinds'])),typed_views=views)

    def history(self):
        self.check_control()
        if not os.path.lexists(self.root/'audit.ndjson'):return dict(events=[])
        lines=read_private(self.root/'audit.ndjson',MAX_AUDIT).splitlines()[-50:]
        permitted=typed_views().VIEWS.keys()|{'scoped_count'}
        events=[]
        for raw in lines:
            row=strict_json(raw)
            require(isinstance(row,dict) and set(row)=={'at','operation','result'}
                    and type(row['at']) is int and row['operation'] in permitted
                    and row['result'] in ('allowed','denied'))
            events.append(row)
        return dict(events=events)

    def query(self,request):
        self.check_control()
        with os.fdopen(private_fd(self.root/'query.lock',os.O_RDWR|os.O_CREAT),'r+b',buffering=0) as lock:
            try:
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError as e:
                raise GateDenied() from e
            # Throttle failed attempts as well as valid reads across processes.
            # Do not append audit records for floods denied before admission.
            last=lock.read(25)
            now=int(self.clock()*1000)
            if last:require(last.isdigit() and 0<len(last)<25 and now-int(last)>=MIN_GAP_MS)
            lock.seek(0);lock.truncate()
            if lock.write(str(now).encode('ascii'))!=len(str(now)):raise GateDenied()
            os.fsync(lock.fileno())
            operation='scoped_count'
            try:
                if isinstance(request,dict) and 'view' in request:
                    req=typed_views().request(request,date,kinds,TOKEN)
                    operation=req.view
                    authorize=lambda:self.authorize_typed(req)
                    read=lambda root,scope:self.typed_result(root,req,scope)
                else:
                    args=check_request(request)
                    authorize=lambda:self.authorize(args)
                    read=lambda root,scope:self.count(root,args[1],scope)
                first,store,scope=authorize()
                out=read(store,scope)
                # This records an authorized attempt, not a delivery receipt:
                # the post-audit checks below can still suppress the response.
                self.audit('allowed',operation)
                require((first,store,scope)==authorize())
                # Verify current visible content/counts, not a stale snapshot,
                # if the archive or review changes during audit.
                require(out==read(store,scope))
                require((first,store,scope)==authorize())
                self.check_control()
                require(read_private(self.policy)==first and int(self.clock()*1000)<strict_json(first)['expires_ms'])
                return out
            except (OSError,ValueError,TypeError,AttributeError,KeyError,sqlite3.Error,subprocess.SubprocessError,RecursionError):
                with contextlib.suppress(OSError,ValueError):self.audit('denied',operation)
                raise GateDenied() from None


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('command',choices=['grant','revoke','query','status','history'])
    p.add_argument('--control',required=True,help='existing private local control directory')
    p.add_argument('--vault-root','--vault',required=True,help='operator-selected root; never accepted from query JSON')
    modes=p.add_mutually_exclusive_group(required=True)
    modes.add_argument('--synthetic',action='store_true')
    modes.add_argument('--live-app-pid',type=int)
    p.add_argument('--from-day');p.add_argument('--through-day')
    p.add_argument('--kind',action='append',choices=sorted(KINDS))
    p.add_argument('--ttl',type=int,default=120)
    p.add_argument('--typed-plan-sha256',help='SHA-256 of reviewed, private typed_projection.json; omitted for counts-only')
    a=p.parse_args()
    try:
        guard=VaultGuard(a.vault_root,'synthetic' if a.synthetic else 'live',a.live_app_pid)
        gate=Gate(a.control,guard)
        if a.command=='revoke':
            gate.revoke();out={'enabled':False}
        elif a.command=='status':out=gate.status()
        elif a.command=='history':out=gate.history()
        else:
            raw=sys.stdin.buffer.readline(MAX_INPUT+1)
            require(0<len(raw)<=MAX_INPUT)
            if a.command=='grant':
                gate.grant(raw.rstrip(b'\n').decode('ascii'),date(a.from_day),date(a.through_day),kinds(a.kind),a.ttl,a.typed_plan_sha256)
                out={'enabled':True}
            else:out=gate.query(strict_json(raw))
    except (OSError,ValueError,TypeError,AttributeError,KeyError,sqlite3.Error,subprocess.SubprocessError,RecursionError):
        print('{"error":"local_read_denied"}')
        return 1
    print(json.dumps(out,ensure_ascii=False,sort_keys=True,separators=(',',':')))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
