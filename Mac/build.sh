set -e
export MACOSX_DEPLOYMENT_TARGET=26.0
# CLT 27 can lack SwiftUIMacros. Prefer the target SDK when installed.
if [[ -z "${SDKROOT:-}" ]] && sdk26=$(xcrun --sdk macosx26.5 --show-sdk-path 2>/dev/null); then
  export SDKROOT="$sdk26"
fi
swiftc -module-cache-path "${TMPDIR:-/tmp}/LifeLog070-cache-$UID" -swift-version 5 -parse-as-library -import-objc-header Source/Sources/Idle.h Source/Sources/*.swift -o LifeLog.app/Contents/MacOS/LifeLog -framework AppKit -framework SwiftUI -framework Vision -framework ImageIO -framework ServiceManagement -framework Security -framework CoreGraphics -lsqlite3
# Preserve the build-only developer flow. A clean candidate has an embedded,
# checksum-verified Python and never relies on Apple's developer-tools stub.
case "${LIFELOG_BUNDLE_PYTHON:-0}" in
  1) python3 -IB ../Tools/bundle_python.py build LifeLog.app ;;
  0) if [[ -e LifeLog.app/Contents/Resources/Python || -L LifeLog.app/Contents/Resources/Python ]]; then
       echo "Use a fresh development build directory; a candidate runtime is already present." >&2
       exit 1
     fi ;;
  *) echo "Invalid LIFELOG_BUNDLE_PYTHON build option" >&2; exit 1 ;;
esac
codesign --force --sign - LifeLog.app
codesign --verify --deep --strict LifeLog.app
LifeLog.app/Contents/MacOS/LifeLog --smoke-test
