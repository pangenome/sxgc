#!/usr/bin/env bash
# Reconstruct only the unpermuted tables needed for a second, serial fat/thin pair.
set -euo pipefail
: "${S:?private study scratch}" "${L:?new log directory}"
D=gates/radix-study/thin
mkdir "$S/repeat-small" "$S/repeat-full"
"$S/prepare" "$S/raw" 1600000000 "$S/repeat-small" 4 > "$L/repeat-prepare.log"
ln "$S/small/payload" "$S/repeat-small/payload"
# The fat RAM control never modifies its on-disk seed.
for f in roots seed; do ln "$S/full/$f" "$S/repeat-full/$f"; done
for data in small full; do
  python3 - "$S/repeat-$data" <<'PY'
from pathlib import Path
import numpy as np,sys
p=Path(sys.argv[1])
with (p/"seed").open("rb") as f, (p/"thin24").open("xb") as out:
    while (a:=np.fromfile(f,dtype="<u8",count=5*262144)).size:
        a.reshape((-1,5))[:,[3,4,2]].tofile(out)
PY
  regime=cold; [[ $data == small ]] || regime=ram
  for op in control40 sort24; do
    "$D/run.sh" "repeat-$data" "$op" "$regime" > "$L/repeat-$regime-$op.log"
  done
  if [[ $data == small ]]; then "$D/run.sh" repeat-small permute cold > "$L/repeat-cold-permute.log"; fi
done
