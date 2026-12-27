#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
[[ "$#" == 1 && "$1" == "--build" ]] || { echo "Usage: ./build.zsh --build"; exit 2; }
out="$PWD/.local"
[[ ! -e "$out" && ! -L "$out" ]] || { echo "Refusing to overwrite existing output"; exit 1; }
mkdir -p "$out"
temp="$(mktemp -d)"
trap 'rm -rf "$temp"' EXIT
name="ZCZ CRM 同步版.app"
image="$temp/distribution"
app="$image/$name"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources" "$temp/AppIcon.iconset"
for arch in arm64 x86_64; do
  xcrun swiftc -swift-version 5 -warnings-as-errors -target "$arch-apple-macos13.0" -sdk "$(xcrun --sdk macosx --show-sdk-path)" -O main.swift -o "$temp/$arch" -framework AppKit -framework WebKit
done
xcrun lipo -create "$temp/arm64" "$temp/x86_64" -output "$app/Contents/MacOS/ZCZTeam"
xcrun lipo -archs "$app/Contents/MacOS/ZCZTeam"
/usr/bin/swift "$PWD/../Mac/Icon.swift" "$temp/AppIcon.iconset"
/usr/bin/iconutil -c icns "$temp/AppIcon.iconset" -o "$app/Contents/Resources/AppIcon.icns"
/usr/bin/python3 -B - "$app/Contents/Info.plist" <<'PY'
from pathlib import Path
import sys,plistlib
Path(sys.argv[1]).write_bytes(plistlib.dumps(dict(CFBundleDisplayName='ZCZ CRM 同步版',CFBundleName='ZCZ CRM 同步版',CFBundleIdentifier='invalid.example.crm.teamdesk',CFBundleExecutable='ZCZTeam',CFBundlePackageType='APPL',CFBundleVersion='1',CFBundleShortVersionString='1.0',CFBundleIconFile='AppIcon',LSMinimumSystemVersion='13.0',NSHighResolutionCapable=True,NSPrincipalClass='NSApplication',CFBundleDevelopmentRegion='zh_CN',NSHumanReadableCopyright='ZCZ Motors')))
PY
mv "$app" "$out/"
echo "$out/$name"
