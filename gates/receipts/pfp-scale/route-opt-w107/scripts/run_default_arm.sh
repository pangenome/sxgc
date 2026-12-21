#!/bin/bash
# usage: run_default_arm.sh XSA TAG WORKDIR RAW MAP REF CPUS NICE
set -u
X=$1; TAG=$2; W=$3; RAW=$4; MAP=$5; REF=$6; CPUS=${7:-0-255}; NICE=${8:-10}
rm -rf "$W"; mkdir -p "$W/out"
uptime > "$W/load-before.txt"; free -m > "$W/free-before.txt"; df -B1 /mnt/nvme1n1 /mnt/nvme2n1 > "$W/df-before.txt"
cd /tmp
env -i PATH=/usr/bin:/bin HOME=/home/erikg taskset -c "$CPUS" nice -n "$NICE" \
  /usr/bin/time -v -o "$W/time.txt" \
  "$X" build "$RAW" --docs-map "$MAP" -T "$W/scratch" -o "$W/out/index" -v \
  > "$W/stdout.log" 2> "$W/stderr.log"
echo "rc=$?" > "$W/rc.txt"
uptime > "$W/load-after.txt"; free -m > "$W/free-after.txt"; df -B1 /mnt/nvme1n1 /mnt/nvme2n1 > "$W/df-after.txt"
if [ -f "$W/out/index" ]; then
  sha256sum "$W/out/index" > "$W/index.sha256"
  stat -c %s "$W/out/index" > "$W/index-size.txt"
  if [ -n "$REF" ] && [ -f "$REF" ]; then cmp "$W/out/index" "$REF" > "$W/cmp.txt" 2>&1; echo $? > "$W/cmp-rc.txt"; fi
fi
du -sb "$W/scratch" > "$W/scratch-bytes.txt" 2>/dev/null || true
echo "tag=$TAG bin=$X sha=$(sha256sum "$X" | cut -c1-16) lb=$(sed 's/.*load average: //' "$W/load-before.txt") la=$(sed 's/.*load average: //' "$W/load-after.txt")"
cat "$W/rc.txt"; cat "$W/index.sha256" 2>/dev/null; cat "$W/index-size.txt" 2>/dev/null; echo "cmp_rc=$(cat "$W/cmp-rc.txt" 2>/dev/null)"
grep -E 'Elapsed|User time|System time|Percent of CPU|Maximum resident set size' "$W/time.txt"
grep -E '^build --pfp: (parse|parse P|rank|lift|vocab) |raw-to-prepared' "$W/stderr.log" | sed 's/^/  /'
