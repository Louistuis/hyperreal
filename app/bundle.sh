#!/bin/bash
# Build Hyperreal.app and install it. Usage: app/bundle.sh [install-dir, default /Applications]
set -euo pipefail
cd "$(dirname "$0")"
[ -f ../local.env ] && . ../local.env
D="${HYPERREAL_DATA:-$HOME/Hyperreal/data}"
DEST="${1:-/Applications}"
export CARGO_TARGET_DIR="$D/cargo-target"
VERSION=$(grep -m1 '^version' Cargo.toml | cut -d'"' -f2)

cargo build --release

OUT="$CARGO_TARGET_DIR/bundle/Hyperreal.app"
rm -rf "$OUT"
mkdir -p "$OUT/Contents/MacOS" "$OUT/Contents/Resources"
cp "$CARGO_TARGET_DIR/release/Hyperreal" "$OUT/Contents/MacOS/Hyperreal"

# Icon: drawn by icon.py, packed by iconutil.
ICONSET="$CARGO_TARGET_DIR/bundle/Hyperreal.iconset"
rm -rf "$ICONSET" && mkdir -p "$ICONSET"
"$D/env/bin/python" icon.py "$ICONSET/base.png"
for s in 16 32 128 256 512; do
  sips -z $s $s "$ICONSET/base.png" --out "$ICONSET/icon_${s}x${s}.png" >/dev/null
  sips -z $((s*2)) $((s*2)) "$ICONSET/base.png" --out "$ICONSET/icon_${s}x${s}@2x.png" >/dev/null
done
rm "$ICONSET/base.png"
iconutil -c icns "$ICONSET" -o "$OUT/Contents/Resources/Hyperreal.icns"

cat > "$OUT/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Hyperreal</string>
  <key>CFBundleDisplayName</key><string>Hyperreal</string>
  <key>CFBundleIdentifier</key><string>com.lou15.hyperreal</string>
  <key>CFBundleExecutable</key><string>Hyperreal</string>
  <key>CFBundleIconFile</key><string>Hyperreal</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$VERSION</string>
  <key>CFBundleVersion</key><string>$VERSION</string>
  <key>LSMinimumSystemVersion</key><string>13.0</string>
  <key>LSApplicationCategoryType</key><string>public.app-category.photography</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
</dict></plist>
EOF

codesign --force --sign - "$OUT" >/dev/null 2>&1
rm -rf "$DEST/Hyperreal.app"
cp -R "$OUT" "$DEST/Hyperreal.app"
echo "Installed $DEST/Hyperreal.app ($VERSION)"
