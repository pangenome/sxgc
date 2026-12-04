#!/bin/bash
# K3: bytes-of-DISK-READ per row, before vs after, on a corpus that does not fit
# the page cache. Both arms get the same corpus, the same flags and the same wall
# window; the metric is the kernel's own account of what the process read
# (ru_inblock via /usr/bin/time -- %I counts 512-B blocks -- and /proc/<pid>/io
# read_bytes sampled every 2 s), divided by the rows the sorter reports sorted in
# that window. A cold cache is a property of the corpus here, not an fadvise:
# pile.txt is 1.31 TB against 1.0 TB of RAM, so no run can be cache-resident.
set -u
cd /mnt/nvme2n1/erikg/KEYRADIX
CORPUS=/mnt/nvme2n1/erikg/pile.txt
SECS=${SECS:-1200}
arm() {
  local tag=$1 bin=$2
  local d=$PWD/k3/$tag
  rm -rf "$d"; mkdir -p "$d/scratch"
  echo "K3_FREE tag=$tag $(grep -E 'MemTotal|MemAvailable|^Cached' /proc/meminfo | tr '\n' ' ')" > "$d/meta"
  echo "K3_CORPUS_BYTES $(stat -c %s $CORPUS)" >> "$d/meta"
  /usr/bin/time -f "K3_WALL tag=$tag %e s INBLOCK %I" \
    setsid timeout --kill-after=10 "$SECS" "$bin" --corpus "$CORPUS" \
      --out "$d/out.sa" --scratch "$d/scratch" --threads 16 \
      --budget-bytes 48000000000 --scratch-budget-bytes 60000000000 \
      --memory-gb 48 --scratch-cap-gb 60 > "$d/run.log" 2>&1 &
  local tpid; tpid=$(pgrep -f "$d/scratch" | head -1)
  # the poller: the deepest pid running with THIS scratch dir
  local spid=""
  for i in $(seq 1 60); do spid=$(pgrep -f "scatter_sort --corpus $CORPUS --out $d/out.sa" | head -1); [ -n "$spid" ] && break; sleep 0.5; done
  : > "$d/io.samples"
  while kill -0 "$tpid" 2>/dev/null; do
    if [ -n "$spid" ] && [ -r /proc/$spid/io ]; then
      awk '/^read_bytes:/{print $2}' /proc/$spid/io >> "$d/io.samples"
    fi
    sleep 2
  done
  wait
  local rows; rows=$(grep -o 'SS_BAND band=[0-9]* rows=[0-9]*' "$d/run.log" | sed 's/.*rows=//' | awk '{s+=$1} END{printf "%d", s+0}')
  local rb; rb=$(tail -1 "$d/io.samples" 2>/dev/null); rb=${rb:-0}
  echo "K3 tag=$tag rows_sorted=$rows read_bytes=$rb bytes_per_row=$(awk -v b="$rb" -v r="$rows" 'BEGIN{if(r)printf "%.1f", b/r; else print "NA"}')"
}
cat /proc/meminfo | grep -E "MemTotal|MemAvailable|^Cached" | tr '\n' ' '; echo
arm new  $PWD/stage/scatter_sort
arm base /tmp/pre-keyradix/scatter_sort
echo K3_DONE
