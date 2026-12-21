#!/bin/bash
set -u
ROOT=/home/erikg/worktrees/sxgc/pi-worktree-ac1f9c1e-5808-464c-9655-4ce917ba9e77-s0-0
R=$ROOT/gates/receipts/pfp-scale/wires-marker-credit-w115
G=$R/logs/gates
mkdir -p "$G"
X=/tmp/w115-target-cand/release/xsa
W=/mnt/nvme1n1/erikg/w115
RAW100=/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/raw
MAP100=/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/map
COLS100=/mnt/nvme1n1/erikg/w108/base-100m/scratch/.xsa-pfp-09e4e778c8b3b753/columns
cd "$ROOT"
python3 xsa/tests/default_fast_stack_guard.py > "$G/guard.log" 2>&1; echo "GUARD_RC=$?" >> "$G/guard.log"
BUNDLE=$(ls -dt /tmp/w115-target-cand/release/build/xsa-*/out/stages-*/bundle 2>/dev/null | head -1)
echo "$BUNDLE" > "$R/identity/bundle-path.txt"
"$BUNDLE/range_fragment" selftest /tmp/w115-boundary-selftest > "$G/selftest.log" 2>&1; echo "SELFTEST_RC=$?" >> "$G/selftest.log"
g++ -O2 -std=c++20 -fopenmp -w -Ixsa/runtime xsa/tests/wires_run_overlap_test.cpp -o /tmp/w115-w49-test > "$G/w49-unit.log" 2>&1 && /tmp/w115-w49-test >> "$G/w49-unit.log" 2>&1; echo "W49_RC=$?" >> "$G/w49-unit.log"
g++ -O2 -std=c++20 -fopenmp -w -Ixsa/runtime/bit6 xsa/tests/one_expansion_test.cpp -o /tmp/w115-oe-test > "$G/one-expansion-test.log" 2>&1 && /tmp/w115-oe-test >> "$G/one-expansion-test.log" 2>&1; echo "OE_RC=$?" >> "$G/one-expansion-test.log"
g++ -O2 -std=c++20 -fopenmp -w -Ixsa/runtime -Ixsa/runtime/rolling xsa/tests/key_group_marker_test.cpp -o /tmp/w115-marker-test > "$G/marker-test.log" 2>&1 && /tmp/w115-marker-test >> "$G/marker-test.log" 2>&1; echo "MARKER_RC=$?" >> "$G/marker-test.log"
{ /tmp/w115-marker-test refuse-pool-slots; echo "exit=$?"; } > "$G/refuse-pool-slots.log" 2>&1
{ /tmp/w115-marker-test refuse-whole-pool; echo "exit=$?"; } > "$G/refuse-whole-pool.log" 2>&1
python3 xsa/tests/range_fragment.py "$X" --raw "$RAW100" --map "$MAP100" --columns "$COLS100" --work /tmp/w115-rf-journal > "$G/range-fragment-journal.log" 2>&1; echo "JOURNAL_RC=$?" >> "$G/range-fragment-journal.log"
python3 xsa/tests/single_order_phase_w62_gate.py --work "$W/cand-wires-1g" --baseline "$W/base-wires-1g" --groups 512 --pin 5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b --size 846903896 --raw-total 1000000665 > "$G/w62-gate-1g-pipe256.log" 2>&1; echo "W62_RC=$?" >> "$G/w62-gate-1g-pipe256.log"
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
env -i PATH=/home/erikg/.cargo/bin:/usr/bin:/bin HOME=/home/erikg CARGO_TARGET_DIR=/tmp/w115-target-cand \
  cargo test --release --locked --manifest-path "$ROOT/xsa/Cargo.toml" -p xsa > "$G/cargo-test.log" 2>&1; echo "CARGO_RC=$?" >> "$G/cargo-test.log"
echo GATESDONE
