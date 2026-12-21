#!/bin/bash
# usage: run_stage_pair.sh TAG WORKROOT LOGDIR BASE_BUNDLE CAND_BUNDLE RAW GRANT
# Runs the 10 GB fresh-column prep stages (parse, id-parse, vocab-buckets and
# the ID lift bench) for both binaries on the same inputs and compares columns.
set -euo pipefail
TAG=$1; ROOT=$2; L=$3; BB=$4; CB=$5; RAW=$6; GRANT=${7:-650000000000}
N=10000000000; BUDGET=$((2*N)); RESERVE=$((N/8))
S="$(cd "$(dirname "$0")" && pwd)/run_stage.sh"
for side in base cand; do
  B=$([ "$side" = base ] && echo "$BB" || echo "$CB")
  W="$ROOT/$side"; rm -rf "$W"; mkdir -p "$W/parse-work"
  taskset -c 0-63 "$S" "$L/$side-parse.log" "$side-parse" "$B/pfp_parse" "$RAW" "$W/parse-work" 32 "$GRANT" "$BUDGET"
  mv "$W/parse-work/parse.u64" "$W/parse-work/typemeta" "$W/parse-work/histogram" "$W/"
  rmdir "$W/parse-work"
  T=$(stat -c %s "$W/parse.u64"); M=$(stat -c %s "$W/typemeta"); H=$(stat -c %s "$W/histogram")
  FREE=$((BUDGET - RESERVE - T - M - H))
  mkdir -p "$W/level-1"
  taskset -c 0-63 "$S" "$L/$side-idparse.log" "$side-idparse" "$B/pfp_parse" ids "$W/parse.u64" "$W/level-1" 32 "$GRANT" "$FREE"
  taskset -c 0-63 "$S" "$L/$side-rank-edge.log" "$side-rank-edge" "$B/stream_rank" inverse "$W/level-1/parse.u64" "$W/level-1/inverse" 32 "$GRANT"
  taskset -c 0-63 "$S" "$L/$side-vocab.log" "$side-vocab" "$B/pfp_parse" vocab-buckets "$RAW" "$W" "$GRANT" 32
  taskset -c 0-63 "$S" "$L/$side-lift.log" "$side-lift" "$B/pfp_lift" "$W/parse.u64" "$W/level-1" "$W/lift-inverse" 32 68719476736 15203877477
  ( cd "$W" && sha256sum parse.u64 typemeta histogram level-1/parse.u64 level-1/typemeta level-1/census level-1/inverse vocab lift-inverse ) > "$L/$side-columns.sha256"
done
( cd "$ROOT/base" && sha256sum parse.u64 typemeta histogram level-1/parse.u64 level-1/typemeta level-1/census level-1/inverse vocab lift-inverse ) > "$L/base.flat.sha256"
( cd "$ROOT/cand" && sha256sum parse.u64 typemeta histogram level-1/parse.u64 level-1/typemeta level-1/census level-1/inverse vocab lift-inverse ) > "$L/cand.flat.sha256"
diff -u "$L/base.flat.sha256" "$L/cand.flat.sha256" && echo "STAGE_COLUMNS_IDENTICAL"
