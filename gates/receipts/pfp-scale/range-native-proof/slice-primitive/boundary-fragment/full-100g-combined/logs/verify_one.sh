#!/bin/bash
g=$1
W=/mnt/nvme1n1/erikg/w37/100g-combined
T=$W/logs/verify/chi-unit/chi_witness_chunks_test
M=/mnt/nvme1n1/erikg/m5/100g-w64-L64/work/range-fragment/full
C=$W/work/range-fragment/full/range.$g/chi
out=$($T verify $C $M/range.$g/chi 100000000001) || { echo "VERIFY_FAIL range=$g"; exit 1; }
echo "range=$g $out"
