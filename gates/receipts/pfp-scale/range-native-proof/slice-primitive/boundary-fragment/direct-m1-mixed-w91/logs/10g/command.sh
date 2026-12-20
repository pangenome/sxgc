#!/bin/bash
# W91 fresh ordinary-default full 10 GB gate (no --pfp, no --range-native-*,
# no expected pin flags, no private env).  Same command shape as W88.
set -u
W=/mnt/nvme1n1/erikg/w91/10g-default
X=/tmp/w91-target/release/xsa
mkdir -p "$W/scratch" "$W/out" "$W/logs"
cd /home/erikg/worktrees/sxgc/pi-worktree-7adcd5da-87b2-4141-9d35-21bdf0c4f1d2-s0-0
date -u +%FT%TZ > "$W/logs/start-utc.txt"
date +%s > "$W/logs/start-epoch.txt"
cat /proc/loadavg > "$W/logs/load-before.txt"
free -b > "$W/logs/free-before.txt"
df -B1 "$W" /mnt/nvme2n1 > "$W/logs/df-before.txt"
sha256sum "$X" > "$W/logs/binary.sha256"
cp "$W/../logs/run_10g.sh" "$W/logs/command.sh" 2>/dev/null || true
cat > "$W/logs/arm-command.txt" <<'CMD'
env -i PATH=/usr/bin:/bin HOME=/home/erikg \
  taskset -c 0-255 /usr/bin/time -v -o /mnt/nvme1n1/erikg/w91/10g-default/logs/arm-time.txt \
  /tmp/w91-target/release/xsa build /mnt/nvme2n1/erikg/pf-10gb.txt \
  --docs-map /mnt/nvme2n1/erikg/pilemap100 \
  -T /mnt/nvme1n1/erikg/w91/10g-default/scratch \
  -o /mnt/nvme1n1/erikg/w91/10g-default/out/index
CMD
( while [ ! -f "$W/logs/arm-rc.txt" ]; do
    echo "$(date +%s) $(cat /proc/loadavg) $(free -b | awk 'NR==2{print $3"/"$7}')" >> "$W/logs/samples.tsv"
    sleep 30
  done ) &
echo $! > "$W/logs/sampler.pid"
env -i PATH=/usr/bin:/bin HOME=/home/erikg \
  taskset -c 0-255 /usr/bin/time -v -o "$W/logs/arm-time.txt" \
  "$X" build /mnt/nvme2n1/erikg/pf-10gb.txt \
  --docs-map /mnt/nvme2n1/erikg/pilemap100 \
  -T "$W/scratch" -o "$W/out/index" \
  > "$W/logs/arm-stdout.log" 2> "$W/logs/arm-stderr.log"
echo $? > "$W/logs/arm-rc.txt"
date -u +%FT%TZ > "$W/logs/end-utc.txt"
date +%s > "$W/logs/end-epoch.txt"
cat /proc/loadavg > "$W/logs/load-after.txt"
free -b > "$W/logs/free-after.txt"
df -B1 "$W" /mnt/nvme2n1 > "$W/logs/df-after.txt"
echo done > "$W/logs/waiter.done"
