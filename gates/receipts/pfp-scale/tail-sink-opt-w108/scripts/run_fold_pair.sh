#!/bin/bash
# usage: run_fold_pair.sh <xsa> <tag> <workdir> <raw> <map> <text_len> <credit> <tails_list> <ref_trailer>
set -u
X=$1; TAG=$2; W=$3; RAW=$4; MAP=$5; TL=$6; CR=$7; LIST=$8; REF=${9:-}
rm -rf "$W"; mkdir -p "$W"
uptime > "$W/load-before.txt"
env -i PATH=/usr/bin:/bin HOME=/home/erikg taskset -c 0-255 nice -n 10 \
  /usr/bin/time -v -o "$W/time.txt" \
  "$X" range-fold --map "$MAP" --text-len "$TL" --credit "$CR" \
  --tail-list "$LIST" "$W/trailer" > "$W/stdout.log" 2> "$W/stderr.log"
echo "rc=$?" > "$W/rc.txt"
uptime > "$W/load-after.txt"
sha256sum "$W/trailer" > "$W/trailer.sha256"
[ -n "$REF" ] && { cmp "$W/trailer" "$REF" > "$W/cmp.txt" 2>&1; echo $? > "$W/cmp-rc.txt"; }
echo "tag=$TAG lb=$(sed 's/.*load average: //' "$W/load-before.txt") la=$(sed 's/.*load average: //' "$W/load-after.txt")"
cat "$W/rc.txt"; cat "$W/trailer.sha256"; echo "cmp_rc=$(cat "$W/cmp-rc.txt" 2>/dev/null)"
grep -E 'Elapsed|User time|System time|Percent of CPU|Maximum resident set size' "$W/time.txt"
