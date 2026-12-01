#!/usr/bin/env bash
# Build build/function.zip for Lambda python3.13 / arm64: runtime deps + src/nine_lives + data/.
source "$(dirname "$0")/lib.sh"

PY="${PYTHON:-python3}"
PKG="$BUILD_DIR/pkg"
log "Packaging Lambda bundle"
rm -rf "$PKG" "$BUILD_DIR/function.zip"
mkdir -p "$PKG"

"$PY" -m pip install --quiet --disable-pip-version-check \
  --platform manylinux2014_aarch64 --implementation cp --python-version 3.13 --only-binary=:all: \
  --target "$PKG" -r "$ROOT_DIR/requirements.txt"

cp -R "$ROOT_DIR/src/nine_lives" "$PKG/nine_lives"
cp -R "$ROOT_DIR/data" "$PKG/data"
find "$PKG" -type d \( -name "__pycache__" -o -name "tests" \) -prune -exec rm -rf {} +
find "$PKG" -name "*.pyc" -delete

(cd "$PKG" && zip -qr9 "$BUILD_DIR/function.zip" .)
# Remove the unpacked third-party sources: only the zip is needed, and leaving vendored code in the
# workspace pollutes static analysis and editors.
rm -rf "$PKG"
ok "build/function.zip $(du -h "$BUILD_DIR/function.zip" | cut -f1)"
