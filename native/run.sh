#!/bin/sh
# Usage inside drl-native: sh run.sh SECONDS [drl args...]  (cwd = game dir)
T=$1; shift
ln -sf /usr/lib/x86_64-linux-gnu/libGL.so.1 /usr/lib/x86_64-linux-gnu/libGL.so
Xvfb :99 -screen 0 1280x720x24 >/tmp/xvfb.log 2>&1 &
export DISPLAY=:99 LIBGL_ALWAYS_SOFTWARE=1 XDG_RUNTIME_DIR=/tmp SDL_VIDEO_FORCE_EGL=1
sleep 1
./drl "$@" > drl.stdout 2>&1 &
P=$!
i=0
while [ $i -lt $T ]; do
  sleep 5; i=$((i+5))
  kill -0 $P 2>/dev/null || { echo "drl exited early at ${i}s"; break; }
  import -window root shot_$i.png 2>/dev/null
done
kill $P 2>/dev/null; wait $P; echo "EXIT=$?"
