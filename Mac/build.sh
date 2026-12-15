set -e
export MACOSX_DEPLOYMENT_TARGET=26.0
swiftc -module-cache-path "${TMPDIR:-/tmp}/LifeLog070-cache-$UID" -swift-version 5 -parse-as-library -import-objc-header Source/Sources/Idle.h Source/Sources/*.swift -o LifeLog.app/Contents/MacOS/LifeLog -framework AppKit -framework SwiftUI -framework Vision -framework ImageIO -framework ServiceManagement -framework CoreGraphics -lsqlite3
codesign --force --sign - LifeLog.app
codesign --verify --deep --strict LifeLog.app
LifeLog.app/Contents/MacOS/LifeLog --smoke-test
