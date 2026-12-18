#!/bin/bash
g=$1
W=/mnt/nvme1n1/erikg/w37/100g-combined
T=$W/logs/verify/chi-unit/chi_witness_chunks_test
M=/mnt/nvme1n1/erikg/m5/100g-w64-L64/work/range-fragment/full
C=$W/work/range-fragment/full/range.$g/chi
tmp=$W/logs/verify/convert/conv.$g.chi
out=$($T convert $M/range.$g/chi $tmp 100000000001) || { echo "CONVERT_FAIL range=$g"; exit 1; }
s1=$(sha256sum $C | cut -d' ' -f1); s2=$(sha256sum $tmp | cut -d' ' -f1)
rm -f $tmp
if [ "$s1" != "$s2" ]; then echo "CONVERT_DIFF range=$g got=$s2 want=$s1"; exit 1; fi
echo "range=$g $out BYTE_IDENTICAL sha256=$s1"
