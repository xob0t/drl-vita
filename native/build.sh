#!/bin/sh
# Native Linux x86_64 build of DRL, for checking engine/data compatibility.
# Run from the workspace root (with drl-jhc/ and fpcvalkyrie-jhc/ checked out at tag 0_10_12):
#   docker run --rm -v "$PWD:/w" -w /w/drl-jhc drl-native sh /w/native/build.sh
set -e
# valkyrie links Lua statically via {$linklib lua5.1.a} -> -llua5.1.a -> liblua5.1.a.a
ln -sf /usr/lib/x86_64-linux-gnu/liblua5.1.a /usr/lib/x86_64-linux-gnu/liblua5.1.a.a
mkdir -p /tmp/u
fpc -TLINUX -g -gl -Fu../fpcvalkyrie-jhc/src -Fu../fpcvalkyrie-jhc/libs \
    -Fl/usr/lib/x86_64-linux-gnu -FU/tmp/u -FEbin -l- -ve src/drl.pas
ls -la bin/drl
