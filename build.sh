#!/bin/bash
# Builds dist/Attic.app. Needs only the Xcode command line tools.
set -euo pipefail
cd "$(dirname "$0")"
APP=dist/Attic.app
rm -rf "$APP" && mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources/engine" build
if [ ! -d models/Face.mlmodelc ] || [ ! -d models/NSFW.mlmodelc ]; then
  echo "models/ is missing. See 'Photo models' in README.md. Building without photo recognition."
fi
swiftc -O -target "$(uname -m)-apple-macosx13.0" app/main.swift -o "$APP/Contents/MacOS/Attic" &
[ build/attic-vision -nt app/vision.swift ] || swiftc -O -target "$(uname -m)-apple-macosx13.0" app/vision.swift -o build/attic-vision
if [ ! -f build/icon.icns ]; then
  swiftc app/icon.swift -o build/icon && build/icon build/icon.png
  mkdir -p build/icon.iconset
  for n in 16 32 128 256 512; do
    sips -z $n $n build/icon.png --out build/icon.iconset/icon_${n}x$n.png >/dev/null
    sips -z $((n*2)) $((n*2)) build/icon.png --out build/icon.iconset/icon_${n}x$n@2x.png >/dev/null
  done
  iconutil -c icns build/icon.iconset -o build/icon.icns
fi
wait $!
cp engine/*.py "$APP/Contents/Resources/engine/"
cp build/attic-vision "$APP/Contents/Resources/attic-vision"
mkdir -p models && cp -cR models "$APP/Contents/Resources/models"
cp -R web "$APP/Contents/Resources/web"
cp build/icon.icns "$APP/Contents/Resources/icon.icns"
cat > "$APP/Contents/Info.plist" <<P
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleName</key><string>Attic</string>
<key>CFBundleIdentifier</key><string>local.attic.app</string>
<key>CFBundleExecutable</key><string>Attic</string>
<key>CFBundleIconFile</key><string>icon</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>1.0</string>
<key>LSMinimumSystemVersion</key><string>13.0</string>
<key>NSHighResolutionCapable</key><true/>
<key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
<key>NSAppleEventsUsageDescription</key><string>Attic asks Finder to move apps that need your password to the Trash.</string>
</dict></plist>
P
# A real certificate keeps the app's identity across rebuilds, so macOS remembers its folder permissions.
ID=$(security find-identity -v -p codesigning | awk '/Apple Development|Developer ID Application/{print $2; exit}')
if [ -n "$ID" ] && codesign --force --timestamp=none --sign "$ID" "$APP/Contents/Resources/attic-vision" "$APP" 2>build/sign.log; then
  echo "Signed with your certificate"
else
  codesign --force --sign - "$APP/Contents/Resources/attic-vision" "$APP" 2>/dev/null
  echo "Signed without a certificate: macOS will ask for folder access again after each rebuild"
fi
echo "Built $APP"
