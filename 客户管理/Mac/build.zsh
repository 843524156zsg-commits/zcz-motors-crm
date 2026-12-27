#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
[[ "$#" == 1 && "$1" == "--build" ]] || { echo "Usage: ./build.zsh --build"; exit 2; }
target="$PWD/.local/ZCZ CRM.app"
[[ ! -e "$target" && ! -L "$target" ]] || { echo "Refusing to overwrite existing output"; exit 1; }
mkdir -p "$PWD/.local"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
app="$work/ZCZ CRM.app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources" "$work/AppIcon.iconset"
/usr/bin/swiftc -swift-version 5 -target "$(uname -m)-apple-macosx13.0" -O main.swift -o "$app/Contents/MacOS/ZCZDesk" -framework AppKit -framework WebKit -framework AVFoundation -framework Speech -framework ImageIO
/usr/bin/swift Icon.swift "$work/AppIcon.iconset"
/usr/bin/iconutil -c icns "$work/AppIcon.iconset" -o "$app/Contents/Resources/AppIcon.icns"
/usr/bin/python3 -B - "$app/Contents/Info.plist" <<'PY'
from pathlib import Path
import sys,plistlib
Path(sys.argv[1]).write_bytes(plistlib.dumps(dict(CFBundleDisplayName='ZCZ CRM',CFBundleName='ZCZ CRM',CFBundleIdentifier='invalid.example.crm.desktop',CFBundleExecutable='ZCZDesk',CFBundlePackageType='APPL',CFBundleVersion='6',CFBundleShortVersionString='1.5',CFBundleIconFile='AppIcon',LSMinimumSystemVersion='13.0',NSHighResolutionCapable=True,NSPrincipalClass='NSApplication',NSAppTransportSecurity={'NSAllowsLocalNetworking':True},EnableLocalCRM=False,NSMicrophoneUsageDescription='点「说中文」时用麦克风在本机听写。结束并提交后只发送译文和已选附件，不发送录音。',NSSpeechRecognitionUsageDescription='通过本机普通话听写把语音转成回复文字。',NSDocumentsFolderUsageDescription='打开本机出口客户档案和已翻译的询盘，供您在工作台查阅。')))
PY
mv "$app" "$target"
echo "$target"
