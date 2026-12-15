#!/bin/bash
# Private chi-writer build for boundary-fragment experiments.  The only
# behavioral difference from the production TU is XSA_LAB_SKIP_GROUP_GRID_CHECKS,
# which lets a chi-only child continue a run/m1 block grid that the unused local
# m1 stream never had.  The public build never defines this macro.
set -euo pipefail
ROOT=$(git -C "$(dirname "$0")" rev-parse --show-toplevel)
D=${DEPS_ROOT:-/tmp/xt/out/stages-euvb6ep2}
OUT=${1:-/tmp/slice-work/xsa_finish_lab}
g++ -std=c++20 -O2 -g -fopenmp -DXSA_LAB_SKIP_GROUP_GRID_CHECKS \
  -I"$D/deps/sdsl/include" -I"$D/rpfbwt-build/generated" -I"$ROOT/xsa/runtime" \
  "$ROOT/xsa/runtime/bit6/xsa_finish.cpp" \
  "$D/rpfbwt-build/gsacak64.o" \
  "$D/rpfbwt-build/_deps/divsufsort-build/lib/libdivsufsort64.a" \
  "$D/rpfbwt-build/_deps/divsufsort-build/lib/libdivsufsort.a" \
  "$D/rpfbwt-build/_deps/sdsl-build/lib/libsdsl.a" \
  -lcrypto -pthread -o "$OUT"
