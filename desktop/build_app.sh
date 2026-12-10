#!/bin/bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
APP_NAME="F#CK ALL"
BUNDLE_ID="local.super-disciplina.desktop"
EXECUTABLE_NAME="SuperDisciplina"
ICON_SOURCE="$PROJECT_DIR/assets/icons/12345.jpeg"
BUILD_DIR="$SCRIPT_DIR/build"
APP_BUNDLE="$BUILD_DIR/${APP_NAME}.app"
INSTALL_TO_APPLICATIONS=false

for arg in "$@"; do
    case "$arg" in
        --install)
            INSTALL_TO_APPLICATIONS=true
            ;;
        --icon=*)
            ICON_SOURCE="${arg#--icon=}"
            ;;
        -h|--help)
            echo "Использование: $0 [--install] [--icon=/path/to/icon.png]"
            echo "  --install        скопировать собранный ${APP_NAME}.app в /Applications"
            echo "  --icon=PATH      использовать указанный PNG как иконку приложения (по умолчанию 04_minimalist_middle_finger.png)"
            exit 0
            ;;
        *)
            echo "Неизвестный аргумент: $arg" >&2
            exit 1
            ;;
    esac
done

mkdir -p "$BUILD_DIR"
rm -rf "$APP_BUNDLE"
mkdir -p "$APP_BUNDLE/Contents/MacOS" "$APP_BUNDLE/Contents/Resources"

# 1. Сборка нативного бинарника (Cocoa + WebKit) под текущую архитектуру и macOS 12+
ARCH="$(uname -m)"
echo "Компилирую ${EXECUTABLE_NAME} (${ARCH}, macOS 12.0+)…"
swiftc -O \
    -target "${ARCH}-apple-macos12.0" \
    -framework Cocoa \
    -framework WebKit \
    "$SCRIPT_DIR/SuperDisciplinaApp.swift" \
    -o "$APP_BUNDLE/Contents/MacOS/$EXECUTABLE_NAME"

# 2. Сборка иконки приложения (.icns) из указанного изображения (по умолчанию image.png)
ICON_TMP="$(mktemp -d)"
trap 'rm -rf "$ICON_TMP"' EXIT

if [ -f "$ICON_SOURCE" ]; then
    echo "Готовлю иконку AppIcon.icns из ${ICON_SOURCE}…"
    if [[ "$(basename "$ICON_SOURCE")" == 0* ]]; then
        cp "$ICON_SOURCE" "$ICON_TMP/icon_1024.png"
    else
        swift "$SCRIPT_DIR/icons/make_macos_icon.swift" "$ICON_SOURCE" "$ICON_TMP/icon_1024.png"
    fi
else
    echo "Генерирую минималистичную иконку…"
    swift "$SCRIPT_DIR/icons/generate_middle_finger_icon.swift" "$ICON_TMP/icon_1024.png"
fi

ICONSET="$ICON_TMP/AppIcon.iconset"
mkdir -p "$ICONSET"
sips -z 16 16     "$ICON_TMP/icon_1024.png" --out "$ICONSET/icon_16x16.png" >/dev/null
sips -z 32 32     "$ICON_TMP/icon_1024.png" --out "$ICONSET/icon_16x16@2x.png" >/dev/null
sips -z 32 32     "$ICON_TMP/icon_1024.png" --out "$ICONSET/icon_32x32.png" >/dev/null
sips -z 64 64     "$ICON_TMP/icon_1024.png" --out "$ICONSET/icon_32x32@2x.png" >/dev/null
sips -z 128 128   "$ICON_TMP/icon_1024.png" --out "$ICONSET/icon_128x128.png" >/dev/null
sips -z 256 256   "$ICON_TMP/icon_1024.png" --out "$ICONSET/icon_128x128@2x.png" >/dev/null
sips -z 256 256   "$ICON_TMP/icon_1024.png" --out "$ICONSET/icon_256x256.png" >/dev/null
sips -z 512 512   "$ICON_TMP/icon_1024.png" --out "$ICONSET/icon_256x256@2x.png" >/dev/null
sips -z 512 512   "$ICON_TMP/icon_1024.png" --out "$ICONSET/icon_512x512.png" >/dev/null
cp "$ICON_TMP/icon_1024.png" "$ICONSET/icon_512x512@2x.png"

iconutil -c icns "$ICONSET" -o "$APP_BUNDLE/Contents/Resources/AppIcon.icns"

# 3. Запись Info.plist с путём к проекту (SDProjectPath)
cat > "$APP_BUNDLE/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleDevelopmentRegion</key>
    <string>ru</string>
    <key>CFBundleDisplayName</key>
    <string>${APP_NAME}</string>
    <key>CFBundleExecutable</key>
    <string>${EXECUTABLE_NAME}</string>
    <key>CFBundleIconFile</key>
    <string>AppIcon</string>
    <key>CFBundleIdentifier</key>
    <string>${BUNDLE_ID}</string>
    <key>CFBundleInfoDictionaryVersion</key>
    <string>6.0</string>
    <key>CFBundleName</key>
    <string>${APP_NAME}</string>
    <key>CFBundlePackageType</key>
    <string>APPL</string>
    <key>CFBundleShortVersionString</key>
    <string>1.0.0</string>
    <key>CFBundleVersion</key>
    <string>1</string>
    <key>LSMinimumSystemVersion</key>
    <string>12.0</string>
    <key>NSHighResolutionCapable</key>
    <true/>
    <key>NSAppTransportSecurity</key>
    <dict>
        <key>NSAllowsLocalNetworking</key>
        <true/>
    </dict>
    <key>SDProjectPath</key>
    <string>${PROJECT_DIR}</string>
</dict>
</plist>
EOF

# 4. Локальная ad-hoc подпись, чтобы macOS не ругалась на целостность бандла
codesign --force --deep --sign - "$APP_BUNDLE" >/dev/null 2>&1 || true

echo "Готово: $APP_BUNDLE"

if [ "$INSTALL_TO_APPLICATIONS" = true ]; then
    OLD_TARGET="/Applications/Супер-дисциплина.app"
    if [ -d "$OLD_TARGET" ]; then
        echo "Удаляю старое приложение ${OLD_TARGET}…"
        rm -rf "$OLD_TARGET"
    fi
    TARGET="/Applications/${APP_NAME}.app"
    echo "Устанавливаю в ${TARGET}…"
    rm -rf "$TARGET"
    ditto "$APP_BUNDLE" "$TARGET"
    touch "$TARGET"
    echo "Установлено: $TARGET"
fi
