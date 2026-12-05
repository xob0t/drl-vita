#!/bin/sh
# Print the param.sfo APP_VER for the latest release tag (same rule as katana-vita):
#   vMAJOR.MINOR.PATCH -> 0M.mp   (v0.1.0 -> 00.10, v1.2.1 -> 01.21)
#   vMAJOR.MINOR       -> 0M.m0   (v1.3 -> 01.30)
# APP_VER only allows XX.YY, so without a matching tag, or with any part over 9: 01.00.
# Usage: sh app_ver.sh [repo dir]   (default: the repository containing this script)
root="${1:-$(cd "$(dirname "$0")/.." && pwd)}"
# safe.directory: bind-mounted Docker workspaces are owned by another uid.
tag="$(git -c safe.directory="$root" -C "$root" describe --tags --abbrev=0 --match 'v[0-9]*' 2>/dev/null || true)"
ver="$(printf '%s\n' "$tag" | sed -n \
  -e 's/^v\([0-9]\)\.\([0-9]\)\.\([0-9]\)$/0\1.\2\3/p' \
  -e 's/^v\([0-9]\)\.\([0-9]\)$/0\1.\20/p')"
echo "${ver:-01.00}"
