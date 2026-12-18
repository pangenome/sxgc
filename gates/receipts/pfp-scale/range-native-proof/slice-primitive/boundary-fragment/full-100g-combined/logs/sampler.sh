#!/bin/bash
W=/mnt/nvme1n1/erikg/w37/100g-combined
OUT="$W/logs/samples.tsv"
printf 'utc\tload\txsa_pid\txsa_rss_kib\txsa_etime\trf_pid\trf_rss_kib\trf_etime\tfree_nvme1n1\tfree_nvme2n1\twrapper_alive\n' > "$OUT"
while true; do
  ts=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  la=$(awk '{print $1" "$2" "$3}' /proc/loadavg)
  wp=$(cat $W/logs/wrapper.pid 2>/dev/null || echo)
  alive=0; if [ -n "$wp" ] && kill -0 "$wp" 2>/dev/null; then alive=1; fi
  xp=$(ps -eo pid,comm,args | awk '$2=="xsa" && $0 ~ /--range-native-work \/mnt\/nvme1n1\/erikg\/w37\/100g-combined\/work/ {print $1; exit}')
  rp=$(ps -eo pid,comm,args | awk '$2=="range_fragment" && $0 ~ /w37\/100g-combined\/work/ {print $1; exit}')
  xrss=$( [ -n "$xp" ] && ps -p "$xp" -o rss= 2>/dev/null | tr -d ' ' || echo 0)
  xet=$( [ -n "$xp" ] && ps -p "$xp" -o etime= 2>/dev/null | tr -d ' ' || echo -)
  rrss=$( [ -n "$rp" ] && ps -p "$rp" -o rss= 2>/dev/null | tr -d ' ' || echo 0)
  ret=$( [ -n "$rp" ] && ps -p "$rp" -o etime= 2>/dev/null | tr -d ' ' || echo -)
  f1=$(df -B1 --output=avail /mnt/nvme1n1 | tail -1 | tr -d ' ')
  f2=$(df -B1 --output=avail /mnt/nvme2n1 | tail -1 | tr -d ' ')
  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$ts" "$la" "$xp" "$xrss" "$xet" "$rp" "$rrss" "$ret" "$f1" "$f2" "$alive" >> "$OUT"
  [ "$alive" = "0" ] && break
  sleep 60
done
