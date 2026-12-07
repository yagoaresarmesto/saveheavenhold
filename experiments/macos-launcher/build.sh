#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Run from the repository root on Apple Silicon. Build into a fresh output directory.
set -euo pipefail
test "$(uname -s)-$(uname -m)" = Darwin-arm64
out=${1:?Usage: bash experiments/macos-launcher/build.sh NEW_OUTPUT_DIRECTORY}
mkdir "$out"
out=$(cd "$out" && pwd)
app="$out/Guardian Tales - Local Launcher.app"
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
uv build --wheel --out-dir "$tmp/wheels"
wheels=("$tmp"/wheels/*.whl)
uv pip install --break-system-packages --python "$python" "${wheels[0]}[panel-art,static-data,lobby-notice,hero-trials,dump-import]" packaging certifi
ditto experiments/macos-launcher/preview.py "$res/preview.py"
ditto experiments/macos-launcher/session.py "$res/session.py"
ditto experiments/macos-launcher/mac_updates.py "$res/mac_updates.py"
cp LICENSE NOTICE "$res/"
cp experiments/macos-launcher/Info.plist "$app/Contents/"
/usr/libexec/PlistBuddy -c "Set :GTReleaseBuild ${GITHUB_RUN_NUMBER:-0}" "$app/Contents/Info.plist"
"$python" -c 'from PIL import Image; import sys; Image.open(sys.argv[1]).save(sys.argv[2], "ICNS")' \
    guardian_tales/launcher/launcher.ico "$res/Launcher.icns"
# Homebrew bottles target the build host's macOS. Match the launcher's minimum instead.
min_macos=$(/usr/libexec/PlistBuddy -c 'Print LSMinimumSystemVersion' "$app/Contents/Info.plist")
brew fetch --build-from-source openssl@3
openssl="$tmp/openssl"
mkdir "$openssl"
tar -xf "$(brew --cache --build-from-source openssl@3)" -C "$openssl" --strip-components=1
(
    cd "$openssl"
    ./Configure darwin64-arm64-cc no-shared no-tests --openssldir=/etc/ssl "-mmacosx-version-min=$min_macos"
    make -j"$(sysctl -n hw.ncpu)" build_sw
)
cp "$openssl/apps/openssl" "$res/tools/openssl"
openssl_macos=$(xcrun vtool -arch arm64 -show-build "$res/tools/openssl" | awk '$1 == "minos" {print $2}')
if [[ "$openssl_macos" != "$min_macos" ]]; then
    echo "Expected arm64 OpenSSL for macOS $min_macos, found deployment target '$openssl_macos'." >&2
    exit 1
fi
codesign --force --sign - "$res/tools/openssl"
cp "$openssl/LICENSE.txt" "$res/tools/LICENSE-OpenSSL.txt"
clang -arch arm64 "-mmacosx-version-min=$min_macos" -O2 experiments/macos-launcher/main.c -o "$app/Contents/MacOS/GuardianTalesLauncher"
codesign --force --sign - "$app"
codesign --verify "$app"
version=$(/usr/libexec/PlistBuddy -c 'Print CFBundleShortVersionString' "$app/Contents/Info.plist")
ditto -c -k --sequesterRsrc --keepParent "$app" "$out/Guardian-Tales-Local-Launcher-${version}-macOS-arm64.zip"
