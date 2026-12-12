#!/bin/bash
# Build the step-2 range former and test-only production job/oracle fixtures.
# No XSA production route or default is modified.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../../.." && pwd)
SRC=$(cd "$HERE/../row-stream" && pwd)
OUT=${1:-$HERE}
mkdir -p "$OUT"
g++ -O3 -std=c++20 -Wno-deprecated-declarations "$HERE/row_ranges.cpp" \
  -lcrypto -o "$OUT/row_ranges"
# Test-only production planner fixture: one (job, descriptor slice) per range.
g++ -O3 -std=c++20 -fopenmp -pthread -I"$ROOT" "$SRC/job_dump.cpp" \
  -lcrypto -o "$OUT/job_dump"
D=${DIVSUFSORT_BUILD:-}
if [[ -z $D ]]; then
  MAIN=$(git -C "$ROOT" worktree list --porcelain 2>/dev/null | awk '/^worktree / && !seen++ {print $2}')
  for candidate in "${MAIN:-$ROOT}"/xsa/target/{release,debug}/build/*/out/stages-*/rpfbwt-build/_deps/divsufsort-build; do
    if [[ -f $candidate/include/divsufsort.h && -f $candidate/lib/libdivsufsort.a ]]; then D=$candidate; break; fi
  done
fi
if [[ -n $D && -f $D/include/divsufsort.h && -f $D/lib/libdivsufsort.a ]]; then
  g++ -O3 -std=c++20 -Wno-deprecated-declarations "$SRC/row43_oracle.cpp" \
    -I"$D/include" "$D/lib/libdivsufsort.a" -lcrypto -o "$OUT/row43_oracle"
  echo "built $OUT/row_ranges, $OUT/job_dump and $OUT/row43_oracle"
else
  echo "built $OUT/row_ranges and $OUT/job_dump; row43_oracle needs DIVSUFSORT_BUILD" >&2
fi
if [[ ${BUILD_PRODUCTION:-0} == 1 ]]; then
  g++ -O3 -std=c++20 -fopenmp -pthread "$ROOT/xsa/runtime/pfp/rows.cpp" \
    -lcrypto -o "$OUT/pfp_rows"
  echo "built $OUT/pfp_rows"
fi
