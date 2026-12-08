#!/usr/bin/env bash
# From worktree root: run.sh RELEASE_XSA PRE_SESSION_XSA NEW_OUTPUT_DIR
# Offline; only the generated pilot fixture. Builds no product comparator.
set -euo pipefail
x=$(timeout 5 realpath -e "${1:?release xsa}")
old=$(timeout 5 realpath -e "${2:?pre-session xsa}")
out=$(timeout 5 realpath -m "${3:?new output dir}")
timeout 5 mkdir "$out"
s=$(timeout 5 mktemp -d /tmp/xss1-qualify.XXXXXXXX)
trap 'timeout 30 rm -rf -- "$s"' EXIT
r=$PWD
d=$r/gates/concresca/session-retrieval-pilot
v=$r/xsa/runtime/bit6/third_party/libsais
u=$r/xsa/runtime/session/third_party/ropebwt3
export TMPDIR="$s" XDG_CACHE_HOME="$s/cache" PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1
{
  timeout 5 date -u
  timeout 5 git rev-parse HEAD
  timeout 5 "$x" --version
  timeout 5 "$old" --version
  timeout 5 sha256sum "$x" "$old" "$d/fixture.py" "$r/gates/concresca/session-protocol/protocol_gate.py" "$r/xsa/tests/serve_session.py"
  timeout 5 gcc --version
  timeout 5 python3 --version
} > "$out/identity.log"
timeout 60 taskset -c 32-33 python3 xsa/tests/serve_session.py "$x" > "$out/oracle.log"
timeout 90 taskset -c 32-39 python3 xsa/tests/serve_session_compat.py "$x" "$old" > "$out/compat.log"
cd "$s"
# Build the unchanged private comparison server (also generates source.bin).
# Only protocol_gate.py invokes the production-code XSS1 loop for measurement.
timeout 60 taskset -c 32 gcc -O3 -march=native -I"$v" -I"$u" "$d/pilot.c" \
  "$u/rope.c" "$u/rle.c" "$v/token-libsais.c" -o pilot 2> "$out/fixture-build.log"
timeout 20 taskset -c 32 ./pilot source
timeout 30 taskset -c 33 python3 "$d/fixture.py" > "$out/fixture.log"
timeout 5 sha256sum source.bin session.bin sweep.txt facts.txt >> "$out/fixture.log"
timeout 120 taskset -c 33 python3 "$d/pipe.py" "$s/pilot" > "$out/comparison.log"
timeout 10 gzip -nc pipe.csv > "$out/comparison.csv.gz"
timeout 180 taskset -c 33 python3 "$r/gates/concresca/session-protocol/protocol_gate.py" \
  "$x" "$s" "$out/raw" > "$out/protocol.log"
for f in queries freshness mixed; do timeout 10 gzip -n "$out/raw/$f.csv"; done
printf 'PASS: %s\n' "$out"
