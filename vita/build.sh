#!/bin/sh
# Build DRL for PS Vita inside the fpc-vita Docker image.
# Run with the repository root mounted as /w:
#   docker run --rm -v "$PWD:/w" -w /w/vita fpc-vita sh build.sh
#   docker run --rm -e USE_SDL3_MIXER=0 -v "$PWD:/w" -w /w/vita fpc-vita sh build.sh
#   docker run --rm -e MODE=headless -v "$PWD:/w" -w /w/vita fpc-vita sh build.sh
#
# Missing dependencies are fetched, patched and built into <repo>/.build/ and
# refreshed when the relevant patch or build script changes. Existing workspace
# trees <repo>/drl-jhc, fpcvalkyrie-jhc, lua-vita and sdl3mixer-vita take
# precedence when present.
set -e

VITA_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(dirname "$VITA_DIR")"
BUILD_DIR="$ROOT/.build"
cd "$VITA_DIR"

FPCDIR=/opt/fpc-vita/lib/fpc/3.2.4
PPC=$FPCDIR/ppcrossarm
RTL=$FPCDIR/units/arm-embedded
P=/build/fpcsrc/packages

MODE="${MODE:-gfx}"
USE_SDL3_MIXER="${USE_SDL3_MIXER:-1}"
PROFILE="${PROFILE:-0}"
EXTRA_DEFS="${EXTRA_DEFS:-}"
SKIP_LIVEAREA="${SKIP_LIVEAREA:-0}"
REQUIRE_LIVEAREA="${REQUIRE_LIVEAREA:-0}"
SKIP_TROPHIES="${SKIP_TROPHIES:-0}"
REQUIRE_TROPHIES="${REQUIRE_TROPHIES:-0}"
# APP_VER defaults to the latest vX.Y.Z release tag (v0.1.0 -> 00.10, see app_ver.sh).
if [ -z "${APP_VER:-}" ]; then
  APP_VER="$(sh "$VITA_DIR/app_ver.sh" "$ROOT")"
fi

case "$APP_VER" in
  [0-9][0-9].[0-9][0-9]) ;;
  *) echo "APP_VER='$APP_VER' must have the form XX.YY (e.g. 01.00)" >&2; exit 1 ;;
esac
# Commit for the jhc.log header (vitalog.c); "unknown" outside a git checkout.
if [ -z "${GIT_HASH:-}" ]; then
  GIT_HASH="$(git -C "$ROOT" -c safe.directory="$ROOT" describe --abbrev=6 --dirty --always 2>/dev/null || true)"
fi
GIT_HASH="${GIT_HASH:-unknown}"

hash_files() { cat "$@" | sha256sum | cut -d' ' -f1; }

stamp_matches() { [ -f "$1" ] && [ "$(cat "$1")" = "$2" ]; }

# prepare_tree NAME URL TAG PATCH: shallow-clone upstream TAG into .build/NAME
# and apply PATCH; re-applied on a clean tree when the patch changes.
prepare_tree() {
  name="$1"; url="$2"; tag="$3"; patch_file="$4"
  dest="$BUILD_DIR/$name"
  stamp="$BUILD_DIR/$name.stamp"
  want="$tag $(hash_files "$patch_file")"
  if [ -d "$dest" ] && stamp_matches "$stamp" "$want"; then
    echo "Using $dest (up to date)"
    return
  fi
  rm -f "$stamp"
  if [ -d "$dest/.git" ] && [ "$(git -C "$dest" describe --tags 2>/dev/null)" = "$tag" ]; then
    echo "=== Resetting $name ($tag) ==="
    git -C "$dest" reset -q --hard
    git -C "$dest" clean -qfdx
  else
    echo "=== Cloning $url ($tag) ==="
    rm -rf "$dest"
    git clone -q --depth 1 --branch "$tag" "$url" "$dest"
  fi
  echo "=== Applying $(basename "$patch_file") ==="
  git -C "$dest" apply "$patch_file"
  echo "$want" > "$stamp"
}

# prepare_lib NAME LIBFILE SCRIPT [INPUT...]: run SCRIPT with OUT_DIR=.build/NAME
# when LIBFILE is missing or SCRIPT/INPUTs changed.
prepare_lib() {
  name="$1"; lib="$2"; script="$3"; shift 3
  dest="$BUILD_DIR/$name"
  stamp="$dest/.stamp"
  want="$(hash_files "$script" "$@")"
  if [ -f "$dest/$lib" ] && stamp_matches "$stamp" "$want"; then
    echo "Using $dest/$lib (up to date)"
    return
  fi
  echo "=== Building $name ==="
  rm -rf "$dest"
  OUT_DIR="$dest" PATCH_FILE="$VITA_DIR/lua51-64bit-chunk.patch" sh "$script"
  echo "$want" > "$stamp"
}

mkdir -p "$BUILD_DIR"

if [ -d "$ROOT/drl-jhc" ]; then
  DRL_DIR="$ROOT/drl-jhc"
else
  prepare_tree drl-jhc https://github.com/chaosforgeorg/drl.git 0_10_12c "$VITA_DIR/drl-vita.patch"
  DRL_DIR="$BUILD_DIR/drl-jhc"
fi

if [ -d "$ROOT/fpcvalkyrie-jhc" ]; then
  VALKYRIE_DIR="$ROOT/fpcvalkyrie-jhc"
else
  prepare_tree fpcvalkyrie-jhc https://github.com/chaosforgeorg/fpcvalkyrie.git 0_10_12 "$VITA_DIR/fpcvalkyrie-vita.patch"
  VALKYRIE_DIR="$BUILD_DIR/fpcvalkyrie-jhc"
fi

if [ -f "$ROOT/lua-vita/liblua5.1.a" ]; then
  LUA_DIR="$ROOT/lua-vita"
else
  prepare_lib lua-vita liblua5.1.a "$VITA_DIR/build-lua51.sh" "$VITA_DIR/lua51-64bit-chunk.patch"
  LUA_DIR="$BUILD_DIR/lua-vita"
fi

SDL3MIXER_DIR=""
if [ "$MODE" = "gfx" ] && [ "$USE_SDL3_MIXER" = "1" ]; then
  if [ -f "$ROOT/sdl3mixer-vita/libSDL3_mixer.a" ]; then
    SDL3MIXER_DIR="$ROOT/sdl3mixer-vita"
  else
    prepare_lib sdl3mixer-vita libSDL3_mixer.a "$VITA_DIR/build-sdl3mixer.sh"
    SDL3MIXER_DIR="$BUILD_DIR/sdl3mixer-vita"
  fi
fi

echo "Dependencies: DRL=$DRL_DIR VALKYRIE=$VALKYRIE_DIR LUA=$LUA_DIR SDL3_MIXER=${SDL3MIXER_DIR:-none}"

if [ "$SKIP_LIVEAREA" = "1" ]; then
  echo "SKIP_LIVEAREA=1: not generating LiveArea art"
elif ! python3 livearea.py; then
  if [ "$REQUIRE_LIVEAREA" = "1" ]; then
    echo "ERROR: LiveArea art generation failed and REQUIRE_LIVEAREA=1" >&2
    exit 1
  fi
  echo "Warning: LiveArea art generation failed (offline?); packing without new art" >&2
fi

# Trophy pack (vita/trophies/TROPHY.TRP + trophies.tsv). trophies.py falls back to the cache, or to
# generated placeholder icons, when Steam is unreachable; it only fails on a broken trophies.lock.
if [ "$SKIP_TROPHIES" = "1" ]; then
  echo "SKIP_TROPHIES=1: building the VPK without trophies"
elif ! python3 trophies.py build; then
  if [ "$REQUIRE_TROPHIES" = "1" ]; then
    echo "ERROR: trophy pack generation failed and REQUIRE_TROPHIES=1" >&2
    exit 1
  fi
  echo "Warning: trophy pack generation failed; packing without trophies" >&2
fi

if [ "$PROFILE" = "1" ]; then
  PPC_PROF_DEFS="-dVITA_PROFILE"
  CC_PROF_DEFS="-DVITA_PROFILE"
  PROF_OBJ="out/vitaprof.o"
else
  PPC_PROF_DEFS=""
  CC_PROF_DEFS=""
  PROF_OBJ=""
fi

case "$MODE" in
  headless)
    PPC_MODE_DEFS="-dVITA_HEADLESS"
    CC_VITALIBS_DEFS="-DVITA_HEADLESS"
    LINK_LIBS="-lSceRtc_stub -lScePower_stub -lSceDisplay_stub -lSceGxm_stub -lSceSysmodule_stub \
      -lSceCtrl_stub -lSceCommonDialog_stub -lSceAppUtil_stub -lSceAppMgr_stub \
      -lm -lc"
    ;;
  gfx)
    PPC_MODE_DEFS=""
    if [ "$USE_SDL3_MIXER" = "1" ]; then
      CC_VITALIBS_DEFS="-DVITA_USE_SDL3_MIXER"
      MIXER_LIB="$SDL3MIXER_DIR/libSDL3_mixer.a"
    else
      CC_VITALIBS_DEFS=""
      MIXER_LIB=""
    fi
    LINK_LIBS="-lSDL3_image $MIXER_LIB -lSDL3 -lvitaGL -lvitashark -lSceShaccCgExt -ltaihen_stub \
      -lmathneon -lpng16 -ltiff -ljpeg -lwebpmux -lwebpdemux -lwebp -lsharpyuv -lz \
      -lSceShaccCg_stub -lSceKernelDmacMgr_stub -lSceIme_stub -lSceGxm_stub \
      -lSceDisplay_stub -lSceCtrl_stub -lSceAppMgr_stub -lSceAppUtil_stub \
      -lSceAudio_stub -lSceAudioIn_stub -lSceSysmodule_stub -lSceIofilemgr_stub \
      -lSceCommonDialog_stub -lSceTouch_stub -lSceHid_stub -lSceMotion_stub \
      -lScePower_stub -lSceProcessmgr_stub -lSceCamera_stub -lSceRtc_stub \
      -lSceNpManager_stub_weak -lSceNpTrophy_stub_weak \
      -lstdc++ -lpthread -lm -lc"
    ;;
  *)
    echo "Unknown MODE='$MODE' (expected 'gfx' or 'headless')" >&2
    exit 1
    ;;
esac

OPT="-Tembedded -Parm -Cparmv7a -CfVFPV3 -CaEABIHF -OoFASTMATH -O2 -XParm-vita-eabi- -Cn -Fu$RTL/rtl -Fu$RTL/rtl-extra"
PK="-Fu$P/rtl-objpas/src/inc -Fi$P/rtl-objpas/src/inc -Fu$P/fcl-base/src -Fi$P/fcl-base/src -Fu$P/fcl-xml/src -Fi$P/fcl-xml/src -Fu$P/hash/src -Fu$P/paszlib/src -Fi$P/paszlib/src"

rm -rf out && mkdir -p out/u

echo "=== Compiling DRL (MODE=$MODE, PROFILE=$PROFILE, Pascal -> ARM .o) ==="
$PPC $OPT $PK -dVITA $PPC_MODE_DEFS $PPC_PROF_DEFS $EXTRA_DEFS \
  -Fu"$VITA_DIR" \
  -Fu"$VALKYRIE_DIR/src" -Fu"$VALKYRIE_DIR/libs" \
  -Fu"$DRL_DIR/src" -Fi"$DRL_DIR/src" \
  -FUout/u -FEout/u -ve \
  "$DRL_DIR/src/drl.pas"

echo "=== Compiling Vita C shim (MODE=$MODE, PROFILE=$PROFILE, GIT_HASH=$GIT_HASH) ==="
arm-vita-eabi-gcc -c -O2 -Wall $CC_PROF_DEFS -o out/main.o main.c
arm-vita-eabi-gcc -c -O2 -Wall $CC_VITALIBS_DEFS $CC_PROF_DEFS -o out/vitafs.o vitafs.c
arm-vita-eabi-gcc -c -O2 -Wall $CC_VITALIBS_DEFS $CC_PROF_DEFS -o out/vitalibs.o vitalibs.c
arm-vita-eabi-gcc -c -O2 -Wall $CC_VITALIBS_DEFS -o out/vitaboot.o vitaboot.c
arm-vita-eabi-gcc -c -O2 -Wall $CC_VITALIBS_DEFS -o out/vitatrophy.o vitatrophy.c
arm-vita-eabi-gcc -c -O2 -Wall -DVITA_APP_VER="\"$APP_VER\"" -DVITA_GIT_HASH="\"$GIT_HASH\"" -o out/vitalog.o vitalog.c
arm-vita-eabi-gcc -c -O2 -Wall -o out/vitaperf.o vitaperf.c
arm-vita-eabi-gcc -c -O2 -Wall $CC_VITALIBS_DEFS -o out/vitatouch.o vitatouch.c
if [ "$PROFILE" = "1" ]; then
  arm-vita-eabi-gcc -c -O2 -Wall $CC_PROF_DEFS -o out/vitaprof.o vitaprof.c
fi

echo "=== Linking drl.elf (MODE=$MODE, PROFILE=$PROFILE) ==="
RTL_OBJS="$(ls $RTL/rtl/*.o | grep -v allwinner_a20) $(ls $RTL/rtl-extra/*.o 2>/dev/null || true)"
arm-vita-eabi-gcc -Wl,-q -Wl,--gc-sections -Wl,--defsym=__sce_headroom=0x10000 -o out/drl.elf \
  out/main.o out/vitafs.o out/vitalibs.o out/vitaboot.o out/vitatrophy.o out/vitalog.o out/vitaperf.o out/vitatouch.o $PROF_OBJ \
  out/u/*.o \
  $RTL_OBJS \
  "$LUA_DIR/liblua5.1.a" \
  $LINK_LIBS

echo "=== Packaging VPK (APP_VER=$APP_VER) ==="
vita-elf-create out/drl.elf out/drl.velf
vita-make-fself -s out/drl.velf out/eboot.bin
# No NP_COMMUNICATION_ID in param.sfo: the firmware finds app0:sce_sys/trophy/<comm id>/TROPHY.TRP
# from the SceNpCommunicationId that vitatrophy.c passes to sceNpTrophyCreateContext.
vita-mksfoex -s TITLE_ID=JHCV00001 -s APP_VER="$APP_VER" -s VERSION=01.00 "Jupiter Hell Classic" out/param.sfo
set --
if [ -f livearea/icon0.png ] && [ -f livearea/bg0.png ] && \
   [ -f livearea/gate.png ] && [ -f livearea/pic0.png ] && \
   [ -f template.xml ]; then
  echo "Including LiveArea artwork from vita/livearea/"
  set -- "$@" \
    -a livearea/icon0.png=sce_sys/icon0.png \
    -a livearea/pic0.png=sce_sys/pic0.png \
    -a livearea/bg0.png=sce_sys/livearea/contents/bg0.png \
    -a livearea/gate.png=sce_sys/livearea/contents/gate.png \
    -a template.xml=sce_sys/livearea/contents/template.xml
elif [ "$REQUIRE_LIVEAREA" = "1" ]; then
  echo "ERROR: LiveArea artwork missing in vita/livearea/ and REQUIRE_LIVEAREA=1" >&2
  exit 1
else
  echo "Note: LiveArea artwork not found in vita/livearea/; packing VPK without LiveArea art."
fi
if [ "$SKIP_TROPHIES" != "1" ] && [ -f trophies/TROPHY.TRP ] && [ -f trophies/trophies.tsv ]; then
  echo "Including trophy pack from vita/trophies/ (JHCV00001_00)"
  set -- "$@" \
    -a trophies/TROPHY.TRP=sce_sys/trophy/JHCV00001_00/TROPHY.TRP \
    -a trophies/trophies.tsv=trophies.tsv
elif [ "$SKIP_TROPHIES" != "1" ] && [ "$REQUIRE_TROPHIES" = "1" ]; then
  echo "ERROR: trophy pack missing in vita/trophies/ and REQUIRE_TROPHIES=1" >&2
  exit 1
fi
vita-pack-vpk -s out/param.sfo -b out/eboot.bin "$@" out/jhcvita.vpk
ls -lh out/drl.elf out/jhcvita.vpk
