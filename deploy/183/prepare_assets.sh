#!/usr/bin/env bash
# Run on a machine with access to GitHub/jsdelivr/npmmirror (e.g. local Windows Git Bash).
# Produces the assets that cannot be reliably downloaded on 183:
#   - static/vendor/                 (via upstream scripts/download_offline_deps.py, SHA256-checked)
#   - static/css/tailwind.css        (via official Tailwind CLI v3.4.19)
#   - .183-build/esbuild-linux-x64   (official @esbuild/linux-x64 0.28.2, tgz SHA256 checked)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"

mkdir -p .183-build .build-tools

# 1. Vendor JS/CSS/fonts
python scripts/download_offline_deps.py

# 2. Tailwind CSS v3.4.19
TW_VER="v3.4.19"
TW_BIN=".build-tools/tailwindcss"
if [ ! -f "$TW_BIN" ]; then
  if [ "$(uname -s)" = "Linux" ]; then
    curl -fL --retry 2 "https://github.com/tailwindlabs/tailwindcss/releases/download/${TW_VER}/tailwindcss-linux-x64" -o "$TW_BIN"
  else
    curl -fL --retry 2 "https://github.com/tailwindlabs/tailwindcss/releases/download/${TW_VER}/tailwindcss-windows-x64.exe" -o "$TW_BIN.exe"
    TW_BIN="$TW_BIN.exe"
  fi
  chmod +x "$TW_BIN"
fi
if [ ! -x "$TW_BIN" ] && [ -f "$TW_BIN.exe" ]; then TW_BIN="$TW_BIN.exe"; fi
"$TW_BIN" -c tailwind.config.js -i static/css/tailwind.input.css -o static/css/tailwind.css --minify

# 3. Official esbuild Linux x64 0.28.2 binary (SHA-256 of tgz matches upstream build_js.sh pin)
ESBUILD_SHA256=9573bb2233aab0f9ea7647d5cca9726113cc1768de61d66b17267f4db84488f6
TGZ=".183-build/linux-x64-0.28.2.tgz"
curl -fL --retry 2 "https://registry.npmmirror.com/@esbuild/linux-x64/-/linux-x64-0.28.2.tgz" -o "$TGZ"
echo "${ESBUILD_SHA256}  ${TGZ}" | sha256sum -c -
tar -xzf "$TGZ" -C .183-build package/bin/esbuild
cp .183-build/package/bin/esbuild .183-build/esbuild-linux-x64
chmod +x .183-build/esbuild-linux-x64
rm -rf .183-build/package "$TGZ"
echo "Assets ready: static/vendor, static/css/tailwind.css, .183-build/esbuild-linux-x64"
