#!/usr/bin/env bash
# From worktree root: timeout 1200 taskset -c 32-47 bash gates/concresca/rope-pilot/run.sh NEW_LOG_DIR
set -euo pipefail
out=$(timeout 5 realpath -m "${1:?new output directory required}")
timeout 5 mkdir "$out"
s=$(timeout 5 mktemp -d /tmp/rope-pilot-run.XXXXXXXX)
trap 'timeout 30 rm -rf -- "$s"' EXIT
exec >"$out/measurement.log" 2>&1
D=$PWD/gates/concresca/rope-pilot
V=$PWD/xsa/runtime/bit6/third_party/libsais
U=$s/upstream
export TMPDIR="$s" XDG_CACHE_HOME="$s/cache" PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1
pin=b408339d0fb08fe0f4da5140507a6b8b854fa12f
timeout 5 date -u
timeout 5 git rev-parse HEAD
timeout 5 uname -srm
timeout 5 lscpu | timeout 5 grep '^Model name:'
timeout 5 gcc --version
timeout 5 python3 --version
timeout 5 sha256sum "$D"/{frame.c,oracle.py,replay.py,run.sh} "$D/../rope-session-study/rope.c" "$D/../lsm-session-study/study.c" "$V/token-libsais.c"
timeout 60 git clone -q https://github.com/lh3/ropebwt3 "$U"
timeout 8 git -C "$U" checkout -q --detach "$pin"
timeout 5 git -C "$U" rev-parse HEAD
timeout 90 taskset -c 40-43 make -C "$U" -j4 rope.o rle.o >"$out/upstream-build.log" 2>&1
timeout 5 sha256sum "$U"/{rope.c,rle.c,rope.h,LICENSE.txt,rope.o,rle.o}
if [[ -z ${XSA:-} ]]; then
    timeout 660 taskset -c 40-47 env CARGO_TARGET_DIR="$s/target" BUILD_JOBS=4 cargo build --locked --offline --release --manifest-path xsa/Cargo.toml --bin xsa -j4 >"$s/cargo.log" 2>&1
    timeout 5 gzip -nc "$s/cargo.log" >"$out/cargo.log.gz"
    XSA=$s/target/release/xsa
fi
XSA=$(timeout 5 realpath "$XSA")
timeout 5 "$XSA" --version
timeout 5 sha256sum "$XSA"
printf 'C: gcc -std=c11 -O3 -march=native -Wall -Wextra -Werror; replay server CPU32 client CPU33. Static oracle CPUs34-35.\n'
timeout 90 taskset -c 32 gcc -std=c11 -O3 -march=native -Wall -Wextra -Werror -I"$V" -I"$U" "$D/frame.c" "$V/token-libsais.c" "$U/rope.o" "$U/rle.o" -o "$s/pilot"
cd "$s"
timeout 5 sha256sum pilot
timeout 60 taskset -c 32 ./pilot fixture
timeout 5 sha256sum session.bin expected.csv
timeout 90 taskset -c 32 ./pilot profile
timeout 5 gzip -nc profile.csv >"$out/profile.csv.gz"
timeout 360 taskset -c 34-35 python3 -u "$D/oracle.py" "$XSA" "$s/pilot" >"$out/oracle.log" 2>&1 || rc=$?
shopt -s nullglob
for f in build-*.log serve-*.log; do printf '\n=== %s ===\n' "$f"; timeout 5 cat "$f"; done | timeout 10 gzip -n >"$out/static-diagnostics.log.gz"
if [[ ${rc:-0} != 0 ]]; then exit "$rc"; fi
timeout 5 gzip -nc oracle-frames.tsv >"$out/oracle-frames.tsv.gz"
timeout 5 gzip -nc static-extra-pipe.csv >"$out/static-extra-pipe.csv.gz"
timeout 420 taskset -c 33 /usr/bin/time -f 'replay wall_s=%e maxrss_KiB=%M major_faults=%F swaps=%W' python3 -u "$D/replay.py" "$s/pilot"
timeout 15 gzip -nc steps.csv >"$out/steps.csv.gz"
timeout 30 taskset -c 33 python3 "$D/replay.py" summary steps.csv >"$out/summary.log"
timeout 5 sha256sum steps.csv profile.csv oracle-frames.tsv static-extra-pipe.csv
printf 'PASS\n'
