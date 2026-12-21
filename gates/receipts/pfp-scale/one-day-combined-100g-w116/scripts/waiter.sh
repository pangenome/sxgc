#!/bin/bash
set -u
W=/mnt/nvme1n1/erikg/w116/100g-default
# wait for wrapper to exit
for i in $(seq 1 100); do
  [ -f "$W/logs/wrapper.pid" ] && break
  sleep 1
done
WP=$(cat "$W/logs/wrapper.pid" 2>/dev/null || true)
while [ -n "$WP" ] && [ -d "/proc/$WP" ]; do sleep 20; done
sleep 2
echo "waiter_done_utc $(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$W/logs/waiter.log"
echo "arm_rc $(cat "$W/logs/arm-rc.txt" 2>/dev/null || echo unknown)" >> "$W/logs/waiter.log"
if [ -f "$W/out/index" ]; then
  echo "output $(stat -c %s "$W/out/index") $W/out/index" >> "$W/logs/waiter.log"
fi
