#!/bin/bash
set -u
RAW=/mnt/nvme2n1/erikg/pf-10gb.txt
MAP=/mnt/nvme2n1/erikg/pilemap100
REF=/mnt/nvme1n1/erikg/w107/full/base-10g/out/index
BASE_X=/tmp/w108/base-bin/xsa
CAND_X=/tmp/w108-target-cand/release/xsa
/tmp/w108-prof/run_default.sh "$BASE_X" /mnt/nvme1n1/erikg/w108/base-10g "$RAW" "$MAP" "$REF" 0-255 10 -v
/tmp/w108-prof/run_default.sh "$CAND_X" /mnt/nvme1n1/erikg/w108/cand-10g "$RAW" "$MAP" "$REF" 0-255 10 -v
echo ALLDONE > /tmp/w108-10g-pair.done
