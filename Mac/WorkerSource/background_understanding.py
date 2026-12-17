"""A short batch of individually committed model pages under one revocable lease."""
import contextlib
import fcntl
import os
import re
import sqlite3
import stat
import time

LEASE=re.compile(r'[0-9a-f]{32}\Z')
LEASE_AGE_NS=8_000_000_000
BATCH_PAGES=2
BATCH_SECONDS=80.0


def private_fd(path,create=False):
    flags=os.O_RDONLY|os.O_CLOEXEC|os.O_NOFOLLOW|os.O_NONBLOCK
    if create:flags=os.O_RDWR|os.O_CREAT|os.O_CLOEXEC|os.O_NOFOLLOW|os.O_NONBLOCK
    fd=os.open(path,flags,0o600)
    try:
        st=os.fstat(fd)
        if (not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid()
                or st.st_nlink!=1 or st.st_mode & 0o077
                or not os.path.samestat(st,path.lstat())):
            raise ValueError('委托文件权限或状态异常')
        return fd
    except BaseException:
        os.close(fd);raise


def check_lease(home,token,parent):
    # Only an empty timestamp marker, never user text, inside the open vault.
    if not parent or os.getppid()!=parent:raise ValueError('应用已退出')
    p=home/('.understanding-lease-'+token)
    fd=private_fd(p)
    try:
        st=os.fstat(fd)
        if st.st_size!=0 or not -1_000_000_000<=time.time_ns()-st.st_mtime_ns<=LEASE_AGE_NS:
            raise ValueError('后台整理暂缓')
    finally:os.close(fd)


def request(payload,queue):
    kinds=payload.get('kinds');token=payload.get('lease')
    if (set(payload)!={'mode','kinds','lease'} or payload['mode'] not in ('understand_auto_tick','understand_auto_retry')
            or not isinstance(token,str) or not LEASE.fullmatch(token)
            or not isinstance(kinds,list) or not 1<=len(kinds)<=len(queue.MODEL_KINDS)
            or any(not isinstance(k,str) or k not in queue.MODEL_KINDS for k in kinds)
            or len(kinds)!=len(set(kinds))):
        raise ValueError('后台理解任务或同意范围无效')
    return token,kinds


def run(c,home,api,stats,args,payload,*,modules=None,clock_check=check_lease,max_pages=BATCH_PAGES):
    queue,model,read_projection=modules or [
        api.research_worker('understanding_queue'),api.research_worker('understanding_model'),
        api.research_worker('understandings')
    ]
    if not getattr(args,'vault_id',None):raise ValueError('后台理解只在已解锁的加密库运行')
    token,kinds=request(payload,queue)
    parent=getattr(args,'session_parent',None)
    session=None
    lease_file=None
    def lease():
        nonlocal session,lease_file
        if modules is None:
            try:
                stamp=model.session_stamp(home,api,args)
                if session is not None and stamp!=session:raise ValueError('vault_replaced')
                session=stamp
            except (OSError,ValueError) as e:raise model.Cancelled('vault_replaced') from e
        try:
            clock_check(home,token,parent)
            marker=(home/('.understanding-lease-'+token)).lstat()
            if lease_file is not None and not os.path.samestat(marker,lease_file):
                raise ValueError('marker_replaced')
            lease_file=marker
        except (ValueError,OSError) as e:raise model.Cancelled('user_interrupted') from e
    def progress(state,seeded,reason=None):
        result=dict(state=state,seeded=seeded,counts=queue.model_status(c,kinds))
        if reason in queue.MODEL_REASONS:result['reason']=reason
        return result
    try:lease()
    except model.Cancelled as e:
        return dict(state='paused',reason='vault_replaced' if e.args==('vault_replaced',) else 'user_interrupted',
                    seeded=False,counts={})
    # Singleton for the scheduler, not a SQLite transaction held across
    # inference. An older interrupted claim is reclaimed under this file lock.
    try:fd=private_fd(home/'.understanding-scheduler.lock',create=True)
    except (OSError,ValueError):return dict(state='gate_unavailable',seeded=False,counts={})
    try:
        try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return dict(state='working',seeded=False,counts={})
        version=':'.join((model.VERSION,model.WEIGHT_SHA,model.RUNTIME_SHA))
        deadline=time.monotonic()+BATCH_SECONDS
        seeded=False
        for turn in range(min(BATCH_PAGES,max(1,max_pages))):
            try:lease()
            except (ValueError,OSError):return progress('paused',seeded)
            c.execute('BEGIN IMMEDIATE')
            if turn==0:queue.model_setup(c,version)
            job,seeded,status=queue.model_claim(c,kinds,api.now(),token,turn==0 and payload['mode']=='understand_auto_retry')
            c.commit()
            if not job:return progress(out['status'] if turn and status=='idle' else status,seeded)
            ref,_,seq,offset,_,_,_=job
            db=(home/'LifeLog.sqlite3').as_uri()+'?mode=ro'
            def checkpoint():
                if time.monotonic()>=deadline:raise model.Cancelled('background_batch_timeout')
                lease()
                try:
                    # Read outside the adapter connection's write transaction so
                    # the current source-change trigger is visible while inference runs.
                    with contextlib.closing(sqlite3.connect(db,uri=True,timeout=.2)) as probe:
                        row=probe.execute(f"SELECT 1 FROM {queue.MODEL_TABLE} WHERE ref=? AND owner=? AND last_seq=? AND state='working'",
                                          (ref,token,seq)).fetchone()
                except (OSError,ValueError,sqlite3.Error) as e:
                    raise model.Cancelled('source_read_failed') from e
                if not row:raise model.Cancelled('privacy_revoked')
            try:
                checkpoint()
                data=read_projection.extract(c,home,api,stats,ref)
                if not data:out={'status':'retired'}
                elif data[0]['record_kind'] not in kinds:out={'status':'retired'}
                elif not data[1].strip() or data[3]=='metadata':
                    out={'status':'extraction'} # requeued by subsequent recognition update
                else:
                    args.background_checkpoint=checkpoint
                    out=model.run(c,home,api,stats,args,{'mode':'understand_model','ref':ref,
                                                        'offset':offset,'confirmed':True})
                    # Adapter independently checks the input hash before writing; an
                    # exception here rolls back its writes together with the queue.
                    checkpoint()
            except model.Cancelled as e:
                code=e.args[0] if e.args and type(e.args[0]) is str and e.args[0] in queue.MODEL_REASONS else 'user_interrupted'
                c.rollback();out={'status':'cancelled','reason':code}
            except (ValueError,OSError,sqlite3.Error):
                c.rollback();out={'status':'failed','reason':'source_read_failed'}
            finally:
                if hasattr(args,'background_checkpoint'):del args.background_checkpoint
            # Do not hold a DB transaction across pages or an inference call.
            if out.get('reason')=='vault_replaced':
                c.rollback()
                return dict(state='paused',reason='vault_replaced',seeded=seeded,counts={})
            queue.model_finish(c,job,token,api.now(),out)
            c.commit()
            if out['status'] not in ('ready','partial','no_supported_spans','empty','source_window_too_long'):
                break
        return progress(out['status'],seeded,out.get('reason'))
    finally:os.close(fd)
