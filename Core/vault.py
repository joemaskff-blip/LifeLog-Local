"""Encrypted working store for the macOS app. Never use the mount point as fallback storage."""
import os
import plistlib
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path
from stat import S_ISDIR
from xml.parsers.expat import ExpatError

IMAGE="LifeLog.sparsebundle"
MOUNT="Unlocked"
STORE="Records"
MARK=".lifelog-id"

def mounted_here(root):
    volume=root/MOUNT
    if not volume.exists():return False
    if volume.is_symlink() or not volume.is_dir():
        raise ValueError("资料库挂载目录异常")
    return os.path.ismount(volume) and volume.stat().st_dev!=root.stat().st_dev

def belongs(root):
    p=subprocess.run(["/usr/bin/hdiutil","info","-plist"],stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
    if p.returncode:return False
    info=plistlib.loads(p.stdout)
    for image in info.get("images",[]):
        if Path(image.get("image-path","")).resolve()!=(root/IMAGE).resolve():continue
        for part in image.get("system-entities",[]):
            if part.get("mount-point") and Path(part["mount-point"]).resolve()==(root/MOUNT).resolve():
                return True
    return False

def check(root,identity):
    store=root/MOUNT/STORE
    if (not identity or root.is_symlink() or not mounted_here(root)
        or store.is_symlink() or not store.is_dir() or (store/MARK).is_symlink()
        or (store/MARK).read_text(encoding="ascii")!=identity):
        raise ValueError("加密资料库未就绪，已停止读写，请重新打开应用")
    return store

def checked_target(target,command,identity):
    # A recovery operation and its readback address a fresh child of Records.
    recovery=command in ("restore","unseal")
    child=target.parent.name==STORE and target.name.startswith("Restored-")
    if recovery and not child:raise ValueError("恢复目标必须为新的独立目录")
    if child and (target.is_symlink() or not (recovery or command=="list" and target.is_dir())):
        raise ValueError("仅允许验证已有的恢复副本")
    store=target.parent if child else target
    if store.name!=STORE or store.parent.name!=MOUNT or check(store.parent.parent,identity)!=store:
        raise ValueError("目标不在当前加密卷中")
    return store

def lock(root,disk):
    # A newly closed store can still be held briefly by a system helper.
    # Retries always verify ownership again and never force a detach.
    for delay in (0,1.0,2.0):
        if delay:time.sleep(delay)
        if not mounted_here(root):return
        if not belongs(root):raise ValueError("无法确认挂载卷归属，未推出任何卷")
        try:disk(["detach",str(root/MOUNT)])
        except ValueError as exc:
            if not mounted_here(root):return
            if delay==2.0:
                raise ValueError("加密卷仍在使用。请先关闭原件、预览和占用资料库的窗口，再重试退出。") from exc
        else:
            if not mounted_here(root):return
    raise ValueError("加密卷尚未推出")

def require_encrypted(image,*,creating=False,recheck=False):
    # Do not print paths, raw plist, stderr or credentials. A diagnostic
    # category is not a permission: only a verified boolean true is accepted.
    phase="创建后" if creating else "重新打开前"
    def denied(reason):
        return ValueError(f"无法确认镜像已加密，已停止打开（{phase}：{reason}）")
    # After a graceful detach DiskImages may not be ready to probe yet.
    # Recheck only a command failure on the identical existing sparsebundle.
    # Never retry a valid negative/malformed result, and never mount without true.
    delays=(0,.35,.9) if recheck and not creating else (0,)
    def identity():
        try:st=image.lstat()
        except OSError:raise denied("系统加密检查期间镜像已变化") from None
        if not S_ISDIR(st.st_mode):raise denied("系统加密检查期间镜像已变化")
        return st.st_dev,st.st_ino
    expected=identity() if len(delays)>1 else None
    for delay in delays:
        if delay:time.sleep(delay)
        if expected is not None and expected!=identity():raise denied("系统加密检查期间镜像已变化")
        try:
            result=subprocess.run(["/usr/bin/hdiutil","isencrypted","-plist",str(image)],timeout=8,
                stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
        except (OSError,subprocess.TimeoutExpired):
            raise denied("无法完成系统加密检查") from None
        if not result.returncode:break
    if expected is not None and expected!=identity():raise denied("系统加密检查期间镜像已变化")
    if result.returncode:
        raise denied("系统加密检查未成功") from None
    try:info=plistlib.loads(result.stdout)
    except (ValueError,TypeError,OverflowError,RecursionError,plistlib.InvalidFileException,ExpatError):
        raise denied("系统加密检查返回无效数据") from None
    if not isinstance(info,dict) or type(info.get("encrypted")) is not bool:
        raise denied("系统未返回有效的加密状态") from None
    if info["encrypted"] is not True:
        raise denied("系统报告镜像未加密") from None

def unlock(root,create,secret,disk):
    if sys.platform!="darwin":raise ValueError("加密资料库需要 macOS")
    root.mkdir(parents=True,mode=0o700,exist_ok=True)
    if root.is_symlink() or root.stat().st_uid!=os.getuid() or root.stat().st_mode & 0o077:
        raise ValueError("资料库目录权限异常，请检查后重试")
    image=root/IMAGE
    mount=root/MOUNT
    store=mount/STORE
    anchor=root/"Identity"
    if image.is_symlink() or anchor.is_symlink():raise ValueError("资料库路径异常")
    if mounted_here(root):
        # A previous crash may leave the volume open. Never reuse it without authentication.
        lock(root,disk)
    if create:
        if os.path.lexists(image) or anchor.exists():
            raise ValueError("本机已有资料库，拒绝覆盖或重建")
        if shutil.disk_usage(root).free < 1024<<20:raise ValueError("创建资料库至少需要 1 GiB 空闲空间")
        disk(["create","-type","SPARSEBUNDLE","-size","32g","-fs","APFS",
              "-volname","LifeLog Local","-encryption","AES-256","-stdinpass",str(image)],secret)
    if not image.is_dir():raise ValueError("没有找到加密资料库，请恢复原有镜像")
    require_encrypted(image,creating=create,recheck=not create)
    mount.mkdir(mode=0o500,exist_ok=True)
    if any(mount.iterdir()):raise ValueError("挂载目录非空，已停止操作")
    mount.chmod(0o500)
    disk(["attach","-nobrowse","-noautoopen","-owners","on","-stdinpass","-mountpoint",str(mount),str(image)],secret)
    try:
        if not mounted_here(root) or not belongs(root):raise ValueError("无法确认加密卷挂载状态")
        if not anchor.exists():
            if store.is_symlink():raise ValueError("资料目录异常")
            store.mkdir(mode=0o700,exist_ok=True)
            if not (store/MARK).exists():
                if any(store.iterdir()):raise ValueError("资料库标识缺失，拒绝覆盖")
                with (store/MARK).open("x",encoding="ascii") as f:
                    f.write(uuid.uuid4().hex);f.flush();os.fsync(f.fileno())
            value=(store/MARK).read_text(encoding="ascii")
            if uuid.UUID(hex=value).hex!=value:raise ValueError("资料库标识无效")
            with anchor.open("x",encoding="ascii") as f:
                f.write(value);f.flush();os.fsync(f.fileno())
        identity=anchor.read_text(encoding="ascii")
        check(root,identity)
        return {"identity":identity}
    except BaseException:
        if mounted_here(root) and belongs(root):lock(root,disk)
        raise
