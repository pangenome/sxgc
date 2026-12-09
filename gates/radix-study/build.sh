#!/usr/bin/env bash
# Run in the worktree root. Third-party C stays in the external checkout.
set -euo pipefail
: "${S:?private /tmp scratch directory}" "${FASTGA:?path to pinned FastGA checkout}"
test "$(git -C "$FASTGA" rev-parse HEAD)" = 178afcbba2f79abc1686e3bd2b8a916969467e83
cc -O3 -c "$FASTGA/RSDsort.c" -o "$S/gene.o"
flags=(-std=c++20 -O3 -fopenmp)
c++ "${flags[@]}" gates/radix-study/study.cpp "$S/gene.o" -o "$S/study"
c++ "${flags[@]}" gates/radix-study/hash.cpp "$S/gene.o" -o "$S/hash"
c++ "${flags[@]}" gates/radix-study/prepare.cpp -o "$S/prepare"
c++ "${flags[@]}" xsa/runtime/pfp/parse.cpp -o "$S/parse"
