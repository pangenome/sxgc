#!/usr/bin/env bash
# From worktree root, with a new output directory. Never opens corpus inputs.
set -euo pipefail
out=$(timeout 5 realpath -m "${1:?new output directory required}")
timeout 5 mkdir "$out"
s=$(timeout 5 mktemp -d /tmp/session-retrieval.XXXXXXXX)
trap 'timeout 30 rm -rf -- "$s"' EXIT
exec >"$out/measurement.log" 2>&1
D=$PWD/gates/concresca/session-retrieval-pilot
V=$PWD/xsa/runtime/bit6/third_party/libsais
U=$s/ropebwt3
export TMPDIR="$s" XDG_CACHE_HOME="$s/cache" PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1
pin=b408339d0fb08fe0f4da5140507a6b8b854fa12f
timeout 5 date -u
timeout 5 git rev-parse HEAD
timeout 5 uname -srm
timeout 5 lscpu | timeout 5 grep '^Model name:'
timeout 5 gcc --version
timeout 5 python3 --version
timeout 5 sha256sum "$D"/{pilot.c,row_sa.h,fixture.py,run.sh,pipe.py,summary.py} "$D/../rope-pilot/frame.c" "$D/../rope-session-study/rope.c" "$D/../lsm-session-study/study.c" "$V/token-libsais.c"
timeout 60 git clone -q https://github.com/lh3/ropebwt3 "$U"
timeout 8 git -C "$U" checkout -q --detach "$pin"
timeout 5 git -C "$U" rev-parse HEAD
timeout 90 taskset -c 40-43 make -C "$U" -j4 rope.o rle.o >"$out/upstream-build.log" 2>&1
timeout 5 sha256sum "$U"/{rope.c,rle.c,rope.h,LICENSE.txt,rope.o,rle.o}
printf 'gcc -std=c11 -O3 -march=native -Wall -Wextra -Werror; single engine CPU32\n'
timeout 90 taskset -c 32 gcc -std=c11 -O3 -march=native -Wall -Wextra -Werror -I"$V" -I"$U" "$D/pilot.c" "$V/token-libsais.c" "$U/rope.o" "$U/rle.o" -o "$s/pilot"
cd "$s"
timeout 5 sha256sum pilot
timeout 20 taskset -c 32 ./pilot source
timeout 30 taskset -c 33 python3 "$D/fixture.py"
timeout 5 sha256sum source.bin session.bin facts.txt sweep.txt
timeout 300 taskset -c 32 /usr/bin/time -f 'wall_s=%e maxrss_KiB=%M major_faults=%F swaps=%W' stdbuf -oL ./pilot
timeout 90 taskset -c 33 python3 "$D/pipe.py" "$s/pilot"
for f in steps.csv queries.csv questions.csv dense.csv fresh.csv facts.txt sweep.txt pipe.csv pipe-questions.csv; do timeout 10 gzip -nc "$f" >"$out/$f.gz"; done
timeout 30 taskset -c 33 python3 "$D/summary.py" "$out" >"$out/summary.log"
printf 'PASS\n'
