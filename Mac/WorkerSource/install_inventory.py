"""Local duplicate inspector. No vault access, delete, overwrite, or arbitrary move API."""
import ctypes
import hashlib
import json
import os
import plistlib
import pwd
import re
import stat
import subprocess
import sys
import uuid
from contextlib import contextmanager
from pathlib import Path

BUNDLE = "local.personal.LifeLog"
NAME = "LifeLog.app"
KEEP = Path("/Applications/LifeLog.app")
FLAGS = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY | os.O_CLOEXEC
VERSION = r"(?:0|[1-9]\d{0,7})(?:\.(?:0|[1-9]\d{0,7})){1,2}"
LEGACY = re.compile(r"LifeLog-(" + VERSION + r")(\.app)?", re.ASCII)
RESOURCES = set("""AppIcon.icns Check.png BuildProvenance.txt Dia.applescript
timeline.html lifelog.py activity_display.py background_understanding.py chat_synthesis.py local_vault_read.py local_typed_views.py analysis.py atlas.py
behavior_evidence.py chat_history.py chat_proof.py chat_queries.py comparison.py layers.py
media_evidence.py memory.py mt5_collector.py mt5_history.py paths.py period_reports.py
recognition.py research.py research_observations.py research_visibility.py
retention_evidence.py statistics.py trade_intake.py trade_lifecycle.py trade_observed.py
trade_replay.py understanding_model.py understanding_queue.py understandings.py vault.py
install_inventory.py""".split())
# CP40 candidate modules are part of the verified running bundle only. Do not
# increase the set of legacy bundles eligible for an automatic move.
CURRENT_RESOURCES = frozenset({"grounded_relations.py", "meaning.py", "related_evidence.py", "recap.py", "statistics_daily.py"})


class Refused(Exception):
    pass


@contextmanager
def directory(path):
    """Disallow links at *all* components, including Applications and its parent."""
    if not path.is_absolute() or ".." in path.parts or path.anchor != "/":
        raise Refused("目录无效。")
    fd = os.open("/", FLAGS)
    try:
        for name in path.parts[1:]:
            new = os.open(name, FLAGS, dir_fd=fd)
            os.close(fd)
            fd = new
        yield fd
    finally:
        os.close(fd)


def identity(s):
    return (s.st_dev, s.st_ino)


def label(v, b):
    if not (isinstance(v, str) and re.fullmatch(VERSION, v, re.ASCII)
            and isinstance(b, str) and re.fullmatch(r"[0-9]{1,10}", b)):
        raise Refused("版本格式未知。")
    parts = [int(x) for x in v.split(".")]
    return tuple(parts + [0] * (3 - len(parts)) + [int(b)])


def regular(fd, name, dev):
    s = os.stat(name, dir_fd=fd, follow_symlinks=False)
    if not (stat.S_ISREG(s.st_mode) and s.st_dev == dev and s.st_nlink == 1
            and 0 < s.st_size <= 120 * 1024 * 1024):
        raise Refused("程序中有链接、其他卷或异常文件。")
    return s


def metadata(app):
    with directory(app / "Contents") as fd:
        size = regular(fd, "Info.plist", os.fstat(fd).st_dev).st_size
        if size > 65536:
            raise Refused("元数据过大。")
        with os.fdopen(os.open("Info.plist", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                               dir_fd=fd), "rb") as f:
            raw = f.read(65537)
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode) or len(raw) != size:
                raise Refused("元数据已发生变化。")
        try:
            info = plistlib.loads(raw)
        except Exception as exc:
            raise Refused("元数据不可识别。") from exc
        if not isinstance(info, dict) or info.get("CFBundleIdentifier") != BUNDLE:
            raise Refused("不是 LifeLog 程序。")
        v, b = info.get("CFBundleShortVersionString"), info.get("CFBundleVersion")
        return v, b, label(v, b), (info.get("CFBundlePackageType") == "APPL"
                                    and info.get("CFBundleExecutable") == "LifeLog"
                                    and info.get("CFBundleName") == "LifeLog")


def seal(path, verified_current=False):
    """Reject unexpected content before invoking codesign. Never descend into user folders."""
    digest = hashlib.sha256()
    # Bundled runtime is recognized only for the standard, currently running
    # package which is never moved by this tool. Older unknown app layouts stay read-only.
    runtime_dir = set()
    if verified_current:
        fdir = path / "Contents/Resources/Python"
        if os.path.lexists(fdir):
            with directory(fdir) as runtime, directory(fdir / "bin") as binfd:
                if not (regular(binfd,"python3.11",os.fstat(runtime).st_dev).st_mode & 0o111):
                    raise Refused("候选版运行时位置或结构异常。")
                digest.update(repr(tuple(identity(os.fstat(x)) for x in (runtime,binfd))).encode())
            runtime_dir = {"Python"}
    resource_files = RESOURCES | CURRENT_RESOURCES if verified_current else RESOURCES
    with directory(path) as root:
        device = os.fstat(root).st_dev
        for sub, directories, files, required in (
            ("", {"Contents"}, set(), set()),
            ("Contents", {"Resources", "MacOS", "_CodeSignature"}, {"Info.plist"}, {"Info.plist"}),
            ("Contents/MacOS", set(), {"LifeLog"}, {"LifeLog"}),
            ("Contents/_CodeSignature", set(), {"CodeResources"}, {"CodeResources"}),
            ("Contents/Resources", runtime_dir, resource_files, {"lifelog.py"}),
        ):
            with directory(path / sub) as fd:
                here = os.fstat(fd)
                names = set(os.listdir(fd))
                if (here.st_dev != device or not (required | directories) <= names
                        or not names <= directories | files):
                    raise Refused("含未知项目或程序结构异常，只读展示。")
                digest.update(repr((sub, identity(here), here.st_mtime_ns)).encode())
                for name in sorted(names - directories):
                    s = regular(fd, name, device)
                    if name == "LifeLog" and not s.st_mode & 0o111:
                        raise Refused("可执行文件无效。")
                    digest.update(repr((name, identity(s), s.st_mtime_ns, s.st_ctime_ns, s.st_size)).encode())
    return digest.hexdigest()


def signature(app):
    # Ad-hoc confirms integrity and identifier, NOT publisher identity.
    try:
        result = subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict",
                                 "-R=identifier \"" + BUNDLE + "\"", str(app)],
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, timeout=10, check=False)
    except (subprocess.TimeoutExpired, OSError):
        return False
    return result.returncode == 0


def canonical(app, verified_current=False):
    v, b, number, valid = metadata(app)
    if not valid:
        raise Refused("程序结构异常。")
    fingerprint = seal(app, verified_current)
    if not signature(app) or seal(app, verified_current) != fingerprint or metadata(app) != (v, b, number, valid):
        raise Refused("签名或文件状态未通过复核。")
    return number, fingerprint


def candidates(root):
    with directory(root) as fd:
        yield root / NAME, None
        hits = 0
        for name in sorted(os.listdir(fd)):
            if re.fullmatch(r'LifeLog(?: (?:copy|副本|[0-9]{1,4})|\s*\([0-9]{1,4}\))\.app',name,re.I):
                hits+=1
                if hits>48:raise Refused("历史安装位置过多，只显示前 48 项。")
                yield root / name, 'readonly'
                continue
            match = LEGACY.fullmatch(name)
            if not match:
                continue
            hits += 1
            if hits > 48:
                raise Refused("历史安装位置过多，只显示前 48 项。")
            yield (root / name if match[2] else root / name / NAME), match[1]


def inspect(keep, user_apps, current, running):
    warnings, rows = set(), []
    keep_seal = None
    if current == str(keep):
        try:
            keep_seal = canonical(keep, verified_current=True)
        except (Refused, OSError):
            warnings.add("标准安装的签名或结构未确认，已禁止移走。")
    else:
        warnings.add("请从 /Applications/LifeLog.app 启动后再管理旧版。")
    for root in (keep.parent, user_apps):
        try:
            for old in (root / 'LifeLogVoice.app',root / 'LifeLogVoice-1.0/LifeLogVoice.app'):
                try:
                    with directory(old):
                        warnings.add("发现独立语音程序路径 "+str(old)+"。同步已内置，请退出旧程序并核对登录项，保留录音和配置。")
                except (FileNotFoundError,NotADirectoryError):pass
                except (Refused,OSError):warnings.add("旧语音目录无法核实，已跳过。")
            for app, hint in candidates(root):
                try:
                    v, b, number, valid = metadata(app)
                except FileNotFoundError:
                    continue
                except (OSError, Refused):
                    warnings.add("部分同名位置无权限、含链接或身份不符，已跳过。")
                    continue
                ticket = None
                live = str(app) in running or str(app) == current
                if app == keep:
                    reason = "推荐保留 · 标准位置"
                elif live:
                    reason = "正在运行，请先正常退出"
                elif hint=='readonly':
                    reason = "疑似 Finder 副本，仅供核对，请先检查登录项与 Dock"
                elif not valid or (hint and hint != v):
                    reason = "结构或版本与位置不符，只读展示"
                elif not keep_seal or number >= keep_seal[0]:
                    reason = "未确认是更早版本，仅供核对"
                else:
                    try:
                        n, stamp = canonical(app)
                        if number != n:
                            raise Refused("目录已变化。")
                        ticket = hashlib.sha256(repr((str(app), v, b, stamp, keep_seal)).encode()).hexdigest()
                        reason = "符合移走条件 · 不会移走父目录"
                    except (Refused, OSError):
                        reason = "签名、结构或权限异常，仅供核对"
                rows.append(dict(id=str(app), version=v, build=b, running=live,
                                 reason=reason, ticket=ticket))
        except FileNotFoundError:
            continue
        except Refused as exc:
            warnings.add(str(exc))
        except OSError:
            warnings.add("有安装目录无权限或为链接，未扫描。")
    return rows, sorted(warnings)


def exclusive_rename(src, name, dst, target):
    lib = ctypes.CDLL(None, use_errno=True)
    rename = lib.renameatx_np if sys.platform == "darwin" else lib.renameat2
    rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    rename.restype = ctypes.c_int
    if rename(src, os.fsencode(name), dst, os.fsencode(target), 4 if sys.platform == "darwin" else 1):
        raise OSError(ctypes.get_errno(), "原子移走失败")


def move(keep, user_apps, support, current, running, ticket, idle):
    # Consent binds to the exact scanned snapshot, never a path supplied by a caller.
    if not isinstance(ticket, str) or not re.fullmatch("[0-9a-f]{64}", ticket):
        raise Refused("操作未经确认。")
    rows, _ = inspect(keep, user_apps, current, running)
    selected = [row for row in rows if row["ticket"] == ticket]
    if len(selected) != 1:
        raise Refused("选择已过期，请重新核对。")
    row = selected[0]
    path = Path(row["id"])
    name = "LifeLog Rollback"
    target = "LifeLog-{}-{}-{}.lifelog-backup".format(row["version"], row["build"], uuid.uuid4().hex)
    with directory(path.parent) as src, directory(support) as base:
        try:
            os.mkdir(name, 0o700, dir_fd=base)
        except FileExistsError:
            pass
        with directory(support / name) as dst, directory(path) as appfd:
            ds = os.fstat(dst)
            here = identity(os.fstat(appfd))
            if (ds.st_uid != os.getuid() or ds.st_mode & 0o077 or ds.st_dev != here[0]
                    or identity(os.stat(name, dir_fd=base, follow_symlinks=False)) != identity(ds)):
                raise Refused("回滚位置不安全或不在同一卷。")
            expected = canonical(keep, verified_current=True)
            number, stamp = canonical(path)
            check = hashlib.sha256(repr((str(path), row["version"], row["build"], stamp, expected)).encode()).hexdigest()
            if (check != ticket or number >= expected[0] or not idle()
                    or identity(os.stat(path.name, dir_fd=src, follow_symlinks=False)) != here):
                raise Refused("检测到程序、工作进程或目录变化，已停止。")
            exclusive_rename(src, path.name, dst, target)
            try:
                if identity(os.stat(target, dir_fd=dst, follow_symlinks=False)) != here:
                    raise Refused("移动时身份发生变化。")
                if seal(support / name / target) != stamp or canonical(keep, verified_current=True) != expected:
                    raise Refused("移动后内容发生变化。")
            except (Refused, OSError) as exc:
                try:
                    exclusive_rename(dst, target, src, path.name)
                except OSError:
                    raise Refused("请人工核对回滚位置：" + str(support / name / target)) from exc
                raise Refused("检测到竞争，已退回原位置。") from exc
    return str(support / name / target)


def quiet():
    # This helper must be invoked by the sole, canonical GUI parent, not
    # directly from a shell or a duplicate. No arguments or documents logged.
    if sys.platform != "darwin":
        return False
    buf = ctypes.create_string_buffer(4096)
    size = ctypes.CDLL("/usr/lib/libproc.dylib").proc_pidpath(os.getppid(), buf, len(buf))
    if size <= 0 or buf.value != os.fsencode(KEEP / "Contents/MacOS/LifeLog"):
        return False
    for flags, query, expected in (("-x", "LifeLog", {str(os.getppid())}),
                                    ("-x", "LifeLogVoice", set()),
                                    ("-f", r"[.]app/Contents/Resources/lifelog[.]py", set())):
        check = subprocess.run(["/usr/bin/pgrep", "-U", str(os.getuid()), flags, query],
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=3)
        if check.returncode not in (0, 1) or set(check.stdout.decode("ascii").split()) != expected:
            return False
    return True


def main():
    home = Path(pwd.getpwuid(os.getuid()).pw_dir)
    current = str(Path(__file__).parents[2])
    running = set(sys.argv[4:])
    if sys.argv[1] == "confirmed-move":
        if current != str(KEEP) or metadata(KEEP)[:2] != tuple(sys.argv[2:4]):
            raise Refused("当前进程与标准安装版本不同，请先退出并重新打开。")
    if sys.argv[1] == "inventory":
        rows, warnings = inspect(KEEP, home / "Applications", current, running)
        return dict(copies=rows, warnings=warnings)
    if sys.argv[1] == "confirmed-move":
        result = move(KEEP, home / "Applications", home / "Library/Application Support", current,
                      running, sys.stdin.buffer.read(65).decode("ascii"), quiet)
        return dict(saved=result)
    raise Refused("不支持的操作。")


if __name__ == "__main__":
    try:
        print(json.dumps(main()))
    except Refused as err:
        print(json.dumps(dict(error=str(err))))
    except (OSError, ValueError, subprocess.TimeoutExpired, IndexError, AttributeError):
        print(json.dumps(dict(error="目录权限、签名、工作进程或同卷条件未满足，请重新核对。")))
