#!/bin/bash
set -uo pipefail
# usage: run_default.sh <cwd> <xsa> <workdir> <raw> <map> <ref>
CWD=$1; X=$2; W=$3; RAW=$4; MAP=$5; REF=$6
rm -rf "$W"; mkdir -p "$W/out"
uptime > "$W/load-before.txt"
( cd "$CWD" && env -i PATH=/usr/bin:/bin HOME=/home/erikg \
  taskset -c 0-255 nice -n 10 /usr/bin/time -v -o "$W/time.txt" \
  "$X" build "$RAW" --docs-map "$MAP" -T "$W/scratch" -o "$W/out/index" \
  > "$W/out.log" 2> "$W/stderr.log" )
echo RC=$? > "$W/rc.txt"
uptime > "$W/load-after.txt"
if [ -f "$W/out/index" ]; then
  sha256sum "$W/out/index" > "$W/index.sha256"
  cmp "$W/out/index" "$REF" > "$W/cmp.txt" 2>&1; echo $? > "$W/cmp-rc.txt"
  stat -c %s "$W/out/index" > "$W/index-size.txt"
fi
