#!/usr/bin/env bash
# Run from the worktree root. Stdout is the complete receipt.
set -euo pipefail
scratch=$(timeout 5 mktemp -d /tmp/lsm-session.XXXXXXXX)
trap 'timeout 10 rm -rf -- "$scratch"' EXIT
vendor=xsa/runtime/bit6/third_party/libsais
study=gates/concresca/lsm-session-study
cpu=32
printf 'construction/correctness/timing: one serial thread, cpu=%s; no file corpus\n' "$cpu"
timeout 5 git rev-parse HEAD
timeout 5 sha256sum "$study/study.c" "$vendor/token-libsais.c" "$vendor/token-libsais.h"
timeout 5 uname -smr
timeout 5 cc --version
timeout 5 lscpu | timeout 5 sed -n '/^Model name:/p; /^L3 cache:/p'
printf 'compile: cc -std=c11 -O3 -march=native -Wall -Wextra (no OpenMP)\n'
timeout 90 taskset -c "$cpu" cc -std=c11 -O3 -march=native -Wall -Wextra -I"$vendor" "$study/study.c" "$vendor/token-libsais.c" -o "$scratch/study"
timeout 180 taskset -c "$cpu" /usr/bin/time -f 'wall_s=%e peak_rss_KiB=%M major_faults=%F swaps=%W' "$scratch/study" 2>&1
