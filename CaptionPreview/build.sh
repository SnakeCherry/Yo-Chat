#!/bin/zsh
set -eu
cd "${0:A:h}"
app="Caption Preview.app/Contents"
mkdir -p "$app/MacOS"
swiftc -module-cache-path "$TMPDIR/CaptionPreviewModules" main.swift -o "$app/MacOS/CaptionPreview"
cat > "$app/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>local.karrison.captionpreview</string>
<key>CFBundleName</key><string>Caption Preview</string>
<key>CFBundleExecutable</key><string>CaptionPreview</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleVersion</key><string>1</string>
<key>LSUIElement</key><true/>
</dict></plist>
PLIST
codesign --force --sign - "Caption Preview.app"
codesign --verify --strict "Caption Preview.app"
"$app/MacOS/CaptionPreview" --render
