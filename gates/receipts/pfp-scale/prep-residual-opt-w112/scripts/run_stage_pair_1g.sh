#!/bin/bash
# usage: run_stage_pair_1g.sh WORKROOT LOGDIR BASE_BUNDLE CAND_BUNDLE RAW GRANT
# Runs the 1 GB fresh-column prep stages (parse, id-parse, rank leaf, resident
# vocab) for both binaries on the same input and compares columns.
set -euo pipefail
ROOT=$1; L=$2; BB=$3; CB=$4; RAW=$5; GRANT=${6:-650000000000}
N=1000000665; BUDGET=$((2*N)); RESERVE=$((N/8))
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
  taskset -c 0-63 "$S" "$L/$side-rank.log" "$side-rank" "$B/stream_rank" inverse "$W/parse.u64" "$W/inverse" 32 "$GRANT"
  taskset -c 0-63 "$S" "$L/$side-vocab.log" "$side-vocab" "$B/pfp_parse" vocab "$RAW" "$W" "$GRANT" 32
  ( cd "$W" && sha256sum parse.u64 typemeta histogram inverse vocab level-1/parse.u64 level-1/typemeta level-1/census ) > "$L/$side-columns.sha256"
done
( cd "$ROOT/base" && sha256sum parse.u64 typemeta histogram inverse vocab level-1/parse.u64 level-1/typemeta level-1/census ) > "$L/base.flat.sha256"
( cd "$ROOT/cand" && sha256sum parse.u64 typemeta histogram inverse vocab level-1/parse.u64 level-1/typemeta level-1/census ) > "$L/cand.flat.sha256"
diff -u "$L/base.flat.sha256" "$L/cand.flat.sha256" && echo "STAGE_COLUMNS_IDENTICAL"
