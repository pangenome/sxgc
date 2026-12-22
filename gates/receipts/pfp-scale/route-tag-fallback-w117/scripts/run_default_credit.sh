#!/bin/bash
# usage: run_default_credit.sh TAG CREDIT X WORKDIR RAW MAP REF_INDEX
set -u
TAG=$1; CREDIT=$2; X=$3; W=$4; RAW=$5; MAP=$6; REF=$7
rm -rf "$W"; mkdir -p "$W/out"
uptime > "$W/load-before.txt"; free -m > "$W/free-before.txt"; date -u +%FT%TZ > "$W/start-utc.txt"
cd /tmp
env -i PATH=/usr/bin:/bin HOME=/home/erikg PFP_ROUTE_CREDIT="$CREDIT" taskset -c 0-255 nice -n 10 \
  /usr/bin/time -v -o "$W/time.txt" \
  "$X" build "$RAW" --docs-map "$MAP" -T "$W/scratch" -o "$W/out/index" \
  > "$W/stdout.log" 2> "$W/stderr.log"
echo "rc=$? tag=$TAG credit=$CREDIT" > "$W/rc.txt"
uptime > "$W/load-after.txt"; free -m > "$W/free-after.txt"; date -u +%FT%TZ > "$W/end-utc.txt"
if [ -f "$W/out/index" ]; then
  sha256sum "$W/out/index" > "$W/index.sha256"
  stat -c %s "$W/out/index" > "$W/index-size.txt"
  if [ -n "$REF" ] && [ -f "$REF" ]; then cmp "$W/out/index" "$REF" > "$W/cmp.txt" 2>&1; echo $? > "$W/cmp-rc.txt"; fi
fi
du -sb "$W/scratch" > "$W/scratch-bytes.txt" 2>/dev/null || true
RF=$(find "$W/scratch" -maxdepth 4 -type d -path "*/range-fragment-work/range-fragment" 2>/dev/null | head -1)
if [ -n "$RF" ]; then
  : > "$W/stages.stderr"; for f in "$RF"/logs/*.stderr; do [ -f "$f" ] && cat "$f" >> "$W/stages.stderr"; done
  for n in range-plan.txt ranges.txt trailer; do [ -f "$RF/$n" ] && sha256sum "$RF/$n" > "$W/$(echo $n | sed 's/range-plan.txt/plan.sha256/;s/ranges.txt/ranges.sha256/;s/trailer/trailer.sha256/')"; done
  COL=$(find "$W/scratch" -maxdepth 4 -type d -name columns 2>/dev/null | head -1)
  if [ -n "$COL" ]; then for c in parse.u64 typemeta inverse histogram vocab; do sha256sum "$COL/$c" >> "$W/columns.sha256" 2>/dev/null; done; fi
fi
