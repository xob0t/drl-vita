#!/bin/sh
# Reproducibly cross-compile patched PUC Lua 5.1.5 (liblua5.1.a) for PS Vita
# (arm-vita-eabi) inside the fpc-vita Docker image.
#
# Applies vita/lua51-64bit-chunk.patch so 32-bit ARM Lua 5.1 can load the
# 64-bit precompiled Lua 5.1 bytecode chunks shipped in JHC WADs.
#
# Usage (from the repository root):
#   docker run --rm -v "$PWD:/w" -w /w fpc-vita sh /w/vita/build-lua51.sh
#
# Output:
#   /w/lua-vita/liblua5.1.a
#   /w/lua-vita/include/{lua.h,luaconf.h,lualib.h,lauxlib.h}
set -e

LUA_VERSION="5.1.5"
LUA_TARBALL="lua-${LUA_VERSION}.tar.gz"
LUA_URL="${LUA_URL:-https://www.lua.org/ftp/${LUA_TARBALL}}"
LUA_SHA256="2640fc56a795f29d28ef15e13c34a47e223960b0240e8cb0a82d9b0738695333"
PATCH_FILE="${PATCH_FILE:-/w/vita/lua51-64bit-chunk.patch}"
OUT_DIR="${OUT_DIR:-/w/lua-vita}"
WORK_DIR="${WORK_DIR:-/tmp/lua51-vita-build}"

if [ ! -f "$PATCH_FILE" ]; then
  echo "ERROR: Lua patch file not found: $PATCH_FILE" >&2
  exit 1
fi

rm -rf "$WORK_DIR"
mkdir -p "$WORK_DIR" "$OUT_DIR/include"

echo "=== Downloading ${LUA_TARBALL} ==="
if command -v curl >/dev/null 2>&1; then
  curl -fsSL "$LUA_URL" -o "$WORK_DIR/$LUA_TARBALL"
elif command -v wget >/dev/null 2>&1; then
  wget -q "$LUA_URL" -O "$WORK_DIR/$LUA_TARBALL"
else
  echo "ERROR: Neither curl nor wget is available" >&2
  exit 1
fi

echo "${LUA_SHA256}  ${WORK_DIR}/${LUA_TARBALL}" | sha256sum -c -

echo "=== Extracting and patching Lua ${LUA_VERSION} ==="
tar -xzf "$WORK_DIR/$LUA_TARBALL" -C "$WORK_DIR"
cd "$WORK_DIR/lua-${LUA_VERSION}"
patch -p1 < "$PATCH_FILE"

echo "=== Cross-compiling liblua5.1.a for arm-vita-eabi ==="
make -C src -j"$(nproc)" liblua.a \
  CC=arm-vita-eabi-gcc \
  AR="arm-vita-eabi-ar rcu" \
  RANLIB=arm-vita-eabi-ranlib \
  MYCFLAGS="-O2"

cp src/liblua.a "$OUT_DIR/liblua5.1.a"
cp src/lua.h src/luaconf.h src/lualib.h src/lauxlib.h "$OUT_DIR/include/"

echo "=== Built $OUT_DIR/liblua5.1.a ==="
ls -lh "$OUT_DIR/liblua5.1.a"
