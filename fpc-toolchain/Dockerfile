# Free Pascal 3.2.4 arm-embedded cross-compiler for PS Vita on top of VitaSDK.
# Self-contained: fetches FPC sources and applies fpc-vita.patch during the build.
#   docker build -t fpc-vita fpc-toolchain
FROM vitasdk/vitasdk

RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      fpc make cmake git curl patch ca-certificates python3 python3-pil \
 && rm -rf /var/lib/apt/lists/* \
 && git config --system --add safe.directory '*'

COPY fpc-vita.patch /tmp/fpc-vita.patch
RUN git clone --depth 1 --branch release_3_2_4 \
      https://gitlab.com/freepascal.org/fpc/source.git /build/fpcsrc \
 && git -C /build/fpcsrc apply /tmp/fpc-vita.patch \
 && rm /tmp/fpc-vita.patch

WORKDIR /build/fpcsrc
ENV OPT_CROSS="-CpARMV7A -CfVFPV3 -CaEABIHF -OoFASTMATH"
RUN make -j"$(nproc)" FPC=$(command -v fpc) all OS_TARGET=embedded CPU_TARGET=arm SUBARCH=armv7a \
      CROSSOPT="$OPT_CROSS" BINUTILSPREFIX=arm-vita-eabi- CROSSBINDIR=$VITASDK/bin \
 && make FPC=$(command -v fpc) crossinstall OS_TARGET=embedded CPU_TARGET=arm SUBARCH=armv7a \
      CROSSOPT="$OPT_CROSS" BINUTILSPREFIX=arm-vita-eabi- CROSSBINDIR=$VITASDK/bin INSTALL_PREFIX=/opt/fpc-vita
ENV PATH=/opt/fpc-vita/bin:$PATH
WORKDIR /src
