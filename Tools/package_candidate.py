"""macOS CI: construct and reopen a DMG from the already tested and zipped app."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import stat
import subprocess
import sys
import time

ZIP = "LifeLog-macOS-arm64-candidate.zip"
DMG = "LifeLog-macOS-arm64-candidate.dmg"
RUNTIME_VERIFIER = Path(__file__).resolve().with_name("bundle_python.py")
REPORT = "INSTALLATION-VERIFICATION.json"
REPLACEMENT = "REPLACEMENT-VERIFICATION.json"
GUIDE = "Install-Guide.png"
WINDOW = "Install-Finder.png"
POINTS = {"LifeLog.app": (155, 192), "Applications": (525, 192), "安装说明.rtf": (340, 327)}


def require(condition, error):
    if not condition:
        raise ValueError(error)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(*args, timeout=90):
    return subprocess.run(args, check=True, stdout=subprocess.PIPE, timeout=timeout).stdout


def manifest(root, metadata):
    """Reject links and unusual files before reading; exclude filesystem timestamps only."""
    require(root.is_dir() and not root.is_symlink(), "bad app root")
    result = {}
    for path in root.rglob("*"):
        mode = path.lstat().st_mode
        require(stat.S_ISREG(mode) or stat.S_ISDIR(mode), "unexpected app entry")
        if stat.S_ISREG(mode):
            result[path.relative_to(root).as_posix()] = sha(path)
    contents = root / "Contents"
    info = plistlib.loads((contents / "Info.plist").read_bytes())
    require(info["CFBundleIdentifier"] == "local.personal.LifeLog" and
            info["CFBundlePackageType"] == "APPL" and info["CFBundleExecutable"] == "LifeLog"
            and os.access(contents / "MacOS/LifeLog", os.X_OK), "unexpected application")
    require(info["CFBundleShortVersionString"] == metadata["version"] and
            info["CFBundleVersion"] == metadata["build"], "unexpected version")
    require((contents / "Resources/BuildProvenance.txt").read_text().strip() == metadata["commit"],
            "wrong checkout")
    return result


def signed_app(app, meta):
    result = manifest(app, meta)
    run("/usr/bin/codesign", "--verify", "--deep", "--strict", app)
    detail = subprocess.run(["/usr/bin/codesign", "-dv", "--verbose=4", app], check=True,
                            capture_output=True, timeout=30).stderr.splitlines()
    require(b"Signature=adhoc" in detail, "expected an ad-hoc candidate, not a signed release")
    # Repeat self-check from the original, ZIP and final mounted DMG. Candidate
    # packaging must never silently accept an app that uses /usr/bin/python3.
    run(sys.executable, "-IB", RUNTIME_VERIFIER, "verify", app, timeout=45)
    return result


def mount_entry(body):
    entries = [item for item in plistlib.loads(body)["system-entities"] if "mount-point" in item]
    require(len(entries) == 1, "expected one filesystem")
    d = entries[0]
    require(re.fullmatch(r"/dev/disk[0-9]+(?:s[0-9]+)*", d["dev-entry"]), "unexpected disk")
    return d["dev-entry"], Path(d["mount-point"])


@contextmanager
def mounted(image, name, work, readonly):
    dev, volume = mount_entry(run("/usr/bin/hdiutil", "attach", "-plist", "-nobrowse",
                                  "-noautoopen", "-mountroot", work,
                                  "-readonly" if readonly else "-readwrite", image))
    try:
        require(volume.resolve() == work.resolve() / name, "unexpected mount")
        require(bool(os.statvfs(volume).f_flag & os.ST_RDONLY) == readonly, "wrong mount mode")
        yield volume
    finally:
        for i in range(5):
            try:
                run("/usr/bin/hdiutil", "detach", dev)
                break
            except subprocess.CalledProcessError:
                if i == 4:
                    raise
                time.sleep(2)


def layout(volume, background_alias):
    from ds_store import DSStore
    with DSStore.open(str(volume / ".DS_Store"), "w+") as ds:
        ds["."]["vSrn"] = ("long", 1)
        ds["."]["icvl"] = ("type", b"icnv")
        ds["."]["bwsp"] = dict(ShowTabView=False, ShowStatusBar=False, ShowPathbar=False,
                                ShowToolbar=False, ShowSidebar=False, ContainerShowSidebar=False,
                                WindowBounds="{{155, 130}, {680, 420}}")
        ds["."]["icvp"] = dict(viewOptionsVersion=1, arrangeBy="none", backgroundType=2,
                                backgroundImageAlias=background_alias, iconSize=84.0,
                                textSize=13.0, gridSpacing=100.0, gridOffsetX=0.0, gridOffsetY=0.0,
                                labelOnBottom=True, showIconPreview=False, showItemInfo=False,
                                scrollPositionX=0.0, scrollPositionY=0.0)
        for item, point in POINTS.items():
            ds[item]["Iloc"] = point


def verify_layout(volume, background_alias):
    from ds_store import DSStore
    link = volume / "Applications"
    require(link.is_symlink() and os.readlink(link) == "/Applications", "bad Applications alias")
    with DSStore.open(str(volume / ".DS_Store"), "r") as ds:
        require(ds["."]["icvp"]["backgroundImageAlias"] == background_alias, "bad background")
        for item, point in POINTS.items():
            require(ds[item]["Iloc"] == point, "bad icon position")


def capture_finder(helper, volume, work, output):
    # GitHub-hosted ephemeral runner only. Never fall back to a desktop screenshot.
    if os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted":
        return "not attempted outside a GitHub-hosted runner"
    try:
        run("/usr/bin/open", volume, timeout=8)
        time.sleep(3)
        wid = run(helper, "window", volume, work, timeout=8).strip().decode()
        require(wid.isdecimal() and int(wid) > 0, "bad window ID")
        frame = work / WINDOW
        run("/usr/sbin/screencapture", "-x", "-o", "-l" + wid, frame, timeout=10)
        require(frame.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"), "no PNG")
        frame.rename(output / WINDOW)
        return "captured only the Finder window for this volume; visual review required"
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f"::warning::Finder capture unavailable ({type(exc).__name__}); guide is not Finder")
        return "unavailable: no confirmed Finder window / capture permission"


def build(app, out, work):
    from mac_alias import Alias
    metadata = dict(line.split("=", 1) for line in (out / "BUILD-INFO.txt").read_text().splitlines())
    require(metadata["commit"] == os.environ["GITHUB_SHA"] and
            re.fullmatch("[a-f0-9]{40}", metadata["commit"]) and
            re.fullmatch("[0-9]+", metadata["build"]), "invalid build identity")
    for name in [DMG, REPORT, GUIDE, WINDOW, REPLACEMENT]:
        require(not os.path.lexists(out / name), "fresh output required")
    original = signed_app(app, metadata)
    unpack = work / "zip-check"
    run("/usr/bin/ditto", "-x", "-k", out / ZIP, unpack)
    require(signed_app(unpack / "LifeLog.app", metadata) == original, "ZIP differs")
    staging = work / "root"
    staging.mkdir()
    run("/usr/bin/ditto", app, staging / "LifeLog.app")
    (staging / "Applications").symlink_to("/Applications")
    (staging / ".background").mkdir()
    helper = work / "artwork"
    bg = Path(".background/Install.png")
    run(helper, "prepare", staging, staging / bg)
    name = "LifeLog " + metadata["build"]
    writable = work / "writable.dmg"
    run("/usr/bin/hdiutil", "create", "-fs", "HFS+", "-format", "UDRW", "-volname", name,
        "-srcfolder", staging, writable)
    with mounted(writable, name, work, False) as vol:
        alias = Alias.for_file(str(vol / bg))
        # Do not embed runner paths. The HFS+ volume name, dates and catalog IDs are preserved.
        alias.volume.posix_path = ("/Volumes/" + name).encode()
        encoded = alias.to_bytes()
        layout(vol, encoded)
        verify_layout(vol, encoded)
    run("/usr/bin/hdiutil", "convert", writable, "-format", "UDZO", "-o", out / DMG)
    run("/usr/bin/hdiutil", "verify", out / DMG)
    # Corrupt a disposable copy only; neither install nor mount an invalid input.
    damaged = work / "truncated.dmg"
    damaged.write_bytes((out / DMG).read_bytes()[:4096])
    rejected = subprocess.run(["/usr/bin/hdiutil", "verify", damaged], capture_output=True, timeout=30)
    require(rejected.returncode != 0, "truncated DMG accepted")
    with mounted(out / DMG, name, work, True) as vol:
        require(signed_app(vol / "LifeLog.app", metadata) == original, "DMG differs")
        verify_layout(vol, encoded)
        for item in (bg, "安装说明.rtf"):
            require(sha(vol / item) == sha(staging / item), "artwork differs")
        run(sys.executable, "-IB", Path(__file__).resolve().with_name("verify_candidate_replacement.py"),
            vol / "LifeLog.app", out / REPLACEMENT, timeout=180)
        run(helper, "guide", vol, out / GUIDE)
        screenshot = capture_finder(helper, vol, work, out)
    files = [DMG, ZIP, GUIDE, REPLACEMENT] + ([WINDOW] if (out / WINDOW).is_file() else [])
    receipt = dict(**metadata, bundle="local.personal.LifeLog", signature="ad-hoc",
                   developer_id=False, notarized=False, channel="candidate", format="UDZO",
                   read_only_mount=True, truncated_image_rejected=True, codesign_strict=True, application_files=len(original),
                   app_identical_in_archive_and_image=True, applications_link="/Applications",
                   bundled_python="3.11.18+20261211", offline_worker_runtime_verified=True,
                   app_manifest_sha256=hashlib.sha256(json.dumps(original, sort_keys=True).encode()).hexdigest(),
                   finder_window=screenshot, guide="AppKit render of mounted 安装说明.rtf; not Finder",
                   sha256={f: sha(out / f) for f in files})
    (out / REPORT).write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    with (out / "SHA256SUMS").open("a") as sums:
        for f in [*files, REPORT]:
            if f != ZIP:
                sums.write(f"{sha(out / f)}  {f}\n")
    print(receipt)


if __name__ == "__main__":
    require(sys.platform == "darwin" and len(sys.argv) == 4, "macOS build runner only")
    build(*(Path(p) for p in sys.argv[1:]))
