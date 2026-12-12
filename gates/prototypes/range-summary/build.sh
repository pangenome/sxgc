#!/usr/bin/env bash
# Build the two production stages used by the summary-only carry gate.
# pfp_rows is standalone. xsa_finish reuses an already-configured Cargo stage's
# vendored SDSL/divsufsort closure; it does not build or run a >100 MB corpus.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../../.." && pwd)
OUT=${1:-/tmp/range-summary-build}
mkdir -p "$OUT"
g++ -O3 -std=c++20 -fopenmp -pthread "$ROOT/xsa/runtime/pfp/rows.cpp" \
  -lcrypto -o "$OUT/pfp_rows"
if [[ -n ${XSA_FINISH:-} ]]; then
  cp "$XSA_FINISH" "$OUT/xsa_finish"
else
  STAGE=
  while IFS= read -r d; do
    if [[ -f "$d/deps/gsacak/gsacak.c" && -f "$d/rpfbwt-build/_deps/sdsl-build/lib/libsdsl.a" ]]; then
      STAGE=$d; break
    fi
  done < <(find "$ROOT/xsa/target/release/build" -path '*/out/stages-*' -type d 2>/dev/null | xargs -r ls -dt)
  if [[ -z $STAGE ]]; then
    echo "no configured native stage; build xsa once or set XSA_FINISH" >&2
    exit 1
  fi
  SXI_DEPS="$STAGE/deps" SXI_RPFBWT_BUILD="$STAGE/rpfbwt-build" \
    bash "$ROOT/xsa/runtime/tools/build_slim_dump.sh" "$OUT/xsa_finish" bit6/xsa_finish.cpp
fi
echo "built $OUT/pfp_rows and $OUT/xsa_finish"
