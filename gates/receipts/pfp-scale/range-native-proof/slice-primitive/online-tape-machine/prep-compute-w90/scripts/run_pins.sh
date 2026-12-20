#!/bin/bash
# Reproduce W90 exact 100 MB / 1 GB ordinary-default pins.
# usage: run_pins.sh XSA_BIN TAG OUT_ROOT RAW MAP
set -euo pipefail
BIN=$1 TAG=$2 ROOT=$3 RAW=$4 MAP=$5
S=$ROOT/$TAG; rm -rf "$S"; mkdir -p "$S"
cd /tmp
{
  echo "tag=$TAG bin=$BIN sha=$(sha256sum "$BIN"|cut -c1-16) load_before=$(cat /proc/loadavg)"
  env -i PATH=/usr/bin:/bin HOME=/home/erikg taskset -c 0-63 nice -n 5 \
    /usr/bin/time -v -o "$S/time.txt" \
    "$BIN" build "$RAW" --docs-map "$MAP" -T "$S/scratch" -o "$S/index" -v \
    > "$S/stdout.log" 2> "$S/stderr.log"
  echo "rc=$? load_after=$(cat /proc/loadavg)"
  sha256sum "$S/index"; stat -c '%s %n' "$S/index"
} > "$ROOT/${TAG}.log" 2>&1
