#!/bin/bash
# Use only an existing xsa native build's dependency headers and libsdsl.
set -eu
W=$(realpath "$1"); OUT=$(realpath -m "$2"); here=$(dirname "$(realpath "$0")")
cd "$here/../../../.."
g++ -O2 -std=c++17 -DM64=1 -ffunction-sections -fdata-sections \
  -Ixsa/runtime/bit6 -Ixsa/runtime/bit6/pfp_ds_vendor -I"$W/deps/pfp_ds/include" \
  -I"$W/deps/spdlog/include" -I"$W/deps/gsacak" -I"$W/deps/teratools/src/include" \
  -I"$W/deps/sdsl/include" -I"$W/rpfbwt-build/_deps/divsufsort-build/include" \
  "$here/emit.cpp" -Wl,--gc-sections "$W/rpfbwt-build/_deps/sdsl-build/lib/libsdsl.a" -pthread -o "$OUT"
