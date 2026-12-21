#!/bin/bash
set -u
ROOT=/home/erikg/worktrees/sxgc/pi-worktree-636e86c0-c17d-4ff6-a129-a62cee3e1d4b-s0-0
R=$ROOT/gates/receipts/pfp-scale/wires-run-grid-opt-w110
G=$R/logs/gates
mkdir -p "$G"
X=/tmp/w110-target-final/release/xsa
BASE=/tmp/w110-target-base/release/xsa
W=/mnt/nvme1n1/erikg/w110
RAW100=/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/raw
MAP100=/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/map
COLS100=/mnt/nvme1n1/erikg/w108/base-100m/scratch/.xsa-pfp-09e4e778c8b3b753/columns
cd "$ROOT"
python3 xsa/tests/default_fast_stack_guard.py > "$G/guard.log" 2>&1; echo "GUARD_RC=$?" >> "$G/guard.log"
BUNDLE=$(cat /home/erikg/worktrees/sxgc/pi-worktree-636e86c0-c17d-4ff6-a129-a62cee3e1d4b-s0-0/gates/receipts/pfp-scale/wires-run-grid-opt-w110/identity/bundle-path.txt)
"$BUNDLE/range_fragment" selftest /tmp/w110-boundary-selftest > "$G/selftest.log" 2>&1; echo "SELFTEST_RC=$?" >> "$G/selftest.log"
g++ -O2 -std=c++20 -Ixsa/runtime xsa/tests/wires_run_overlap_test.cpp -o /tmp/w110-w49-test > "$G/w49-unit.log" 2>&1 && /tmp/w110-w49-test >> "$G/w49-unit.log" 2>&1; echo "W49_RC=$?" >> "$G/w49-unit.log"
g++ -O2 -std=c++20 -Ixsa/runtime/bit6 xsa/tests/one_expansion_test.cpp -o /tmp/w110-oe-test > "$G/one-expansion-test.log" 2>&1 && /tmp/w110-oe-test >> "$G/one-expansion-test.log" 2>&1; echo "OE_RC=$?" >> "$G/one-expansion-test.log"
python3 xsa/tests/range_fragment.py "$X" --raw "$RAW100" --map "$MAP100" --columns "$COLS100" --work /tmp/w110-rf-journal > "$G/range-fragment-journal.log" 2>&1; echo "JOURNAL_RC=$?" >> "$G/range-fragment-journal.log"
python3 xsa/tests/single_order_phase_w62_gate.py --work "$W/cand-wires-1g" --baseline "$W/base-wires-1g" --groups 512 --pin 5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b --size 846903896 --raw-total 1000000665 > "$G/w62-gate-1g-pipe256.log" 2>&1; echo "W62_RC=$?" >> "$G/w62-gate-1g-pipe256.log"
# artifact parity base vs cand (final default runs + job-pipeline arm)
B100=$(ls -d $W/base-100m/scratch/.xsa-pfp-*/range-fragment-work/range-fragment | head -1)
C100=$(ls -d $W/cand-100m/scratch/.xsa-pfp-*/range-fragment-work/range-fragment | head -1)
B1=$(ls -d $W/base-1g/scratch/.xsa-pfp-*/range-fragment-work/range-fragment | head -1)
C1=$(ls -d $W/cand-1g/scratch/.xsa-pfp-*/range-fragment-work/range-fragment | head -1)
B10=$(ls -d $W/base-10g/scratch/.xsa-pfp-*/range-fragment-work/range-fragment | head -1)
C10=$(ls -d $W/cand-10g/scratch/.xsa-pfp-*/range-fragment-work/range-fragment | head -1)
python3 "$R/scripts/artifact_parity.py" --base "$B100" --cand "$C100" --ranges 16 > "$R/logs/artifact-parity-default-100m.log" 2>&1
python3 "$R/scripts/artifact_parity.py" --base "$B1" --cand "$C1" --ranges 142 > "$R/logs/artifact-parity-default-1g.log" 2>&1
python3 "$R/scripts/artifact_parity.py" --base "$B10" --cand "$C10" --ranges 512 > "$R/logs/artifact-parity-default-10g.log" 2>&1
python3 "$R/scripts/artifact_parity.py" --base "$W/base-wires-1g/range-fragment" --cand "$W/cand-wires-1g/range-fragment" --ranges 512 > "$R/logs/artifact-parity-wires-1g.log" 2>&1
# cargo tests
env -i PATH=/home/erikg/.cargo/bin:/usr/bin:/bin HOME=/home/erikg CARGO_TARGET_DIR=/tmp/w110-target-final \
  cargo test --release --locked --manifest-path "$ROOT/xsa/Cargo.toml" -p xsa > "$G/cargo-test.log" 2>&1; echo "CARGO_RC=$?" >> "$G/cargo-test.log"
echo GATESDONE >> /tmp/w110-prof/gates.log
