"""Build-only CPython payload for LifeLog R2. No user or runtime downloads."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import plistlib
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import unicodedata

VERSION = "3.11.18"
RELEASE = "20261211"
URL = ("https://github.com/astral-sh/python-build-standalone/releases/download/"
       "20261211/cpython-3.11.18%2B20261211-aarch64-apple-darwin-install_only_stripped.tar.gz")
DIGEST = "4b206adc9ae9d1e0cb8047e46321f441a1161f5aa894b9ec4a9aa2a48b7b120b"
MAX_ARCHIVE = 28 * 1024 * 1024
MAX_RUNTIME = 68 * 1024 * 1024
ROOT = Path(__file__).resolve().parents[1]
LICENSES = ROOT / "Mac" / "RuntimeLicenses"
PAYLOAD = Path("Contents/Resources/Python")
EXE = Path("bin/python3.11")
MACHO = {b"\xcf\xfa\xed\xfe", b"\xfe\xed\xfa\xcf", b"\xca\xfe\xba\xbe",
         b"\xbe\xba\xfe\xca", b"\xca\xfe\xba\xbf", b"\xbf\xba\xfe\xca"}


def require(condition, error):
    if not condition:
        raise ValueError(error)


class HTTPSOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, url):
        # Don't follow downgrade redirects. The immutable checksum is mandatory as well.
        require(url.startswith("https://"), "refusing non-HTTPS runtime redirect")
        return super().redirect_request(request, fp, code, msg, headers, url)


def download(target):
    opener = urllib.request.build_opener(HTTPSOnly)
    h = hashlib.sha256()
    size = 0
    with opener.open(URL, timeout=60) as src, target.open("xb") as dst:
        while chunk := src.read(128 * 1024):
            size += len(chunk)
            require(size <= MAX_ARCHIVE, "runtime archive too large")
            h.update(chunk)
            dst.write(chunk)
    require(h.hexdigest() == DIGEST, "CPython archive digest mismatch")


def extract(archive, runtime):
    """Bound uncompressed bytes, reject special files, never create symlinks."""
    total = 0
    seen = set()
    runtime.mkdir()
    with tarfile.open(archive, "r|gz") as bundle:
        for i, item in enumerate(bundle, 1):
            p = PurePosixPath(item.name)
            require(i <= 3000 and item.size <= 24 * 1024 * 1024 and item.size >= 0,
                    "runtime member or member count too large")
            require(item.name == p.as_posix() and p.parts[:1] == ("python",)
                    and len(p.parts) >= 2 and ".." not in p.parts and "\\" not in item.name,
                    "unexpected archive path")
            require(item.isfile() or item.isdir() or item.issym(), "unexpected archive member type")
            rel = Path(*p.parts[1:])
            # HFS defaults to case-insensitive and normalization-insensitive path lookups.
            key = unicodedata.normalize("NFD", str(rel)).casefold()
            require(key not in seen, "duplicate archive path")
            seen.add(key)
            total += item.size
            require(total <= MAX_RUNTIME, "expanded runtime archive too large")
            # No compilers, package installers, headers, test/debug artifacts outside stdlib,
            # or convenience aliases. Preserve the clean CPython standard-library tree.
            if not item.isfile() or not (rel == EXE or rel.parts[0] == "lib"):
                continue
            if any(part in ("site-packages", "ensurepip", "pkgconfig", "__pycache__") for part in rel.parts):
                continue
            target = runtime / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            with closing(bundle.extractfile(item)) as src, target.open("xb") as dst:
                shutil.copyfileobj(src, dst, length=128 * 1024)
            require(target.stat().st_size == item.size, "truncated runtime file")
            target.chmod(0o755 if item.mode & 0o111 else 0o644)
    require((runtime / EXE).is_file() and (runtime / "lib/python3.11/LICENSE.txt").is_file(),
            "CPython executable or license missing")


def sign_runtime(runtime):
    signed = set()
    for path in sorted(runtime.rglob("*")):
        if not path.is_file():
            continue
        with path.open("rb") as handle:
            if handle.read(4) not in MACHO:
                continue
        arches = subprocess.check_output(["/usr/bin/lipo", "-archs", path], text=True, timeout=30)
        require("arm64" in arches.split(), "bundled runtime contains non-ARM64 code: " + str(path.relative_to(runtime)))
        subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", path], check=True, timeout=30)
        subprocess.run(["/usr/bin/codesign", "--verify", "--strict", path], check=True, timeout=30)
        signed.add(path.relative_to(runtime))
    require(EXE in signed and Path("lib/libpython3.11.dylib") in signed, "missing signed runtime")
    return len(signed)


def verify_runtime(app):
    runtime = (app / PAYLOAD).resolve(strict=True)
    python = runtime / EXE
    p = app / "Contents/Info.plist"
    require(plistlib.loads(p.read_bytes()).get("LifeLogBundledPython") is True,
            "missing signed bundled-runtime declaration")
    require(python.is_file() and not python.is_symlink(), "invalid bundled executable")
    require((runtime / "Notices/LICENSE.cpython.txt").is_file(), "missing component license")
    # A relocatable Python distribution includes data and executable modules
    # together. The outer bundle seals it as resources; explicitly verify
    # every nested native signature as well, before running the interpreter.
    verified = set()
    for item in sorted(runtime.rglob("*")):
        if not item.is_file():
            continue
        with item.open("rb") as handle:
            if handle.read(4) not in MACHO:
                continue
        subprocess.run(["/usr/bin/codesign", "--verify", "--strict", item], check=True, timeout=30)
        verified.add(item.relative_to(runtime))
    require(EXE in verified and Path("lib/libpython3.11.dylib") in verified,
            "missing verified nested runtime signatures")
    with tempfile.TemporaryDirectory(prefix="lifelog-python-smoke-") as d:
        env = {"PATH": "/usr/bin:/bin", "HOME": d, "TMPDIR": d, "LC_ALL": "C"}
        smoke = '''
import _ctypes, bz2, math, lzma, platform, sqlite3, ssl, sys
from pathlib import Path
expected = Path(sys.argv[1])
assert Path(sys.prefix).resolve() == expected
assert Path(sys.base_prefix).resolve() == expected
assert Path(sys.executable).resolve().is_relative_to(expected)
assert platform.machine() == 'arm64' and platform.python_version() == sys.argv[2]
assert sys.flags.isolated == 1 and sys.dont_write_bytecode
with sqlite3.connect(':memory:') as db:
    db.execute('create table test(value integer)')
    db.execute('insert into test values(5)')
    assert db.execute('select value from test').fetchone() == (5,)
print(platform.python_version(), sqlite3.sqlite_version)
'''
        subprocess.run([python, "-I", "-B", "-c", smoke, runtime, VERSION], cwd=d, env=env,
                       check=True, timeout=30)


def build(app):
    target = app / PAYLOAD
    require(not os.path.lexists(target), "development or candidate app folder is dirty; use a fresh checkout")
    target.parent.mkdir(exist_ok=True)
    require(not target.parent.is_symlink(), "unexpected Resources link")
    with tempfile.TemporaryDirectory(prefix="lifelog-python-build-", dir=target.parent) as temp:
        stage = Path(temp)
        archive = stage / "python.tar.gz"
        runtime = stage / "Python"
        download(archive)
        extract(archive, runtime)
        metadata = json.loads((LICENSES / "PROVENANCE.json").read_text())
        require(metadata["runtime_sha256"] == DIGEST and metadata["python_version"] == VERSION,
                "license provenance mismatch")
        checksums = metadata["licenses"]
        require(checksums and all("/" not in name and name.startswith("LICENSE.") and
                    hashlib.sha256((LICENSES / name).read_bytes()).hexdigest() == checksum
                    for name, checksum in checksums.items()), "component license validation failed")
        notices = runtime / "Notices"
        notices.mkdir()
        for name in [*checksums, "PROVENANCE.json"]:
            shutil.copyfile(LICENSES / name, notices / name)
        count = sign_runtime(runtime)
        runtime.rename(target)
    p = app / "Contents/Info.plist"
    info = plistlib.loads(p.read_bytes())
    info["LifeLogBundledPython"] = True
    p.write_bytes(plistlib.dumps(info))
    verify_runtime(app)
    print(f"Bundled CPython {VERSION}+{RELEASE}: {count} ad-hoc-signed ARM64 Mach-O files")


if __name__ == "__main__":
    require(sys.platform == "darwin" and len(sys.argv) == 3, "macOS build runner only")
    actions = {"build": build, "verify": verify_runtime}
    actions[sys.argv[1]](Path(sys.argv[2]).resolve(strict=True))
