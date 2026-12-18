#!/usr/bin/env bash
set -euo pipefail

# Gera o executável portátil Linux (AppImage x86_64) em dist/DiscordActivitySimulator-x86_64.AppImage
# Uso:
#   ./buildAppimage.sh          # compila mantendo cache em .build-tools/.build-venv
#   ./buildAppimage.sh --clean  # compila e remove arquivos temporários ao final

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

CLEAN_AFTER=false
if [[ "${1:-}" == "--clean" ]]; then
    CLEAN_AFTER=true
fi

BUILD_TOOLS="$ROOT_DIR/.build-tools"
VENV_DIR="$ROOT_DIR/.build-venv"
APPDIR="$BUILD_TOOLS/AppDir"
DIST_DIR="$ROOT_DIR/dist"
OUTPUT_APPIMAGE="$DIST_DIR/DiscordActivitySimulator-x86_64.AppImage"

echo "==> Verificando pré-requisitos..."
command -v python3 >/dev/null 2>&1 || { echo "Erro: python3 não encontrado."; exit 1; }
command -v curl >/dev/null 2>&1 || { echo "Erro: curl não encontrado."; exit 1; }

CC_BIN="$(command -v gcc || command -v cc || true)"
if [[ -z "$CC_BIN" ]]; then
    echo "Erro: compilador C (gcc ou cc) não encontrado. Instale gcc para compilar o stub_bin."
    exit 1
fi

if ! python3 -c "import tkinter" >/dev/null 2>&1; then
    echo "Erro: tkinter não está disponível no python3."
    echo "Instale o pacote Tk da sua distribuição:"
    echo "  Arch / Manjaro / CachyOS: sudo pacman -S tk"
    echo "  Ubuntu / Debian:          sudo apt install python3-tk"
    echo "  Fedora:                   sudo dnf install python3-tkinter"
    exit 1
fi

mkdir -p "$BUILD_TOOLS" "$DIST_DIR"

echo "==> Compilando stub_bin nativo Linux (0% CPU)..."
python3 - <<'PYEOF'
import os, shutil, subprocess
from pathlib import Path
from simulator import _STUB_C_SOURCE

build_tools = Path(".build-tools")
src = build_tools / "stub.c"
out = build_tools / "stub_bin"
src.write_text(_STUB_C_SOURCE, encoding="utf-8")
compiler = shutil.which("gcc") or shutil.which("cc")
subprocess.run([compiler, "-O2", "-s", str(src), "-o", str(out)], check=True)
out.chmod(0o755)
src.unlink(missing_ok=True)
PYEOF

echo "==> Preparando ambiente virtual e PyInstaller..."
if [[ ! -d "$VENV_DIR" ]]; then
    python3 -m venv "$VENV_DIR"
fi
"$VENV_DIR/bin/pip" install --upgrade pip >/dev/null
"$VENV_DIR/bin/pip" install pyinstaller >/dev/null

echo "==> Empacotando aplicação com PyInstaller..."
"$VENV_DIR/bin/pyinstaller" \
    --noconfirm \
    --clean \
    --onedir \
    --windowed \
    --name DiscordActivitySimulator \
    --add-binary "$BUILD_TOOLS/stub_bin:." \
    --distpath "$BUILD_TOOLS/linux-dist" \
    --workpath "$BUILD_TOOLS/linux-work" \
    --specpath "$BUILD_TOOLS" \
    "$ROOT_DIR/app.py"

echo "==> Montando estrutura AppDir..."
rm -rf "$APPDIR"
mkdir -p \
    "$APPDIR/usr/bin" \
    "$APPDIR/usr/share/icons/hicolor/scalable/apps" \
    "$APPDIR/usr/share/icons/hicolor/256x256/apps"

cp -a "$BUILD_TOOLS/linux-dist/DiscordActivitySimulator/." "$APPDIR/usr/bin/"
cp "$ROOT_DIR/icon.svg" "$APPDIR/discord-activity-simulator.svg"
cp "$ROOT_DIR/icon.svg" "$APPDIR/usr/share/icons/hicolor/scalable/apps/discord-activity-simulator.svg"

python3 - <<'PYEOF'
import struct, zlib
from pathlib import Path

W = H = 256
rows = []
for y in range(H):
    row = bytearray([0])
    for x in range(W):
        dx = max(0.0, abs(x - 127.5) - 71.5)
        dy = max(0.0, abs(y - 127.5) - 71.5)
        if dx * dx + dy * dy > 56 * 56:
            row.extend((0, 0, 0, 0))
            continue
        r, g, b, a = 0x58, 0x65, 0xF2, 0xFF
        px = max(0.0, abs(x - 128.0) - 40.0)
        py = max(0.0, abs(y - 136.0) - 4.0)
        if px * px + py * py <= 44 * 44:
            r, g, b = 0xFF, 0xFF, 0xFF
            if (abs(x - 96) <= 5 and abs(y - 136) <= 18) or (abs(x - 96) <= 18 and abs(y - 136) <= 5):
                r, g, b = 0x58, 0x65, 0xF2
            elif (x - 152) ** 2 + (y - 126) ** 2 <= 100:
                r, g, b = 0x23, 0xA5, 0x59
            elif (x - 174) ** 2 + (y - 144) ** 2 <= 100:
                r, g, b = 0x58, 0x65, 0xF2
        d2 = (x - 196) ** 2 + (y - 64) ** 2
        if d2 <= 400:
            r, g, b = 0x23, 0xA5, 0x59
        elif d2 <= 729:
            r, g, b = 0x1E, 0x1F, 0x22
        row.extend((r, g, b, a))
    rows.append(bytes(row))

def chunk(tag, data):
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

png = b"\x89PNG\r\n\x1a\n"
png += chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 6, 0, 0, 0))
png += chunk(b"IDAT", zlib.compress(b"".join(rows), 9))
png += chunk(b"IEND", b"")

appdir = Path(".build-tools/AppDir")
(appdir / "discord-activity-simulator.png").write_bytes(png)
(appdir / "usr/share/icons/hicolor/256x256/apps/discord-activity-simulator.png").write_bytes(png)
PYEOF

cat > "$APPDIR/discord-activity-simulator.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Discord Activity Simulator
Comment=Simule jogos e aplicativos para detecção no Discord
Exec=DiscordActivitySimulator
Icon=discord-activity-simulator
Categories=Utility;
Terminal=false
EOF

cat > "$APPDIR/AppRun" <<'EOF'
#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
exec "$HERE/usr/bin/DiscordActivitySimulator" "$@"
EOF
chmod +x "$APPDIR/AppRun"

APPIMAGETOOL="$BUILD_TOOLS/appimagetool-x86_64.AppImage"
RUNTIME_FILE="$BUILD_TOOLS/runtime-x86_64"

if [[ ! -f "$APPIMAGETOOL" ]]; then
    echo "==> Baixando appimagetool-x86_64.AppImage..."
    curl -fsSL -o "$APPIMAGETOOL" \
        "https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage"
    chmod +x "$APPIMAGETOOL"
fi

if [[ ! -f "$RUNTIME_FILE" ]]; then
    echo "==> Baixando runtime AppImage x86_64..."
    curl -fsSL -o "$RUNTIME_FILE" \
        "https://github.com/AppImage/type2-runtime/releases/download/continuous/runtime-x86_64"
fi

echo "==> Gerando AppImage..."
ARCH=x86_64 "$APPIMAGETOOL" \
    --appimage-extract-and-run \
    --no-appstream \
    --runtime-file "$RUNTIME_FILE" \
    "$APPDIR" \
    "$OUTPUT_APPIMAGE"

chmod +x "$OUTPUT_APPIMAGE"

if [[ "$CLEAN_AFTER" == true ]]; then
    echo "==> Limpando arquivos temporários de build..."
    rm -rf "$BUILD_TOOLS" "$VENV_DIR"
fi

echo ""
echo "Build concluído com sucesso:"
ls -lh "$OUTPUT_APPIMAGE"
