#!/bin/bash
# usage: run_prep_stage_pair.sh BUNDLE TAG SCALE WORKDIR LOGDIR RAW GRANT
set -euo pipefail
B=$1; TAG=$2; SCALE=$3; W=$4; L=$5; RAW=$6; GRANT=${7:-650000000000}
case "$SCALE" in
  1g) N=1000000665 ;;
  10g) N=10000000000 ;;
  *) echo "scale must be 1g or 10g" >&2; exit 2 ;;
esac
BUDGET=$((2*N)); RESERVE=$((N/8))
rm -rf "$W"; mkdir -p "$W/parse-work"
S="$(cd "$(dirname "$0")" && pwd)/run_stage.sh"
taskset -c 0-63 "$S" "$L/$TAG-$SCALE-parse.log" "$TAG-$SCALE-parse" "$B/pfp_parse" "$RAW" "$W/parse-work" 32 "$GRANT" "$BUDGET"
mv "$W/parse-work/parse.u64" "$W/parse-work/typemeta" "$W/parse-work/histogram" "$W/"
rmdir "$W/parse-work"
T=$(stat -c %s "$W/parse.u64"); M=$(stat -c %s "$W/typemeta"); H=$(stat -c %s "$W/histogram")
FREE=$((BUDGET - RESERVE - T - M - H))
mkdir -p "$W/level-1"
taskset -c 0-63 "$S" "$L/$TAG-$SCALE-idparse.log" "$TAG-$SCALE-idparse" "$B/pfp_parse" ids "$W/parse.u64" "$W/level-1" 32 "$GRANT" "$FREE"
taskset -c 0-63 "$S" "$L/$TAG-$SCALE-rank.log" "$TAG-$SCALE-rank" "$B/stream_rank" inverse "$W/parse.u64" "$W/inverse" 32 "$GRANT"
if [ "$SCALE" = 1g ]; then
  taskset -c 0-63 "$S" "$L/$TAG-$SCALE-vocab.log" "$TAG-$SCALE-vocab" "$B/pfp_parse" vocab "$RAW" "$W" "$GRANT" 32
else
  taskset -c 0-63 "$S" "$L/$TAG-$SCALE-vocab.log" "$TAG-$SCALE-vocab" "$B/pfp_parse" vocab-buckets "$RAW" "$W" "$GRANT" 32
fi
( cd "$W" && sha256sum parse.u64 typemeta histogram inverse vocab level-1/parse.u64 level-1/typemeta level-1/census ) > "$L/$TAG-$SCALE-columns.sha256"
