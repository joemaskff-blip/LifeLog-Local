"""Optional foreground sampler, no installation or background service."""
import argparse
import csv
import datetime
import os
import re
import subprocess
import sys
import time
from pathlib import Path

def summarize(rows):
    processes={}
    selected=set()
    for line in rows.splitlines():
        parts=line.strip().split(None,4)
        if len(parts)!=5:continue
        pid,parent,rss,cpu,command=parts
        if command.endswith("/LifeLog.app/Contents/MacOS/LifeLog") or command=="LifeLog":
            selected.add(pid)
        processes[pid]=(parent,int(rss),float(cpu))
    while True:
        children={pid for pid,(parent,_,_) in processes.items() if parent in selected}
        if not children-selected:break
        selected.update(children)
    return (len(selected),sum(processes[p][1] for p in selected),
            round(sum(processes[p][2] for p in selected),2))

def run(*args):
    return subprocess.check_output(args,text=True,encoding='utf-8',errors='replace',
                                   env={**os.environ,'LC_ALL':'C'},timeout=30)

def sample():
    # Never write process names, arguments, paths or file content to the CSV.
    metrics=summarize(run('/bin/ps','-axww','-o','pid=,ppid=,rss=,%cpu=,comm='))
    swap=run('/usr/sbin/sysctl','-n','vm.swapusage')
    match=re.search(r'used\s*=\s*([0-9.]+)([KMGT])',swap)
    swap_mib=round(float(match[1])*1024**("KMGT".index(match[2])-1),2) if match else ''
    return (*metrics,swap_mib)

def main():
    p=argparse.ArgumentParser(description='仅在本机输出资源采样，不上传任何内容')
    p.add_argument('--hours',type=float,default=24)
    p.add_argument('--seconds',type=int,default=60)
    args=p.parse_args()
    if sys.platform!='darwin' or not 0<args.hours<=168 or args.seconds<10:
        p.error('需要 macOS，时长 0 至 168 小时，间隔至少 10 秒')
    os.umask(0o077)
    folder=Path.home()/'Library/Application Support/LifeLog Local Metrics'
    folder.mkdir(exist_ok=True,parents=True)
    store=folder.parent/'LifeLog Local Vault'/'LifeLog.sparsebundle'
    start=time.monotonic()
    end=start+args.hours*3600
    next_disk=start
    stamp=datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
    path=folder/(stamp+'.csv')
    print(path,flush=True)
    with path.open('x',newline='',encoding='utf8') as f:
        writer=csv.writer(f)
        writer.writerow(['utc','processes','rss_KiB','cpu_pct','system_swap_MiB','vault_bundle_KiB'])
        while True:
            now=time.monotonic()
            disk=''
            if now>=next_disk or now>=end:
                try:disk=int(run('/usr/bin/du','-sk',str(store)).split()[0]) if store.is_dir() else 0
                except (OSError,subprocess.SubprocessError,ValueError):pass
                next_disk=now+3600
            try:metrics=sample()
            except (ValueError,OSError,subprocess.SubprocessError):metrics=['']*4
            writer.writerow([datetime.datetime.now(datetime.timezone.utc).isoformat(),*metrics,disk])
            f.flush()
            if now>=end:break
            time.sleep(max(0,min(args.seconds,end-time.monotonic())))
if __name__=='__main__':
    try:main()
    except KeyboardInterrupt:pass
