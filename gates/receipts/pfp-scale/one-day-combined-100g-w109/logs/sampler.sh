#!/bin/bash
W=/mnt/nvme1n1/erikg/w109/100g-default
OUT="$W/logs/samples.tsv"
printf 'utc\tload\txsa_pid\txsa_rss_kib\txsa_etime\txsa_threads\txsa_cpus\trf_pid\trf_rss_kib\trf_etime\trf_threads\trf_cpus\tprep_pid\tprep_comm\tprep_rss_kib\tprep_etime\tprep_threads\tfree_nvme1n1\tfree_nvme2n1\twrapper_alive\n' > "$OUT"
while true; do
  ts=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  la=$(awk '{print $1" "$2" "$3}' /proc/loadavg)
  wp=$(cat $W/logs/wrapper.pid 2>/dev/null || echo)
  alive=0; if [ -n "$wp" ] && kill -0 "$wp" 2>/dev/null; then alive=1; fi
  xp=$(ps -eo pid,comm,args | awk '$2=="xsa" && $0 ~ /w109\/100g-default\/scratch/ {print $1; exit}')
  rp=$(ps -eo pid,comm,args | awk '$2=="range_fragment" && $0 ~ /w109\/100g-default\/scratch/ {print $1; exit}')
  xrss=$( [ -n "$xp" ] && ps -p "$xp" -o rss= 2>/dev/null | tr -d ' ' || echo 0)
  xet=$( [ -n "$xp" ] && ps -p "$xp" -o etime= 2>/dev/null | tr -d ' ' || echo -)
  xth=$( [ -n "$xp" ] && ps -p "$xp" -o nlwp= 2>/dev/null | tr -d ' ' || echo 0)
  xcp=$( [ -n "$xp" ] && awk '/^Cpus_allowed_list:/{print $2}' /proc/$xp/status 2>/dev/null || echo -)
  rrss=$( [ -n "$rp" ] && ps -p "$rp" -o rss= 2>/dev/null | tr -d ' ' || echo 0)
  ret=$( [ -n "$rp" ] && ps -p "$rp" -o etime= 2>/dev/null | tr -d ' ' || echo -)
  rth=$( [ -n "$rp" ] && ps -p "$rp" -o nlwp= 2>/dev/null | tr -d ' ' || echo 0)
  rcp=$( [ -n "$rp" ] && awk '/^Cpus_allowed_list:/{print $2}' /proc/$rp/status 2>/dev/null || echo -)
  pp=""; pc=""; prss=0; pet="-"; pth=0
  if [ -n "$xp" ]; then
    best=$(ps -eo pid,ppid,comm,rss,args | awk -v x="$xp" '$2==x && ($3=="pfp_lift" || $3=="pfp_parse" || $3=="stream_rank" || $3=="pfp_rows" || $3=="pfp_vocab") {print $1" "$3" "$4}' | sort -k3,3nr | head -1)
    if [ -n "$best" ]; then
      set -- $best; pp=$1; pc=$2; prss=$3
      pet=$(ps -p "$pp" -o etime= 2>/dev/null | tr -d ' ' || echo -)
      pth=$(ps -p "$pp" -o nlwp= 2>/dev/null | tr -d ' ' || echo 0)
    fi
  fi
  f1=$(df -B1 --output=avail /mnt/nvme1n1 | tail -1 | tr -d ' ')
  f2=$(df -B1 --output=avail /mnt/nvme2n1 | tail -1 | tr -d ' ')
  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$ts" "$la" "$xp" "$xrss" "$xet" "$xth" "$xcp" "$rp" "$rrss" "$ret" "$rth" "$rcp" "$pp" "$pc" "$prss" "$pet" "$pth" "$f1" "$f2" "$alive" >> "$OUT"
  [ "$alive" = "0" ] && break
  sleep 60
done
