FROM vitasdk/vitasdk
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends fpc make && rm -rf /var/lib/apt/lists/*
COPY fpcsrc /build/fpcsrc
WORKDIR /build/fpcsrc
ENV OPT_CROSS="-CpARMV7A -CfVFPV3 -CaEABIHF -OoFASTMATH"
RUN make -j8 FPC=$(command -v fpc) all OS_TARGET=embedded CPU_TARGET=arm SUBARCH=armv7a \
      CROSSOPT="$OPT_CROSS" BINUTILSPREFIX=arm-vita-eabi- CROSSBINDIR=$VITASDK/bin \
 && make FPC=$(command -v fpc) crossinstall OS_TARGET=embedded CPU_TARGET=arm SUBARCH=armv7a \
      CROSSOPT="$OPT_CROSS" BINUTILSPREFIX=arm-vita-eabi- CROSSBINDIR=$VITASDK/bin INSTALL_PREFIX=/opt/fpc-vita
ENV PATH=/opt/fpc-vita/bin:$PATH
WORKDIR /src
