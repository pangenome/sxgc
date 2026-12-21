#!/bin/bash
W=/mnt/nvme1n1/erikg/w109/100g-default
OUT="$W/logs/pss-samples.tsv"
printf 'utc\tpid\tthreads\tvmrss_kib\tvmhwm_kib\tpss_kib\tpss_anon_kib\tpss_file_kib\tchildren\tsum_children_rss_kib\n' > "$OUT"
while true; do
  wp=$(cat $W/logs/wrapper.pid 2>/dev/null || echo)
  alive=0; if [ -n "$wp" ] && kill -0 "$wp" 2>/dev/null; then alive=1; fi
  rp=$(ps -eo pid,comm,args | awk '$2=="range_fragment" && $0 ~ /w109\/100g-default\/scratch/ {print $1; exit}')
  if [ -n "$rp" ] && [ -r /proc/$rp/smaps_rollup ]; then
    ts=$(date -u +%Y-%m-%dT%H:%M:%SZ)
    th=$(awk '/^Threads:/{print $2}' /proc/$rp/status 2>/dev/null)
    rss=$(awk '/^VmRSS:/{print $2}' /proc/$rp/status 2>/dev/null)
    hwm=$(awk '/^VmHWM:/{print $2}' /proc/$rp/status 2>/dev/null)
    pss=$(awk '/^Pss:/{print $2}' /proc/$rp/smaps_rollup 2>/dev/null)
    pa=$(awk '/^Pss_Anon:/{print $2}' /proc/$rp/smaps_rollup 2>/dev/null)
    pf=$(awk '/^Pss_File:/{print $2}' /proc/$rp/smaps_rollup 2>/dev/null)
    csum=0; cn=0
    for c in $(pgrep -P $rp 2>/dev/null); do
      r=$(awk '/^VmRSS:/{print $2}' /proc/$c/status 2>/dev/null || echo 0)
      csum=$((csum + ${r:-0})); cn=$((cn + 1))
    done
    printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$ts" "$rp" "${th:-0}" "${rss:-0}" "${hwm:-0}" "${pss:-0}" "${pa:-0}" "${pf:-0}" "$cn" "$csum" >> "$OUT"
  fi
  [ "$alive" = "0" ] && break
  sleep 30
done
