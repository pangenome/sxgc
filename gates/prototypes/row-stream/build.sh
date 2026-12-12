#!/bin/bash
# Build the reference row-former and (when a vendored divsufsort build is
# available) its independent oracle.  No XSA production route is modified.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../../.." && pwd)
OUT=${1:-$HERE}
mkdir -p "$OUT"
g++ -O2 -std=c++20 "$HERE/row_stream.cpp" -o "$OUT/row_stream"
# Bounded mode is the same exact former with ROW_STREAM_JOBS=jobs.bin.
g++ -O3 -std=c++20 "$HERE/row_stream.cpp" -o "$OUT/row_stream_bounded"
# Test-only production planner fixture: one (job, descriptor slice) per range.
g++ -O3 -std=c++20 -fopenmp -pthread -I"$ROOT" "$HERE/job_dump.cpp" -lcrypto -o "$OUT/job_dump"
# The oracle is optional for a test host: tiny tests use Python brute force.
# Supply DIVSUFSORT_BUILD or let the script find an existing native dep tree.
D=${DIVSUFSORT_BUILD:-}
if [[ -z $D ]]; then
  # Worktrees do not carry the ignored target/ tree; use the main checkout's.
  MAIN=$(git -C "$ROOT" worktree list --porcelain 2>/dev/null | awk '/^worktree / && !seen++ {print $2}')
  for candidate in "${MAIN:-$ROOT}"/xsa/target/{release,debug}/build/*/out/stages-*/rpfbwt-build/_deps/divsufsort-build; do
    if [[ -f $candidate/include/divsufsort.h && -f $candidate/lib/libdivsufsort.a ]]; then D=$candidate; break; fi
  done
fi
if [[ -n $D && -f $D/include/divsufsort.h && -f $D/lib/libdivsufsort.a ]]; then
  g++ -O3 -std=c++20 -Wno-deprecated-declarations "$HERE/row43_oracle.cpp" \
    -I"$D/include" "$D/lib/libdivsufsort.a" -lcrypto -o "$OUT/row43_oracle"
  echo "built $OUT/row_stream, $OUT/row_stream_bounded, $OUT/job_dump and $OUT/row43_oracle"
else
  echo "built $OUT/row_stream, $OUT/row_stream_bounded and $OUT/job_dump; row43_oracle needs DIVSUFSORT_BUILD (optional oracle)" >&2
fi
# A production stream can be emitted with the unmodified builder stage built
# directly from this checkout.  This does not alter any production route.
if [[ ${BUILD_PRODUCTION:-0} == 1 ]]; then
  g++ -O3 -std=c++20 -fopenmp -pthread "$ROOT/xsa/runtime/pfp/rows.cpp" -lcrypto -o "$OUT/pfp_rows"
  echo "built $OUT/pfp_rows"
fi
