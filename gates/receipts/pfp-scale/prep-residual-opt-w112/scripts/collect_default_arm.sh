#!/bin/bash
# usage: collect_default_arm.sh ARMDIR DESTDIR
# Copy one ordinary-default arm's logs and record the exact column, plan,
# range and trailer digests from its scratch.
set -euo pipefail
W=$1; D=$2
rm -rf "$D"; mkdir -p "$D"
for f in rc.txt time.txt index.sha256 index-size.txt cmp-rc.txt load-before.txt load-after.txt free-before.txt free-after.txt df-before.txt df-after.txt stderr.log stdout.log scratch-bytes.txt; do
  [ -f "$W/$f" ] && cp "$W/$f" "$D/$f"
done
SCR=$(ls -d "$W"/scratch/.xsa-pfp-* | head -1)
( cd "$SCR/columns" && sha256sum parse.u64 typemeta inverse vocab histogram ) | sort -k2 > "$D/columns.sha256"
RF="$SCR/range-fragment-work/range-fragment"
[ -f "$RF/range-plan.txt" ] && sha256sum "$RF/range-plan.txt" | awk '{print $1}' > "$D/plan.sha256"
[ -f "$RF/ranges.txt" ] && sha256sum "$RF/ranges.txt" | awk '{print $1}' > "$D/ranges.sha256"
[ -f "$RF/trailer" ] && sha256sum "$RF/trailer" | awk '{print $1}' > "$D/trailer.sha256"
echo "collected $D"
