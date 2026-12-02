#!/bin/sh
# Runs inside the fpc-vita image: docker run --rm -v $PWD:/src fpc-vita sh build.sh
# (needs the image built from fpc-vita.patch with the RTL OS hooks, see README)
set -e
FPCDIR=/opt/fpc-vita/lib/fpc/3.2.4
PPC=$FPCDIR/ppcrossarm
RTL=$FPCDIR/units/arm-embedded
OPT="-Tembedded -Parm -Cparmv7a -CfVFPV3 -CaEABIHF -OoFASTMATH -O2 -XParm-vita-eabi- -Fu$RTL/rtl -Fu$RTL/rtl-extra"

rm -rf out && mkdir -p out
$PPC $OPT -Cn -FEout -FUout -vewn hello.pas

# Objects: the program + our units (out/) and every RTL unit object except the
# bare-metal board startup (allwinner_a20 brings its own vector table/_START).
OBJS="$(ls out/*.o) $(ls $RTL/rtl/*.o | grep -v allwinner_a20)"

arm-vita-eabi-gcc -c -O2 -o out/main.o main.c
arm-vita-eabi-gcc -c -O2 -Wall -o out/vitafs.o vitafs.c
arm-vita-eabi-gcc -Wl,-q -Wl,--gc-sections -o out/hello.elf out/main.o out/vitafs.o $OBJS \
  -lvita2d -lSceDisplay_stub -lSceGxm_stub -lSceSysmodule_stub -lSceCtrl_stub \
  -lScePgf_stub -lScePvf_stub -lSceCommonDialog_stub -lSceAppUtil_stub -lSceAppMgr_stub -lSceRtc_stub \
  -lfreetype -lpng -ljpeg -lz -lm -lc

vita-elf-create out/hello.elf out/hello.velf
vita-make-fself -s out/hello.velf out/eboot.bin
vita-mksfoex -s TITLE_ID=FPCV00001 "FPC Vita Test" out/param.sfo
vita-pack-vpk -s out/param.sfo -b out/eboot.bin out/fpcvita.vpk
ls -la out/fpcvita.vpk
