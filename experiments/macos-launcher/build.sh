#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Run from the repository root on Apple Silicon. Build into a fresh output directory.
set -euo pipefail
test "$(uname -s)-$(uname -m)" = Darwin-arm64
out=${1:?Usage: bash experiments/macos-launcher/build.sh NEW_OUTPUT_DIRECTORY}
mkdir "$out"
out=$(cd "$out" && pwd)
app="$out/SaveHeavenhold Preview.app"
res="$app/Contents/Resources"
mkdir -p "$res/tools" "$app/Contents/MacOS"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export UV_PYTHON_INSTALL_DIR="$tmp/python"
uv python install 3.11
source_python=$(uv python find --managed-python 3.11)
runtime=$("$source_python" -c 'import sys; print(sys.base_prefix)')
ditto "$runtime" "$res/runtime"
python="$res/runtime/bin/python3.11"
uv pip install --break-system-packages --python "$python" '.[panel-art,static-data,lobby-notice,hero-trials]' packaging certifi
ditto experiments/macos-launcher/preview.py "$res/preview.py"
ditto experiments/macos-launcher/session.py "$res/session.py"
cp LICENSE NOTICE "$res/"
cp experiments/macos-launcher/Info.plist "$app/Contents/"
openssl=$(brew --prefix openssl@3)
for name in openssl libssl.3.dylib libcrypto.3.dylib; do
    case "$name" in openssl) src="$openssl/bin/$name";; *) src="$openssl/lib/$name";; esac
    cp -L "$src" "$res/tools/$name"
    chmod u+w "$res/tools/$name"
    while read -r dependency; do
        install_name_tool -change "$dependency" "@loader_path/${dependency##*/}" "$res/tools/$name"
    done < <(otool -L "$src" | awk 'NR > 1 && $1 ~ /^\/.*\/lib(crypto|ssl)\.3\.dylib$/ {print $1}')
    codesign --force --sign - "$res/tools/$name"
done
cp "$openssl/LICENSE.txt" "$res/tools/LICENSE-OpenSSL.txt"
clang -arch arm64 -mmacosx-version-min=13.0 -O2 experiments/macos-launcher/main.c -o "$app/Contents/MacOS/SaveHeavenhold"
codesign --force --sign - "$app"
codesign --verify "$app"
ditto -c -k --sequesterRsrc --keepParent "$app" "$out/SaveHeavenhold-macOS-arm64-preview.zip"
