# Building jhc-vita from Source

This guide builds **`jhcvita.vpk`** completely from scratch using Docker. No local Free Pascal or VitaSDK installation is required on the host machine.

---

## Prerequisites

- **Docker** (Linux, macOS, or Windows with WSL2)
- **Git** and **curl** (or **wget**)
- **Python 3** with **Pillow** (`pip install pillow`, or `uv run --with pillow`) — optional, only needed to generate LiveArea artwork via `vita/livearea.py`
- ~4 GB of free disk space for the Docker image, upstream source trees, and build outputs
- Your own legally obtained Jupiter Hell Classic data files (`core.wad`, `jhc.wad`, `config.lua`, `font.dat`, engine `0.10.12` / `EA DEMO 0.14D`) to test or play the resulting VPK

---

## Workspace Setup

Create a working directory that will be mounted into the Docker container as `/w`, and clone `jhc-vita` alongside the exact pinned upstream repositories:

```bash
mkdir -p jhc-vita-workspace && cd jhc-vita-workspace

# 1. This repository (extract or clone its contents into the workspace root,
#    or symlink fpc-toolchain/, vita/, hello/, native/ here)
git clone https://github.com/xob0t/jhc-vita.git repo
ln -s repo/fpc-toolchain fpc-toolchain
ln -s repo/vita          vita
ln -s repo/hello         hello
ln -s repo/native        native

# 2. Free Pascal 3.2.4 compiler & RTL source
git clone --depth 1 --branch release_3_2_4 \
  https://gitlab.com/freepascal.org/fpc/source.git fpcsrc

# 3. DRL engine (must match JHC data version: tag 0_10_12)
git clone --branch 0_10_12 \
  https://github.com/chaosforgeorg/drl.git drl-jhc

# 4. fpcvalkyrie library (matching tag 0_10_12)
git clone --branch 0_10_12 \
  https://github.com/chaosforgeorg/fpcvalkyrie.git fpcvalkyrie-jhc

# 5. SDL3_mixer at pinned commit
git clone https://github.com/libsdl-org/SDL_mixer.git SDL_mixer
git -C SDL_mixer checkout 516f7ebd82abf2a4d1d398fe08125b9f23acd8da

# 6. PUC Lua 5.1.5 source tarball
curl -LO https://www.lua.org/ftp/lua-5.1.5.tar.gz
```

Your workspace should now contain:

```text
jhc-vita-workspace/
├── drl-jhc/          # DRL at tag 0_10_12
├── fpc-toolchain/    # Dockerfile, dockerignore, fpc-vita.patch
├── fpcsrc/           # Free Pascal source at tag release_3_2_4
├── fpcvalkyrie-jhc/  # fpcvalkyrie at tag 0_10_12
├── hello/            # Optional 38-test RTL/file-I/O self-test VPK
├── lua-5.1.5.tar.gz  # PUC Lua 5.1.5 source
├── native/           # Optional native Linux x86_64 DRL build
├── SDL_mixer/        # SDL3_mixer at 516f7ebd82abf2a4d1d398fe08125b9f23acd8da
└── vita/             # Vita build scripts, shims, and patches
```

---

## Step 1: Patch FPC 3.2.4 and Build the `fpc-vita` Docker Image

Apply `fpc-toolchain/fpc-vita.patch` to `fpcsrc/` (adds Thumb/ARM interworking symbol types, 8-byte AAPCS stack alignment, and generic `rtl/embedded` OS hooks):

```bash
git -C fpcsrc apply ../fpc-toolchain/fpc-vita.patch
```

Copy the Dockerfile and `.dockerignore` into the workspace root so Docker only sends `fpcsrc/` and `Dockerfile` in the build context, then build the `fpc-vita` image:

```bash
cp fpc-toolchain/Dockerfile Dockerfile
cp fpc-toolchain/dockerignore .dockerignore
docker build -t fpc-vita .
```

The build (~75 seconds on an 8-core machine) starts from `vitasdk/vitasdk`, installs a bootstrap `fpc`, and cross-compiles FPC 3.2.4 for:

- `OS_TARGET=embedded`, `CPU_TARGET=arm`, `SUBARCH=armv7a`
- `CROSSOPT="-CpARMV7A -CfVFPV3 -CaEABIHF -OoFASTMATH"`
- `BINUTILSPREFIX=arm-vita-eabi-`

Inside the container, the compiler is installed at `/opt/fpc-vita/lib/fpc/3.2.4/ppcrossarm` with RTL units in `/opt/fpc-vita/lib/fpc/3.2.4/units/arm-embedded/{rtl,rtl-extra}` and the full patched FPC package sources in `/build/fpcsrc/packages/`.

---

## Step 2: Cross-Compile Patched PUC Lua 5.1.5

Jupiter Hell Classic's WAD archives contain 64-bit precompiled Lua 5.1 chunks (`sizeof(size_t) == 8`), which stock 32-bit Lua 5.1 rejects. Build the patched static archive (`lua-vita/liblua5.1.a`) using `vita/build-lua51.sh` (which applies `vita/lua51-64bit-chunk.patch` to `src/lundump.c` and cross-compiles with `arm-vita-eabi-gcc`):

```bash
docker run --rm -v "$PWD:/w" -w /w/vita fpc-vita sh build-lua51.sh
```

Verify that `lua-vita/liblua5.1.a` was created in the workspace root.

---

## Step 3: Cross-Compile `libSDL3_mixer.a`

VitaSDK ships `libSDL3.a` and `libSDL3_image.a` (plus `libvitaGL.a`), but not `SDL3_mixer`. Cross-compile `libSDL3_mixer.a` from the pinned `SDL_mixer` checkout (`516f7ebd82abf2a4d1d398fe08125b9f23acd8da`) with WAV and bundled `stb_vorbis` decoders enabled (zero extra codec library dependencies, ~165 KB archive, 84/84 `MIX_*` symbols matched):

```bash
docker run --rm -v "$PWD:/w" -w /w/vita fpc-vita sh build-sdl3mixer.sh
```

Verify that `sdl3mixer-vita/libSDL3_mixer.a` was created in the workspace root.

---

## Step 4: Apply the `fpcvalkyrie` and `drl` Vita Patches

Apply the PS Vita port patches to the two Pascal repositories:

```bash
git -C fpcvalkyrie-jhc apply ../vita/fpcvalkyrie-vita.patch
git -C drl-jhc         apply ../vita/drl-vita.patch
```

Both patches isolate all Vita-specific code under `{$IFDEF VITA}` so native Linux/desktop builds continue to compile cleanly from the same trees.

---

## Step 5: Generate LiveArea Artwork (Optional)

No copyrighted store or game artwork is stored in this repository. To package `jhcvita.vpk` with a PS Vita Home Screen bubble icon, LiveArea background, start gate logo, and launch splash, run `vita/livearea.py` on the host before building:

```bash
python3 vita/livearea.py
# Or without installing Pillow globally:
# uv run --with pillow python vita/livearea.py
```

This downloads the public Steam CDN store artwork for Jupiter Hell Classic (AppID `3126530`) once into gitignored `vita/livearea/store/` (no Steam client or login required) and writes four 8-bit indexed PNGs into `vita/livearea/`:

- `icon0.png` (`128×128`, opaque 8-bit indexed — Home Screen bubble)
- `bg0.png` (`840×500`, opaque 8-bit indexed — LiveArea background)
- `gate.png` (`280×158`, 8-bit indexed with single transparent entry — LiveArea start gate)
- `pic0.png` (`960×544`, opaque 8-bit indexed — launch splash screen; also the background of the in-game boot loading screen drawn by `vita/vitaboot.c`)

`vita/template.xml` uses `format-ver="01.00"` and `build.sh` writes `APP_VER=01.00` / `VERSION=01.00` into `param.sfo`; with those values the LiveArea `bg0.png`, `gate.png`, and `template.xml` are installed into `ur0:appmeta/JHCV00001/livearea/contents/`.

Subsequent runs skip regeneration when `vita/livearea/stamp.txt` matches the script and cached sources (pass `--force` to regenerate).

---

## Step 6: Build `jhcvita.vpk`

Run `vita/build.sh` inside the `fpc-vita` container:

```bash
docker run --rm -v "$PWD:/w" -w /w/vita fpc-vita sh build.sh
```

This compiles all ~127k lines of Pascal (`drl.pas` + `fpcvalkyrie` + required FPC FCL packages) with `ppcrossarm -Cn`, compiles `main.c`, `vitafs.c`, `vitalibs.c`, and `vitaboot.c` (plus `vitaprof.c` with `PROFILE=1`) with `arm-vita-eabi-gcc`, links `drl.elf` with `-Wl,--defsym=__sce_headroom=0x10000`, and packages the VPK (automatically including `vita/livearea/{icon0,bg0,gate,pic0}.png` and `vita/template.xml` when generated):

- `vita/out/drl.elf` (~8.6 MB)
- `vita/out/jhcvita.vpk` (~4.8 MB with LiveArea art, `TITLE_ID=JHCV00001`)

### Build Options

`vita/build.sh` supports environment variables for alternative build configurations:

| Variable | Values | Description |
| --- | --- | --- |
| `MODE` | `gfx` (default), `headless` | `gfx` builds the full vitaGL + SDL3 graphics app. `headless` defines `-dVITA_HEADLESS` / `-DVITA_HEADLESS` and links without SDL3 or vitaGL (~3.8 MB ELF / ~1.7 MB VPK) for console/engine-boot verification. |
| `USE_SDL3_MIXER` | `1` (default), `0` | Enables (`-DVITA_USE_SDL3_MIXER`) or disables linking `/w/sdl3mixer-vita/libSDL3_mixer.a` in `gfx` mode. |
| `PROFILE` | `0` (default), `1` | `1` defines `-dVITA_PROFILE` / `-DVITA_PROFILE` and links `vitaprof.c`: a microsecond CPU/GPU/IO profiler with zero per-frame allocations that writes per-stage timings every 60 frames and boot phase marks (`BOOT_START` … `BOOT_DONE`) to `ux0:data/jhc/perf.log`. Release builds (`PROFILE=0`) contain no profiler code (`arm-vita-eabi-nm out/drl.elf \| grep -c vita_prof` prints `0`). |
| `EXTRA_DEFS` | (empty by default) | Extra flags/defines forwarded to `ppcrossarm`. |

Examples:

```bash
# Graphics build without SDL3_mixer audio
docker run --rm -e USE_SDL3_MIXER=0 -v "$PWD:/w" -w /w/vita fpc-vita sh build.sh

# Profiling build (writes ux0:data/jhc/perf.log)
docker run --rm -e PROFILE=1 -v "$PWD:/w" -w /w/vita fpc-vita sh build.sh

# Headless console/engine-boot build (no SDL3 / vitaGL)
docker run --rm -e MODE=headless -v "$PWD:/w" -w /w/vita fpc-vita sh build.sh
```

### Regenerating `vita/vitalibs.c`

`vita/vitalibs.c` is checked into the repository and only needs to be regenerated if you update `fpcvalkyrie-jhc/libs/`, VitaSDK (`libSDL3.a`, `libSDL3_image.a`, `libvitaGL.a`), or `libSDL3_mixer.a`:

```bash
docker run --rm -v "$PWD:/w" -w /w/vita fpc-vita python3 gen_symtab.py \
  --valkyrie-libs /w/fpcvalkyrie-jhc/libs \
  --vitasdk-lib /usr/local/vitasdk/arm-vita-eabi/lib \
  --mixer-lib /w/sdl3mixer-vita/libSDL3_mixer.a \
  --output /w/vita/vitalibs.c
```

`gen_symtab.py` also emits `vita_gl_init` / `vita_gl_swap`, which call the hand-written `vita/vitaboot.c` (`vita_boot_screen_show`) right after vitaGL starts, so regenerating never overwrites the boot screen.

Expected symbol coverage printed by `gen_symtab.py`:

- `SDL3`: `274/274` direct
- `SDL3_image`: `15/15` direct
- `GL3` (`vitaGL`): `168/346` direct (`+8` custom shims/logged stubs, `+170` no-op stubs)
- `SDL3_mixer`: `84/84` direct

---

## Optional: Building the `hello/` 38-Test Self-Test Suite

`hello/` is a standalone verification VPK (`TITLE_ID=FPCV00001`) that exercises 38 Free Pascal runtime, hard-float VFP ABI, exception, string, timer, and Vita file I/O tests (including optionally opening `ux0:data/jhc/core.wad`):

```bash
docker run --rm -v "$PWD/hello:/src" fpc-vita sh build.sh
```

This outputs `hello/out/fpcvita.vpk` and `hello/out/hello.elf`.

---

## Optional: Native Linux Build (`native/`) for Engine/Data Diagnostics

Because a Lua error crossing a Pascal C-callback frame can hang on Vita (see [`docs/ARCHITECTURE.md`](ARCHITECTURE.md#2-64-bit-precompiled-lua-51-bytecode-on-32-bit-arm)), keeping a native Linux x86_64 build is useful for quickly checking WAD/engine compatibility and inspecting Lua errors under GDB.

### Build the Native Container & Binary

```bash
docker build -t drl-native native/

docker run --rm -v "$PWD:/w" -w /w/drl-jhc drl-native sh /w/native/build.sh
```

This compiles `drl-jhc/bin/drl` (~3–6 s).

### Run Headlessly with Your Own Game Data

Place your `core.wad`, `jhc.wad`, `config.lua`, `font.dat`, and `drl-jhc/bin/drl` in a local run directory (e.g., `jhc-run/`):

```bash
docker run --rm \
  -v "$PWD/jhc-run:/r" \
  -v "$PWD/native:/s" \
  -w /r drl-native sh /s/run.sh 30 --graphics --no-sound
```

`native/run.sh` starts Xvfb with Mesa llvmpipe (`SDL_VIDEO_FORCE_EGL=1`), creates the `libGL.so` symlink expected by `fpcvalkyrie`, and captures logs in `drl.stdout` and `runtime.log`.

### Helpful Diagnostic Tools

- **Inspect a VDF/WAD archive** (`VDFILE02` format):
  ```bash
  python3 native/vdfls.py path/to/jhc.wad
  ```
- **Catch Lua errors before `longjmp` unwinds a Pascal frame** (`native/err.gdb`):
  Run `./drl` under `gdb -x /s/err.gdb` to break on `luaD_throw` and print the error string with `lua_tolstring(L, -1)`.
- **Symbolicate a PS Vita crash address** (`PC` / `LR` from a crash dump or Vita3K log):
  ```bash
  docker run --rm -v "$PWD:/w" fpc-vita \
    arm-vita-eabi-addr2line -f -e /w/vita/out/drl.elf 0x81XXXXXX
  ```
