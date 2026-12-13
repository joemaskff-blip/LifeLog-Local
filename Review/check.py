#!/usr/bin/env python3
"""Self-contained review CLI. Never uses a production store or external LLM."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shutil
import stat
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
VERSION = 1
MAX_TOTAL = 10 << 20
STEP_BUDGET = 90

def stage(root, dest):
    manifest = root / "SHA256SUMS"
    if manifest.is_symlink() or not manifest.is_file() or manifest.stat().st_size > 64 << 10:
        raise ValueError("invalid manifest")
    content = manifest.read_bytes()
    files = set()
    count = 0
    for line in content.decode("utf-8").splitlines():
        match = re.fullmatch(r"([0-9a-f]{64})  ([.a-zA-Z0-9_/-]+)", line)
        if not match:
            raise ValueError("malformed manifest row")
        expected, name = match.groups()
        rel = PurePosixPath(name)
        if rel.is_absolute() or ".." in rel.parts or name != rel.as_posix() or name in files or name == "SHA256SUMS":
            raise ValueError("invalid or duplicate manifest path")
        source = root / name
        if source.resolve() != source or not source.is_file() or source.is_symlink():
            raise ValueError("not a plain source file: " + name)
        count += source.stat().st_size
        if count > MAX_TOTAL:
            raise ValueError("source bundle too large")
        data = source.read_bytes()
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError("source digest mismatch: " + name)
        target = dest / name
        target.parent.mkdir(exist_ok=True, parents=True)
        target.write_bytes(data)
        target.chmod(0o700 if source.stat().st_mode & stat.S_IXUSR else 0o600)
        files.add(name)
    if not {"Core/lifelog.py","Start.command","Review/check.py","VERSION"} <= files:
        raise ValueError("incomplete manifest")
    (dest / "SHA256SUMS").write_bytes(content)
    return {"files": len(files), "sha256": hashlib.sha256(content).hexdigest()}

def call(step, command, work, env, budget=STEP_BUDGET):
    try:
        done = subprocess.run(command, cwd=work, env=env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, encoding="utf-8", errors="replace", timeout=budget)
    except FileNotFoundError:
        return {"id":step,"status":"blocked","reason":"required executable not available"}
    except subprocess.TimeoutExpired:
        return {"id":step,"status":"fail","reason":"timeout"}
    combined = done.stdout.replace(str(work),"<source>").replace(str(work.parent),"<isolated>")
    result = {"id":step,"status":"pass" if done.returncode == 0 else "fail","exit":done.returncode,
              "log":combined[-6000:]}
    if step == "python":
        count = re.search(r"Ran (\d+) tests?", combined)
        skips = re.search(r"skipped=(\d+)", combined)
        if count:
            result.update(tests=int(count[1]), skipped=int(skips[1]) if skips else 0)
            if not int(count[1]):
                result["status"] = "fail"
    return result

def review(mac_build=False):
    out = {"schema":VERSION,"platform":{"os":platform.system(),"arch":platform.machine(),
            "python":platform.python_version()},"dataset":"synthetic_only","scope":"source_release","steps":[]}
    with tempfile.TemporaryDirectory(prefix="LifeLog-review-") as folder:
        base = Path(folder).resolve()
        work = base / "source"
        work.mkdir()
        home, temp = base / "home", base / "tmp"
        home.mkdir(); temp.mkdir()
        try:
            out["manifest"] = stage(ROOT,work)
            out["version"] = (work / "VERSION").read_text(encoding="ascii").strip()
        except (OSError,ValueError,KeyError) as exc:
            out["steps"].append({"id":"manifest","status":"fail",
                                 "reason":str(exc).replace(str(ROOT),"<source>").replace(str(base),"<isolated>")})
            out["status"] = "fail"
            return out
        env = {"PATH":os.environ.get("PATH",os.defpath),"HOME":str(home),"TMPDIR":str(temp),
               "XDG_CONFIG_HOME":str(home/"config"),"XDG_CACHE_HOME":str(home/"cache"),
               "XDG_DATA_HOME":str(home/"data"),"LANG":"en_US.UTF-8"}
        python = [sys.executable,"-X","utf8","-I","-B"]
        for step, command in [
            ("python",python+["-m","unittest","discover","-s","Tests"]),
            ("replay",python+["Tests/replay.py"]),
            ("mixed_day",python+["Tests/mixed_day.py"]),
            ("preview",["node","Tests/test_preview.js"]),
            ("zsh_syntax",["zsh","-n","Start.command"]),
        ]:
            out["steps"].append(call(step,command,work,env))
        if mac_build and sys.platform == "darwin":
            out["steps"].append(call("mac_build_and_smoke",
                ["zsh","Start.command","--build-only"],work,env,budget=360))
        elif mac_build:
            out["steps"].append({"id":"mac_build_and_smoke","status":"blocked","reason":"requires macOS"})
        else:
            out["steps"].append({"id":"mac_build_and_smoke","status":"not_run","reason":"separate opt-in check"})
        out["device_acceptance"] = "not_run"
        statuses = {step["status"] for step in out["steps"]}
        out["status"] = "fail" if "fail" in statuses else "blocked" if "blocked" in statuses else "pass"
    return out

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mac-build",action="store_true",help="also build and smoke-test an isolated app on macOS")
    args = parser.parse_args()
    output = review(args.mac_build)
    print(json.dumps(output,ensure_ascii=False,indent=2))
    return {"pass":0,"fail":1,"blocked":2}[output["status"]]

if __name__ == "__main__":
    sys.exit(main())
