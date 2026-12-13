# Rebuild/refresh the candidate tool, then run the installed bundle around it.
cd xsa && g++ -O3 -std=c++20 -fopenmp -pthread runtime/pfp/rows.cpp \
  -lcrypto -o /tmp/pfp_rows.candidate -I runtime/pfp -I .
rm -rf /tmp/xsa-tools-candidate && mkdir /tmp/xsa-tools-candidate
cp -a /home/erikg/.cache/xsa/11806625fe2d216d3e1100eaee4559f9bc0cca1000fa73c24d861f2cc399529c/. \
   /tmp/xsa-tools-candidate/
cp /tmp/pfp_rows.candidate /tmp/xsa-tools-candidate/pfp_rows
XSA_PFP_TOOLS=/tmp/xsa-tools-candidate XSA_PFP_ROW_FUNNEL=parallel \
/home/erikg/sxgc/xsa/target/release/xsa build \
  --pfp /mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/raw \
  --docs-map /mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/map \
  -T /tmp/build-funnel-100c/scratch -o /tmp/build-funnel-100c/index \
  -j 4 -m 2G --shards 4 --allow-stale-source
