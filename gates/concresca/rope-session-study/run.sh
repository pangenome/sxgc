#!/usr/bin/env bash
# From the worktree root: timeout 1200 taskset -c 32-47 bash gates/concresca/rope-session-study/run.sh NEW_LOG_DIR
set -euo pipefail
out=$(timeout 5 realpath -m "${1:?new output directory required}")
timeout 5 mkdir "$out"
scratch=$(timeout 5 mktemp -d /tmp/rope-session.XXXXXXXX)
trap 'timeout 30 rm -rf -- "$scratch"' EXIT
exec >"$out/measurement.log" 2>&1
D=$PWD/gates/concresca/rope-session-study
V=$PWD/xsa/runtime/bit6/third_party/libsais
U=$scratch/ropebwt3
pin=b408339d0fb08fe0f4da5140507a6b8b854fa12f
export XDG_CACHE_HOME="$scratch/cache" TMPDIR="$scratch" OMP_NUM_THREADS=1
printf 'source, cpu, compiler:\n'
timeout 5 git rev-parse HEAD
timeout 5 uname -srm
timeout 5 lscpu | timeout 5 grep '^Model name:'
timeout 5 gcc --version
timeout 5 sha256sum "$D"/{rope.c,static_serve.py,run.sh,summarize.py} "$D/../lsm-session-study/study.c" "$V/token-libsais.c"
timeout 60 git clone -q https://github.com/lh3/ropebwt3 "$U"
timeout 10 git -C "$U" checkout -q --detach "$pin"
timeout 5 git -C "$U" rev-parse HEAD
timeout 5 cat "$U/LICENSE.txt"
timeout 120 taskset -c 40-43 make -C "$U" -j4 >"$scratch/upstream-build.log" 2>&1
timeout 5 gzip -nc "$scratch/upstream-build.log" >"$out/upstream-build.log.gz"
timeout 5 "$U/ropebwt3" version
timeout 5 sha256sum "$U"/{ropebwt3,rope.c,rle.c,rope.h,LICENSE.txt}
if [[ -z ${XSA:-} ]]; then
    timeout 720 taskset -c 40-47 env CARGO_TARGET_DIR="$scratch/target" BUILD_JOBS=4 cargo build --locked --offline --release --manifest-path xsa/Cargo.toml --bin xsa -j4 >"$scratch/cargo.log" 2>&1
    timeout 5 gzip -nc "$scratch/cargo.log" >"$out/cargo.log.gz"
    XSA="$scratch/target/release/xsa"
fi
XSA=$(timeout 5 realpath "$XSA")
timeout 5 "$XSA" --version
timeout 5 sha256sum "$XSA"
printf 'study: gcc -std=c11 -O3 -march=native; upstream rope.o rle.o per upstream Makefile; one benchmark thread CPU 32\n'
timeout 90 taskset -c 32 gcc -std=c11 -O3 -march=native -Wall -Wextra -Werror -I"$V" -I"$U" "$D/rope.c" "$V/token-libsais.c" "$U/rope.o" "$U/rle.o" -o "$scratch/study"
cd "$scratch"
timeout 180 taskset -c 32 /usr/bin/time -f 'wall_s=%e maxrss_KiB=%M major_faults=%F swaps=%W' ./study
timeout 5 sha256sum session.bin checkpoints.csv tokens.csv hit-fields.csv
timeout 5 gzip -nc tokens.csv >"$out/tokens.csv.gz"
timeout 5 gzip -nc checkpoints.csv >"$out/checkpoints.csv.gz"
timeout 5 gzip -nc hit-fields.csv >"$out/hit-fields.csv.gz"
timeout 480 taskset -c 32-33 python3 -u "$D/static_serve.py" "$XSA" >"$out/static-serve.log" 2>&1 || static_rc=$?
# Keep source diagnostics even on a failed static build/check.
shopt -s nullglob
for f in build-*.log serve-*.log; do printf '\n=== %s ===\n' "$f"; timeout 5 cat "$f"; done | timeout 10 gzip -n >"$out/static-diagnostics.log.gz"
if [[ ${static_rc:-0} == 0 ]]; then timeout 10 python3 "$D/summarize.py" "$out" >"$out/summary.log"; fi
exit "${static_rc:-0}"
