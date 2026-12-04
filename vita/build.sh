#!/bin/sh
# Build DRL for PS Vita inside the fpc-vita Docker image.
# Run from the workspace root (containing vita/, drl-jhc/, fpcvalkyrie-jhc/,
# lua-vita/, and sdl3mixer-vita/):
#   docker run --rm -v "$PWD:/w" -w /w/vita fpc-vita sh build.sh
#   docker run --rm -e USE_SDL3_MIXER=0 -v "$PWD:/w" -w /w/vita fpc-vita sh build.sh
#   docker run --rm -e MODE=headless -v "$PWD:/w" -w /w/vita fpc-vita sh build.sh
set -e

FPCDIR=/opt/fpc-vita/lib/fpc/3.2.4
PPC=$FPCDIR/ppcrossarm
RTL=$FPCDIR/units/arm-embedded
P=/build/fpcsrc/packages

MODE="${MODE:-gfx}"
USE_SDL3_MIXER="${USE_SDL3_MIXER:-1}"
PROFILE="${PROFILE:-0}"
EXTRA_DEFS="${EXTRA_DEFS:-}"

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
    LINK_LIBS="-lSceRtc_stub -lSceDisplay_stub -lSceGxm_stub -lSceSysmodule_stub \
      -lSceCtrl_stub -lSceCommonDialog_stub -lSceAppUtil_stub -lSceAppMgr_stub \
      -lm -lc"
    ;;
  gfx)
    PPC_MODE_DEFS=""
    if [ "$USE_SDL3_MIXER" = "1" ]; then
      CC_VITALIBS_DEFS="-DVITA_USE_SDL3_MIXER"
      MIXER_LIB="/w/sdl3mixer-vita/libSDL3_mixer.a"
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
  -Fu/w/vita \
  -Fu/w/fpcvalkyrie-jhc/src -Fu/w/fpcvalkyrie-jhc/libs \
  -Fu/w/drl-jhc/src -Fi/w/drl-jhc/src \
  -FUout/u -FEout/u -ve \
  /w/drl-jhc/src/drl.pas

echo "=== Compiling Vita C shim (MODE=$MODE, PROFILE=$PROFILE) ==="
arm-vita-eabi-gcc -c -O2 -Wall $CC_PROF_DEFS -o out/main.o main.c
arm-vita-eabi-gcc -c -O2 -Wall $CC_VITALIBS_DEFS $CC_PROF_DEFS -o out/vitafs.o vitafs.c
arm-vita-eabi-gcc -c -O2 -Wall $CC_VITALIBS_DEFS $CC_PROF_DEFS -o out/vitalibs.o vitalibs.c
arm-vita-eabi-gcc -c -O2 -Wall $CC_VITALIBS_DEFS -o out/vitaboot.o vitaboot.c
if [ "$PROFILE" = "1" ]; then
  arm-vita-eabi-gcc -c -O2 -Wall $CC_PROF_DEFS -o out/vitaprof.o vitaprof.c
fi

echo "=== Linking drl.elf (MODE=$MODE, PROFILE=$PROFILE) ==="
RTL_OBJS="$(ls $RTL/rtl/*.o | grep -v allwinner_a20) $(ls $RTL/rtl-extra/*.o 2>/dev/null || true)"
arm-vita-eabi-gcc -Wl,-q -Wl,--gc-sections -Wl,--defsym=__sce_headroom=0x10000 -o out/drl.elf \
  out/main.o out/vitafs.o out/vitalibs.o out/vitaboot.o $PROF_OBJ \
  out/u/*.o \
  $RTL_OBJS \
  /w/lua-vita/liblua5.1.a \
  $LINK_LIBS

echo "=== Packaging VPK ==="
vita-elf-create out/drl.elf out/drl.velf
vita-make-fself -s out/drl.velf out/eboot.bin
vita-mksfoex -s TITLE_ID=JHCV00001 -s APP_VER=01.00 -s VERSION=01.00 "Jupiter Hell Classic" out/param.sfo
if [ -f livearea/icon0.png ] && [ -f livearea/bg0.png ] && \
   [ -f livearea/gate.png ] && [ -f livearea/pic0.png ] && \
   [ -f template.xml ]; then
  echo "Including LiveArea artwork from vita/livearea/"
  vita-pack-vpk -s out/param.sfo -b out/eboot.bin \
    -a livearea/icon0.png=sce_sys/icon0.png \
    -a livearea/pic0.png=sce_sys/pic0.png \
    -a livearea/bg0.png=sce_sys/livearea/contents/bg0.png \
    -a livearea/gate.png=sce_sys/livearea/contents/gate.png \
    -a template.xml=sce_sys/livearea/contents/template.xml \
    out/jhcvita.vpk
else
  echo "Note: LiveArea artwork not found in vita/livearea/ — packing VPK without LiveArea art."
  echo "      Run 'python3 vita/livearea.py' on the host (requires Pillow) before build.sh to include it."
  vita-pack-vpk -s out/param.sfo -b out/eboot.bin out/jhcvita.vpk
fi
ls -lh out/drl.elf out/jhcvita.vpk
