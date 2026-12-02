#!/bin/sh
# Reproducibly cross-compile static libSDL3_mixer.a (WAV + bundled stb_vorbis)
# for PS Vita (arm-vita-eabi) inside the fpc-vita Docker image.
#
# Usage (from the repository root):
#   docker run --rm -v "$PWD:/w" -w /w fpc-vita sh /w/vita/build-sdl3mixer.sh
#
# Output:
#   /w/sdl3mixer-vita/libSDL3_mixer.a
#   /w/sdl3mixer-vita/include/SDL3_mixer/...
set -e

SDL_MIXER_REPO="${SDL_MIXER_REPO:-https://github.com/libsdl-org/SDL_mixer.git}"
SDL_MIXER_COMMIT="516f7ebd82abf2a4d1d398fe08125b9f23acd8da"
OUT_DIR="${OUT_DIR:-/w/sdl3mixer-vita}"
WORK_DIR="${WORK_DIR:-/tmp/sdl3mixer-vita-build}"
SRC_DIR="$WORK_DIR/src"
BUILD_DIR="$WORK_DIR/build"

: "${VITASDK:=/usr/local/vitasdk}"
TOOLCHAIN_FILE="$VITASDK/share/vita.toolchain.cmake"

if [ ! -f "$TOOLCHAIN_FILE" ]; then
  echo "ERROR: VitaSDK toolchain file not found: $TOOLCHAIN_FILE" >&2
  exit 1
fi

rm -rf "$WORK_DIR"
mkdir -p "$SRC_DIR" "$BUILD_DIR" "$OUT_DIR/include"

echo "=== Fetching SDL3_mixer ($SDL_MIXER_COMMIT) ==="
git -C "$SRC_DIR" init -q
git -C "$SRC_DIR" remote add origin "$SDL_MIXER_REPO"
git -C "$SRC_DIR" fetch --depth 1 origin "$SDL_MIXER_COMMIT"
git -C "$SRC_DIR" checkout -q --detach FETCH_HEAD

echo "=== Configuring SDL3_mixer for arm-vita-eabi (WAV + bundled stb_vorbis) ==="
cmake -S "$SRC_DIR" -B "$BUILD_DIR" \
  -DCMAKE_TOOLCHAIN_FILE="$TOOLCHAIN_FILE" \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_PREFIX_PATH="$VITASDK/arm-vita-eabi" \
  -DBUILD_SHARED_LIBS=OFF \
  -DSDLMIXER_INSTALL=OFF \
  -DSDLMIXER_EXAMPLES=OFF \
  -DSDLMIXER_TESTS=OFF \
  -DSDLMIXER_DEPS_SHARED=OFF \
  -DSDLMIXER_VENDORED=OFF \
  -DSDLMIXER_WAVE=ON \
  -DSDLMIXER_VORBIS_STB=ON \
  -DSDLMIXER_VORBIS_VORBISFILE=OFF \
  -DSDLMIXER_VORBIS_TREMOR=OFF \
  -DSDLMIXER_AIFF=OFF \
  -DSDLMIXER_AU=OFF \
  -DSDLMIXER_VOC=OFF \
  -DSDLMIXER_SINEWAVE=OFF \
  -DSDLMIXER_FLAC=OFF \
  -DSDLMIXER_FLAC_LIBFLAC=OFF \
  -DSDLMIXER_FLAC_DRFLAC=OFF \
  -DSDLMIXER_GME=OFF \
  -DSDLMIXER_MIDI=OFF \
  -DSDLMIXER_MIDI_FLUIDSYNTH=OFF \
  -DSDLMIXER_MIDI_TIMIDITY=OFF \
  -DSDLMIXER_MOD=OFF \
  -DSDLMIXER_MOD_XMP=OFF \
  -DSDLMIXER_MP3=OFF \
  -DSDLMIXER_MP3_DRMP3=OFF \
  -DSDLMIXER_MP3_MPG123=OFF \
  -DSDLMIXER_OPUS=OFF \
  -DSDLMIXER_WAVPACK=OFF \
  -DSDLMIXER_SNDFILE=OFF \
  -DSDLMIXER_RAW=OFF

echo "=== Building libSDL3_mixer.a ==="
cmake --build "$BUILD_DIR" -j"$(nproc)"

ARCHIVE="$(find "$BUILD_DIR" -maxdepth 3 -name 'libSDL3_mixer.a' | head -n 1)"
if [ -z "$ARCHIVE" ] || [ ! -f "$ARCHIVE" ]; then
  echo "ERROR: libSDL3_mixer.a was not produced in $BUILD_DIR" >&2
  exit 1
fi

cp "$ARCHIVE" "$OUT_DIR/libSDL3_mixer.a"
cp -r "$SRC_DIR/include/SDL3_mixer" "$OUT_DIR/include/"

echo "=== Built $OUT_DIR/libSDL3_mixer.a ==="
ls -lh "$OUT_DIR/libSDL3_mixer.a"
MIX_COUNT="$(arm-vita-eabi-nm -g --defined-only "$OUT_DIR/libSDL3_mixer.a" | awk '$2 ~ /^[TWDBR]$/ && $3 ~ /^MIX_/ {c++} END {print c+0}')"
echo "Exported MIX_* symbols: $MIX_COUNT"
