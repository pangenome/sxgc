#!/bin/sh
# Canonical 100 MB product gate, direct row admission.
set -e
cd "$(dirname "$0")/../../../../.."
g++ -O3 -std=c++20 -fopenmp -pthread xsa/runtime/pfp/rows.cpp -lcrypto -o /tmp/pfp_rows.direct
rm -rf /tmp/xsa-tools-direct && mkdir /tmp/xsa-tools-direct
cp -a /home/erikg/.cache/xsa/11806625fe2d216d3e1100eaee4559f9bc0cca1000fa73c24d861f2cc399529c/. /tmp/xsa-tools-direct/
cp /tmp/pfp_rows.direct /tmp/xsa-tools-direct/pfp_rows
rm -rf /tmp/build-direct-100m
XSA_PFP_TOOLS=/tmp/xsa-tools-direct XSA_PFP_ROW_FUNNEL=direct \
/home/erikg/sxgc/xsa/target/release/xsa build \
  --pfp /mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/raw \
  --docs-map /mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/map \
  -T /tmp/build-direct-100m/scratch -o /tmp/build-direct-100m/index \
  -j 4 -m 2G --shards 4 --allow-stale-source
sha256sum /tmp/build-direct-100m/index
stat -c '%s' /tmp/build-direct-100m/index
