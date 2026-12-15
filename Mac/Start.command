#!/bin/bash
set -euo pipefail
umask 077
cd "$(dirname "$0")"
mode=${1:---build-only}
[[ $# -le 1 && ( $mode == --build-only || $mode == --run-development ) ]] || {
  echo "用法：bash Mac/Start.command [--build-only | --run-development]" >&2
  exit 2
}
[[ $(uname -m) == arm64 && $(sw_vers -productVersion | cut -d. -f1) -ge 26 ]] || { echo "Apple Silicon + macOS 26 required"; exit 1; }
mkdir -p LifeLog.app/Contents/{MacOS,Resources}
cp Info.plist LifeLog.app/Contents/
cp WorkerSource/*.py WorkerSource/*.applescript WorkerSource/timeline.html Assets/* LifeLog.app/Contents/Resources/
cp ../Tools/local_vault_read.py ../Tools/local_typed_views.py LifeLog.app/Contents/Resources/
# The runner binds the signed app to the immutable checkout used to build it.
if [[ "${GITHUB_SHA:-}" =~ ^[0-9a-f]{40}$ ]]; then
  printf '%s\n' "$GITHUB_SHA" > LifeLog.app/Contents/Resources/BuildProvenance.txt
else
  rm -f LifeLog.app/Contents/Resources/BuildProvenance.txt
fi
bash build.sh
if [[ $mode == --build-only ]]; then
  echo "开发构建已完成。用户请从 DMG 安装到 /Applications/LifeLog.app。"
  exit 0
fi
echo "即将启动开发构建；它不用于安装或日常启动。"
if pgrep -x LifeLog >/dev/null; then echo "请先退出并锁定旧版。"; exit 0; fi
open "$PWD/LifeLog.app"
