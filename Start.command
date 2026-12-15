#!/bin/zsh
set -eu
umask 077
cd "$(dirname "$0")"
if [[ "$(uname -s)" != Darwin ]]; then
  echo '此入口需要 macOS。其他系统可执行 python3 -B -m unittest discover -s Tests。'
  exit 1
fi
if [[ "$(uname -m)" == arm64 && "$(sw_vers -productVersion | cut -d . -f 1)" -ge 26 && "${1:-}" != --diagnose ]]; then
  exec /bin/bash Mac/Start.command "$@"
fi
if (( $(sw_vers -productVersion | cut -d . -f 1) < 13 )); then
  echo '此版本面向 macOS 13 或更高版本。'
  exit 1
fi
if ! xcode-select -p >/dev/null 2>&1 || ! xcrun --find swiftc >/dev/null 2>&1 || ! /usr/bin/python3 -I -c 'import sys,sqlite3;assert sys.version_info >= (3,9)' ; then
  echo '未检测到 Swift 编译器或 /usr/bin/python3 3.9+。请先安装或更新 Apple 命令行工具，再重新运行。'
  echo '安装命令为 xcode-select --install'
  exit 2
fi
echo "macOS $(sw_vers -productVersion) · $(uname -m) · SDK $(xcrun --sdk macosx --show-sdk-version)"
xcrun --sdk macosx swiftc --version
/usr/bin/python3 -I -B -c 'import sys,sqlite3; print("Python",sys.version.split()[0],"SQLite",sqlite3.sqlite_version); assert sqlite3.sqlite_version_info >= (3,24,0)'
for f in Core/lifelog.py Core/vault.py Core/recognition.py Core/mt5_history.py Sources/VisionOCR.swift Core/timeline.html Sources/Model.swift Sources/LifeLog.swift Sources/Smoke.swift Sources/Outbox.swift Sources/Idle.h Sources/Vault.swift; do
  [[ -r "$f" ]] || { echo "缺少源码 $f，请完整解压工程"; exit 3; }
done
if [[ "$*" == "--diagnose" ]]; then
  echo '已完成环境检查，尚未编译。'
  exit 0
fi
DEST="$PWD/build"
mkdir -p "$DEST"
STAGE="$(mktemp -d "$DEST/.compile.XXXXXX")"
trap 'rm -rf "$STAGE"' EXIT
APP="$STAGE/LifeLog.app"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp Core/lifelog.py Core/vault.py Core/recognition.py Core/mt5_history.py Core/timeline.html "$APP/Contents/Resources/"
cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>org.lifeloglocal.desktop</string>
<key>CFBundleExecutable</key><string>LifeLog</string>
<key>CFBundleName</key><string>LifeLog Local</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>0.5.0</string>
<key>CFBundleVersion</key><string>10</string>
<key>LSMinimumSystemVersion</key><string>13.0</string>
<key>NSHighResolutionCapable</key><true/>
<key>NSPrincipalClass</key><string>NSApplication</string>
<key>LSMultipleInstancesProhibited</key><true/>
</dict></plist>
PLIST
echo '正在运行本机数据测试…'
/usr/bin/python3 -I -B -m unittest discover -s Tests
echo '正在编译 LifeLog…'
export MACOSX_DEPLOYMENT_TARGET=13.0
xcrun --sdk macosx swiftc -swift-version 5 -parse-as-library -import-objc-header Sources/Idle.h -O Sources/*.swift -o "$APP/Contents/MacOS/LifeLog" -framework AppKit -framework SwiftUI -framework Vision -framework ImageIO -framework ServiceManagement -framework CoreGraphics -lsqlite3
/usr/bin/codesign --force --sign - "$APP"
/usr/bin/codesign --verify --strict "$APP"
echo '正在隔离目录运行应用包自检…'
"$APP/Contents/MacOS/LifeLog" --smoke-test
if [[ -e "$DEST/LifeLog.app" ]]; then
  mv "$DEST/LifeLog.app" "$STAGE/previous.app"
fi
if ! mv "$APP" "$DEST/LifeLog.app"; then
  if [[ -e "$STAGE/previous.app" ]]; then mv "$STAGE/previous.app" "$DEST/LifeLog.app"; fi
  exit 1
fi
echo "已生成 $DEST/LifeLog.app"
if [[ "$*" != "--build-only" ]]; then
  /usr/bin/open "$DEST/LifeLog.app"
fi
