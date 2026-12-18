#!/bin/bash
P=/mnt/nvme1n1/erikg/w31/plan100g-1g
OUT="$P/logs/samples.tsv"
printf 'utc\tload\txsa_rss_kib\trf_rss_kib\txsa_etime\trf_etime\tfree_nvme1n1\tfree_nvme2n1\n' > "$OUT"
while true; do
  ts=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  la=$(awk '{print $1" "$2" "$3}' /proc/loadavg)
  xp=$(ps -eo pid,comm,args | awk '$2=="xsa" && $0 ~ /\/tmp\/w31-target-gated\/release\/xsa build/ {print $1; exit}')
  rp=$(ps -eo pid,comm,args | awk '$2=="range_fragment" && $0 ~ /w31\/plan100g-1g\/plan100g-w27paged-g1G/ {print $1; exit}')
  xrss=$( [ -n "$xp" ] && ps -p "$xp" -o rss= 2>/dev/null | tr -d ' ' || echo 0)
  xet=$( [ -n "$xp" ] && ps -p "$xp" -o etime= 2>/dev/null | tr -d ' ' || echo -)
  rrss=$( [ -n "$rp" ] && ps -p "$rp" -o rss= 2>/dev/null | tr -d ' ' || echo 0)
  ret=$( [ -n "$rp" ] && ps -p "$rp" -o etime= 2>/dev/null | tr -d ' ' || echo -)
  f1=$(df -B1 --output=avail /mnt/nvme1n1 | tail -1 | tr -d ' ')
  f2=$(df -B1 --output=avail /mnt/nvme2n1 | tail -1 | tr -d ' ')
  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$ts" "$la" "$xrss" "$rrss" "$xet" "$ret" "$f1" "$f2" >> "$OUT"
  sleep 60
done
