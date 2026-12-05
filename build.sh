#!/bin/sh
# Build vita/out/jhcvita.vpk from a fresh clone with Docker:
#   ./build.sh
#   PROFILE=1 ./build.sh
#   SKIP_TROPHIES=1 ./build.sh
#   REBUILD_TOOLCHAIN=1 ./build.sh
# Builds the fpc-vita toolchain image on first use, then runs vita/build.sh in it.
set -e

cd "$(dirname "$0")"
IMAGE="${IMAGE:-fpc-vita}"

if [ "${REBUILD_TOOLCHAIN:-0}" = "1" ] || ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
  echo "=== Building Docker image $IMAGE (fpc-toolchain/) ==="
  docker build -t "$IMAGE" fpc-toolchain
fi

set --
for var in MODE PROFILE USE_SDL3_MIXER SKIP_LIVEAREA REQUIRE_LIVEAREA SKIP_TROPHIES REQUIRE_TROPHIES APP_VER EXTRA_DEFS; do
  eval "val=\${$var+set}"
  if [ "$val" = "set" ]; then
    eval "set -- \"\$@\" -e \"$var=\$$var\""
  fi
done

exec docker run --rm "$@" -v "$PWD:/w" -w /w/vita "$IMAGE" sh build.sh
