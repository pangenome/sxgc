#!/usr/bin/env python3
"""W114 receipt verification: exact pins/plans/artifacts, approved credits, gates, units, cargo same-5."""
import json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PINS = {
    "100m": ("ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c", 91598584,
             "84dab417549563c19de0e092610574844dfdb29040c5bfdeb778d8c8a28931a2", 16),
    "1g": ("5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b", 846903896,
           "2cafff0fb902cac74e8c72f444650a99aed8c1bc3c37ad960f64c6146a0877f8", 142),
    "10g": ("5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7", 7780454408,
            "a25d7b66de28f100faea8f56d4de5f35128f4c4ca4f354732f99e2a812c750dd", 512),
}
STOP_HIST_PER_LANE = 3 * 257 * 16  # K=3 exact Load table = 12,336 B/lane
TAG_WINDOW_BUDGET = 384 << 20     # fixed bounded-window tag budget
GATE_PASS = {
    "route_lookahead.log": "PASS route lookahead",
    "parallel_route_refine.log": "PASS parallel route refine gate",
    "wide_lane_accounting_gate.log": "PASS wide lane accounting gate",
    "paged_parallel_construction_gate.log": "PASS paged parallel construction gate",
    "paged_construction_route_gate.log": "PASS paged construction route gate",
    "paged_route_directory_gate.log": "PASS paged route directory gate",
    "paged_capacity_arm_gate.log": "PASS paged capacity arm gate",
    "default_fast_stack_guard.log": "DEFAULT_FAST_STACK_GUARD_PASS",
}
UNIT_PASS = {
    "route_read_staging_test.log": "ROUTE_STAGING_TEST_PASS",
    "wide_lane_accounting_test.log": "WIDE_LANE_TEST_PASS",
    "paged_parallel_construction_test.log": "PAGED_PARALLEL_TEST_PASS",
    "paged_construction_route_test.log": "PAGED_CONSTRUCTION_TEST_PASS",
    "paged_route_directory_test.log": "PAGED_ROUTE_DIRECTORY_TEST_PASS",
}
checks = []


def ok(name, cond, detail=""):
    checks.append((name, bool(cond), detail))


m = json.loads((ROOT / "metrics" / "metrics.json").read_text())
ok("metrics-present", True)
for fam, (pin, size, plan, nfiles) in PINS.items():
    for side in ("base", "cand"):
        d = ROOT / "logs" / "default" / f"{side}-{fam}"
        sha = d.joinpath("index.sha256").read_text().split()[0]
        sz = int(d.joinpath("index-size.txt").read_text())
        psha = d.joinpath("plan.sha256").read_text().split()[0]
        crc = d.joinpath("cmp-rc.txt").read_text().strip()
        ok(f"{side}-{fam}-pin", sha == pin and sz == size, f"{sha[:16]}/{sz}")
        ok(f"{side}-{fam}-plan", psha == plan, psha[:16])
        ok(f"{side}-{fam}-cmp", crc == "0", crc)
        ok(f"{side}-{fam}-rc", d.joinpath("rc.txt").read_text().strip().startswith("rc=0"))
    b, c = m["pins"][fam]["base"], m["pins"][fam]["cand"]
    ok(f"{fam}-plan-identical", b["plan_sha256"] == c["plan_sha256"])
    ok(f"{fam}-ranges-identical", b["ranges_sha256"] == c["ranges_sha256"])
    ok(f"{fam}-trailer-identical", b["trailer_sha256"] == c["trailer_sha256"])
    par = m["artifact_parity"].get(fam, [])
    ok(f"{fam}-artifact-parity",
       len(par) == 3 and all(x["identical"] and x["files_base"] == nfiles and x["files_cand"] == nfiles
                             for x in par), str(par)[:120])

for fam in ("1g", "10g"):
    c = m["pins"][fam]["cand"]["route"]
    b = m["pins"][fam]["base"]["route"]
    la, pa = c.get("PFP_ROUTE_LOOKAHEAD", {}), c.get("PFP_ROUTE_PARALLEL", {})
    bla, bpa = b.get("PFP_ROUTE_LOOKAHEAD", {}), b.get("PFP_ROUTE_PARALLEL", {})
    team = int(pa["team"])
    cap = int(pa["credit_budget_min"])
    peak = int(pa["credit_peak"])
    look_unit = int(la["look_bytes"])
    stop_unit = int(la["stop_hist_unit"])
    tag_peak = int(la["tag_peak"])
    ok(f"{fam}-stop-hist-unit-exact", stop_unit == team * STOP_HIST_PER_LANE, f"{stop_unit}")
    ok(f"{fam}-look-plus-stop-within-cap", look_unit + stop_unit <= cap,
       f"{look_unit}+{stop_unit}<={cap}")
    ok(f"{fam}-tag-within-cap", tag_peak <= cap - look_unit - stop_unit,
       f"{tag_peak}<={cap - look_unit - stop_unit}")
    ok(f"{fam}-credit-peak-within-cap", peak <= cap, f"{peak}<={cap}")
    ok(f"{fam}-credit-config-unchanged", int(pa["credit_configured"]) == cap,
       f"{pa['credit_configured']} vs {cap}")
    ok(f"{fam}-window-bounds", 0 < int(pa["max_window"]) <= int(pa["window"]) == 8)
    ok(f"{fam}-stop-accounting",
       int(la["stop_hist_recon"]) + int(la["extra_decodes"]) == int(la["stops"]),
       f"{la.get('stop_hist_recon')}+{la.get('extra_decodes')}=={la.get('stops')}")
    ok(f"{fam}-stop-hist-active", int(la["stop_hist_recon"]) > 0 and int(la["extra_decodes"]) < int(bla["extra_decodes"]))
    ok(f"{fam}-census-bytes-reduced", int(c["PFP_RADIX_PHASES"]["census_bytes"]) <
       int(b["PFP_RADIX_PHASES"]["census_bytes"]))
    ok(f"{fam}-posting-read-reduced", int(c["PFP_RADIX_PHASES"]["posting_read_bytes"]) <
       int(b["PFP_RADIX_PHASES"]["posting_read_bytes"]))
    ok(f"{fam}-splits-jobs-exact",
       pa["splits"] == bpa["splits"] and pa["jobs"] == bpa["jobs"] and
       int(c["PFP_RADIX_PHASES"]["refine_write_offsets"]) == int(b["PFP_RADIX_PHASES"]["refine_write_offsets"]))
    ok(f"{fam}-refine-counters-exact",
       c["PFP_RADIX_PHASES"]["refine_parents"] == b["PFP_RADIX_PHASES"]["refine_parents"] and
       c["PFP_RADIX_PHASES"]["refine_steps"] == b["PFP_RADIX_PHASES"]["refine_steps"] and
       c["PFP_RADIX_PHASES"]["refine_splits"] == b["PFP_RADIX_PHASES"]["refine_splits"] and
       c["PFP_RADIX_PHASES"]["refined_offsets"] == b["PFP_RADIX_PHASES"]["refined_offsets"])
    ok(f"{fam}-lookahead-counters-exact",
       all(la[k] == bla[k] for k in ("L", "generations", "bin_cap", "parents", "passes",
                                     "stops", "open_windows", "gen_fallbacks",
                                     "digit_fallbacks", "max_children", "look_bytes")))

for group, expect in (("1g_pinned_40cpu", PINS["1g"][2]), ("10g_256cpu", PINS["10g"][2])):
    rows = m["plan_pairs"][group]
    plans = sorted(set(r["plan_sha256"] for r in rows))
    ok(f"plan-pairs-{group}-exact", len(plans) == 1 and plans[0] == expect, str(plans))
    ok(f"plan-pairs-{group}-base-cand", any(r["arm"].startswith("cand") for r in rows) and
       any(r["arm"].startswith("base") for r in rows))
for grp in ("1g_pinned_40cpu", "10g_256cpu"):
    rows = m["plan_pairs"][grp]
    for r in rows:
        if r["arm"].startswith("cand"):
            pa = r.get("PFP_ROUTE_PARALLEL", {})
            la = r.get("PFP_ROUTE_LOOKAHEAD", {})
            ok(f"pair-{grp}-{r['arm']}-credit",
               int(pa["credit_peak"]) <= int(pa["credit_budget_min"]) and
               int(la["stop_hist_unit"]) > 0 and int(la["tag_peak"]) > 0)

for f, tok in GATE_PASS.items():
    p = ROOT / "logs" / "gates" / f
    ok(f"gate-{f}", p.exists() and tok in p.read_text(errors="replace"),
       p.read_text(errors="replace").strip().splitlines()[-1][:120] if p.exists() else "missing")
for f, tok in UNIT_PASS.items():
    p = ROOT / "logs" / "units" / f
    ok(f"unit-{f}", p.exists() and tok in p.read_text(errors="replace"),
       p.read_text(errors="replace").strip().splitlines()[-1][:120] if p.exists() else "missing")
ct = (ROOT / "logs" / "units" / "cargo-test.log").read_text(errors="replace")
ok("cargo-same-5-failures", "145 passed; 5 failed; 2 ignored" in ct)
for n in ("build_pfp::forward::tests::forward_dense_starts_giant_and_end",
          "chain::tests::finish_as_gb_parses_and_defaults",
          "chain::tests::skip_fit_check_is_the_flag_and_allow_infeasible_is_a_silent_alias",
          "chain::tests::wit_ram_over_the_memory_cap_is_refused",
          "qlite::consult_tests::document_exclusion_is_row_bit_5_independent_of_position_bit_2"):
    ok(f"baseline-failure-{n.split('::')[-1]}", n in ct)
ok("identity-cand-version", '"dirty":true' in (ROOT / "identity" / "version-cand.json").read_text())
ok("identity-base-xsa-identical",
   (ROOT / "identity" / "base-xsa-diff-be7c7b37-to-f1da5b0c.txt").read_text().strip() == "")

bad = [c for c in checks if not c[1]]
for name, good, detail in checks:
    if not good:
        print(f"FAIL {name}: {detail}")
print(f"W114_VERIFY checks={len(checks)} failures={len(bad)}")
sys.exit(1 if bad else 0)
