#!/bin/bash
set -euo pipefail
R=$(cd "$(dirname "$0")/.." && pwd)
P=/mnt/nvme1n1/erikg/w31/plan100g-1g
PLAN="$R/logs/range-plan.txt"
M5=/mnt/nvme1n1/erikg/m5/100g-w64-L64/evidence/range-plan.txt
{
  echo "== plan parity =="
  sha256sum "$PLAN"
  cmp "$M5" "$PLAN"; echo "cmp_rc=$?"
  stat -c "%s %n" "$PLAN" "$M5"
  echo "== log assertions =="
  echo "route_build_lines=$(grep -c '^RANGE_FRAG_ROUTE_BUILD' "$R/logs/stages.stderr")"
  echo "refusal_or_fallback_lines=$(grep -cE 'PFP_ROUTE_PARALLEL_FALLBACK|PFP_ROUTE_REFINE_REFUSED|PFP_ROUTE_DIRECTORY_REFUSED|PFP_ROUTE_CONSTRUCTION_REFUSED|PFP_ROUTE_LOOKAHEAD_REFUSED' "$R/logs/stages.stderr" || true)"
  echo "construction_lines=$(grep -c '^PFP_ROUTE_CONSTRUCTION ' "$R/logs/stages.stderr")"
  echo "construction_window_route_lines=$(grep '^PFP_ROWS_FLOOR phase=route' "$R/logs/stages.stderr" | grep -c 'construction_window=2654208' || true)"
  echo "rows_floor_route_lines=$(grep -c '^PFP_ROWS_FLOOR phase=route' "$R/logs/stages.stderr")"
  echo "rows_floor_emit_lines=$(grep -c '^PFP_ROWS_FLOOR phase=emit' "$R/logs/stages.stderr")"
  echo "stages_lines=$(wc -l < "$R/logs/stages.stderr")"
  echo "parallel_fallback=$(grep '^PFP_ROUTE_PARALLEL ' "$R/logs/stages.stderr" | sed -E 's/.*fallback=([0-9]+).*/\1/')"
  echo "== journal =="
  python3 - "$R/logs/journal.json" <<'PY'
import json,sys
j=json.load(open(sys.argv[1]))
print({k:j.get(k) for k in ("format","state","ranges","tail_contract","writer_mode","plan")})
PY
  echo "== metrics =="
  python3 - "$R/metrics/metrics.json" <<'PY'
import json,sys
m=json.load(open(sys.argv[1]))
keys=("rc","plan_sha256","plan_bytes","slots_final","target_effective","final_bands","max_depth","depth_passes","refined_offsets","posting_peak","route_build_wall_s","wall_s","maxrss_kib","construction_applicable","construction_lines","construction_bounded_floor_bytes","construction_work_credit_bytes","construction_lookups","construction_page_loads","construction_evictions","rows_floor_route_max_anonymous_bytes","paged_digest","refusal_or_fallback_count")
print(json.dumps({k:m.get(k) for k in keys}, indent=2))
PY
  echo "== identity =="
  cat "$R/identity/xsa-version.txt"
  cat "$R/identity/xsa-gated.sha256"
  grep -E "files_checked|mismatches|manifest_sha256" "$R/identity/bundle-verify-installed-gated.txt"
} > "$R/logs/verification.txt"
cat "$R/logs/verification.txt"
