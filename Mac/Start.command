#!/bin/bash
set -euo pipefail
umask 077
cd "$(dirname "$0")"
[[ $(uname -m) == arm64 && $(sw_vers -productVersion | cut -d. -f1) -ge 26 ]] || { echo "Apple Silicon + macOS 26 required"; exit 1; }
mkdir -p LifeLog.app/Contents/{MacOS,Resources}
cp Info.plist LifeLog.app/Contents/
cp WorkerSource/*.py WorkerSource/*.applescript WorkerSource/timeline.html Assets/* LifeLog.app/Contents/Resources/
cp ../Tools/local_vault_read.py ../Tools/local_typed_views.py LifeLog.app/Contents/Resources/
bash build.sh
if [[ ${1:-} == --build-only ]]; then exit 0; fi
if pgrep -x LifeLog >/dev/null; then echo "请先退出并锁定旧版。"; exit 0; fi
open "$PWD/LifeLog.app"
