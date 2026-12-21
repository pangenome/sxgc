#!/bin/bash
W=/mnt/nvme1n1/erikg/w109/100g-default
while true; do
  wp=$(cat $W/logs/wrapper.pid 2>/dev/null || echo)
  if [ -n "$wp" ] && ! kill -0 "$wp" 2>/dev/null; then
    {
      echo "waiter_done_utc $(date -u +%Y-%m-%dT%H:%M:%SZ)"
      echo "arm_rc $(cat $W/logs/arm-rc.txt 2>/dev/null || echo missing)"
      ls -l $W/out/index 2>/dev/null | awk '{print "output", $5, $9}'
      grep -E "RANGE_FRAG_DONE|RANGE_FRAG_COORDINATOR" $W/logs/arm-stderr.log 2>/dev/null | tail -2
    } >> $W/logs/waiter.log
    break
  fi
  sleep 30
done
