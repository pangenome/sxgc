#!/bin/bash
# Private boundary-fragment lab build.  Not a product build entry point.
set -euo pipefail
ROOT=$(git -C "$(dirname "$0")" rev-parse --show-toplevel)
D=${DEPS_ROOT:-/tmp/xt/out/stages-euvb6ep2}
OUT=${1:-/tmp/slice-work/boundary_lab}
g++ -std=c++20 -O2 -g -fopenmp \
  -I"$D/deps/sdsl/include" -I"$D/rpfbwt-build/generated" -I"$ROOT/xsa/runtime" \
  "$ROOT/gates/prototypes/boundary-fragment/boundary_lab.cpp" \
  "$D/rpfbwt-build/gsacak64.o" \
  "$D/rpfbwt-build/_deps/divsufsort-build/lib/libdivsufsort64.a" \
  "$D/rpfbwt-build/_deps/divsufsort-build/lib/libdivsufsort.a" \
  "$D/rpfbwt-build/_deps/sdsl-build/lib/libsdsl.a" \
  -lcrypto -pthread -o "$OUT"
