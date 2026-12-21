#!/usr/bin/env python3
"""Verify the W112 prep-residual receipt from the recorded files."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
m = json.loads((ROOT / "metrics" / "metrics.json").read_text())
fail = []


def check(ok, msg):
    if not ok:
        fail.append(msg)


def ratio(a, b):
    return a / b if b else float("inf")


# Identity: base is the clean f222a76e build, candidate carries the source diff.
vb = json.loads((ROOT / "identity" / "version-base.json").read_text())
vc = json.loads((ROOT / "identity" / "version-cand.json").read_text())
check(vb["git"] == {"dirty": False, "sha": "f222a76eeca49e3c49e1a25c5ba5ee250817801e"}, "base identity")
check(vc["git"]["sha"] == "f222a76eeca49e3c49e1a25c5ba5ee250817801e", "cand base sha")
check(vc["source_sha256"] != vb["source_sha256"], "cand source digest differs from base")
for name in ("build-base.log", "build-cand.log", "xsa-base.sha256", "xsa-cand.sha256",
             "bundle-base.sha256", "bundle-cand.sha256", "source-diff.patch"):
    check((ROOT / "identity" / name).is_file() and (ROOT / "identity" / name).stat().st_size > 0, f"identity/{name}")

# Ordinary default pins: byte identity, exact columns/plan/ranges/trailer.
for fam in ("100m", "1g", "10g"):
    p = m["pins"][fam]
    check(p["base_exact"] and p["cand_exact"], f"{fam} pin")
    check(p["columns_identical"], f"{fam} columns")
    check(p["plan_identical"] and p["ranges_identical"] and p["trailer_identical"], f"{fam} plan/ranges/trailer")
    for side in ("base", "cand"):
        a = m["default_arms"][fam][side]
        check(a["rc"] == "rc=0", f"{fam} {side} rc")
        check(a.get("cmp_rc") == 0, f"{fam} {side} cmp_rc")
    pb = m["default_arms"][fam]["base"]["prep"]["raw_to_prepared_s"]
    pc = m["default_arms"][fam]["cand"]["prep"]["raw_to_prepared_s"]
    check(ratio(pc, pb) <= 0.85, f"{fam} prep reduction {pc}/{pb}")
    m["pins"][fam]["prep_ratio"] = round(ratio(pc, pb), 4)
    m["pins"][fam]["prep_saved_s"] = round(pb - pc, 3)

# Prep stage benches: exact columns, lower wall, higher occupancy on the
# parallelised stages; the byte parse stage is deliberately unchanged.
sc = ROOT / "logs" / "stage10g"
flat_b = (sc / "base.flat.sha256").read_text()
flat_c = (sc / "cand.flat.sha256").read_text()
check(flat_b == flat_c and "lift-inverse" in flat_c and "vocab" in flat_c, "10g stage columns identical")
for name, lim in (("idparse", 0.75), ("vocab", 0.80), ("lift", 0.80)):
    b = m["stage10g"][name]["base"]["time"]
    c = m["stage10g"][name]["cand"]["time"]
    check(ratio(c["wall_s"], b["wall_s"]) <= lim, f"10g {name} wall ratio {c['wall_s']}/{b['wall_s']}")
    check(c.get("avg_cores", 0) > b.get("avg_cores", 0), f"10g {name} occupancy")
    m["stage10g"][name]["wall_ratio"] = round(ratio(c["wall_s"], b["wall_s"]), 4)
# Lift geometry: balanced single wave (32 ranges) replaces the 67-range/3-wave
# layout whose last wave expanded 3 ranges on 3 lanes; counters stay exact.
lb = m["stage10g"]["lift"]["base"]["PFP_LIFT_TIME"][-1]
lc = m["stage10g"]["lift"]["cand"]["PFP_LIFT_TIME"][-1]
lbb = m["stage10g"]["lift"]["base"]["PFP_LIFT"][-1]
lbc = m["stage10g"]["lift"]["cand"]["PFP_LIFT"][-1]
check(lb["waves"] == "3" and lc["waves"] == "1", "lift waves 3->1")
check(lb["ranges"] == "67" and lc["ranges"] == "32", "lift ranges 67->32")
check(lb["expand_lanes_max"] == "32" and lc["expand_lanes_max"] == "32", "lift expand lanes")
for k in ("counted", "routed", "ordered", "ranks", "lower", "upper", "words", "shared_groups", "slots", "posting_bytes"):
    check(lbb[k] == lbc[k], f"lift counter {k}")
check(lb["total"] and float(lc["total"]) < float(lb["total"]), "lift total time reduced")
check(float(lb["extent"]) == float(lc["extent"]), "lift extent")
m["stage10g"]["lift"]["internal_ratio"] = round(float(lc["total"]) / float(lb["total"]), 4)
check(float(lc["route"]) < float(lb["route"]), "lift route reduced")
m["stage10g"]["lift"]["route_ratio"] = round(float(lc["route"]) / float(lb["route"]), 4)
m["stage10g"]["lift"]["expand_ratio"] = round(float(lc["expand"]) / float(lb["expand"]), 4)

sc1 = ROOT / "logs" / "stage1g"
check((sc1 / "base.flat.sha256").read_text() == (sc1 / "cand.flat.sha256").read_text(), "1g stage columns identical")
for name, lim in (("idparse", 0.75), ("vocab", 0.90)):
    b = m["stage1g"][name]["base"]["time"]
    c = m["stage1g"][name]["cand"]["time"]
    check(ratio(c["wall_s"], b["wall_s"]) <= lim, f"1g {name} wall ratio")

# Tests: prep unit/protocol gates, default fast stack guard and the same five
# pre-existing cargo baseline failures as merged main.
t = ROOT / "logs" / "tests"
check("DEFAULT_FAST_STACK_GUARD_PASS" in (t / "default_fast_stack_guard.log").read_text(), "guard")
for name, needle in (("pfp_lift", "PASS"), ("pfp_parse", "PASS"), ("pfp_vocab_buckets", "passed"),
                     ("pfp_hash_split", "PASS"), ("pfp_rows", "PASS"), ("pfp_row_funnel", "PASS"),
                     ("raw_rank_view64_scatter", "PASS"), ("raw_rank_view64_test", "PASS"),
                     ("pfp_direct_summary_seam", "PASS"), ("build_pfp", "passed"),
                     ("build_pfp_resume", "recursive resume")):
    txt = (t / f"{name}.log").read_text(errors="replace")
    check(needle in txt, f"test {name}")
cargo = (t / "cargo-test.log").read_text(errors="replace")
check("145 passed; 5 failed; 2 ignored" in cargo, "cargo baseline result")
ot = json.loads((ROOT / "metrics" / "metrics.json").read_text())
BASELINE_FAIL = {"chain::tests::finish_as_gb_parses_and_defaults",
                 "build_pfp::forward::tests::forward_dense_starts_giant_and_end",
                 "chain::tests::skip_fit_check_is_the_flag_and_allow_infeasible_is_a_silent_alias",
                 "chain::tests::wit_ram_over_the_memory_cap_is_refused",
                 "qlite::consult_tests::document_exclusion_is_row_bit_5_independent_of_position_bit_2"}
import re
failed = set(re.findall(r"^test (\S+) \.\.\. FAILED", cargo, re.M))
check(failed == BASELINE_FAIL, f"cargo failures identical: {failed ^ BASELINE_FAIL}")

# W109 100 GB prep ledger projection (no 100 GB run): component accounting.
W109 = {"parse_columns": 391.574, "id_lift_inverse": 364.261, "vocab": 518.304, "post_vocab_finalize": 105.485}
base_prep = sum(W109.values())
# parse: overlap the ~95 s raw digest with the ~297 s parse child.
parse_proj = W109["parse_columns"] - 95.0
# rank: id-parse packed decode 24.6->1.6 s, lift 293.0 * 0.485 = 142 s, drop
# the duplicate composite inverse digest (~12 s).
lift_base = 293.005
rank_proj = W109["id_lift_inverse"] - 23.0 - lift_base * (1 - m["stage10g"]["lift"]["internal_ratio"]) - 12.0
# vocab: parallel Phase A saves ~63 s; one fdatasync moved to the coordinator
# and overlapped with the vocab digest (save the sync share, 40-85 s).
vocab_child_proj = W109["vocab"] - 63.0 - 40.0
vocab_child_conservative = W109["vocab"] - 63.0 - 85.0
finalize_proj = max(W109["post_vocab_finalize"], 105.0)
prep_hi = parse_proj + rank_proj + vocab_child_proj + finalize_proj
prep_lo = parse_proj + rank_proj + vocab_child_conservative + finalize_proj
proj = {"w109_prep_s": round(base_prep, 3), "candidate_prep_s": [round(prep_lo, 1), round(prep_hi, 1)],
        "prep_ratio": [round(prep_lo / base_prep, 3), round(prep_hi / base_prep, 3)],
        "prep_saved_s": [round(base_prep - prep_hi, 1), round(base_prep - prep_lo, 1)],
        "w111_full_100g_proj_s": [7700, 7750],
        "full_100g_proj_s": [round(7700 - (base_prep - prep_lo)), round(7750 - (base_prep - prep_hi))],
        "one_day_budget_s": 6606, "one_day_claimed": False}
proj["gap_to_one_day_s"] = [proj["full_100g_proj_s"][0] - 6606, proj["full_100g_proj_s"][1] - 6606]
check(0.65 <= proj["prep_ratio"][0] <= proj["prep_ratio"][1] <= 0.80, "prep projection range")
m["projection_100g"] = proj
(ROOT / "metrics" / "metrics.json").write_text(json.dumps(m, indent=2, sort_keys=True) + "\n")

if fail:
    raise SystemExit("W112_VERIFY_FAIL: " + "; ".join(fail))
print("W112_VERIFY_PASS pins=3 columns/plan/ranges/trailer identical prep_ratio=" +
      f"100m={m['pins']['100m']['prep_ratio']} 1g={m['pins']['1g']['prep_ratio']} 10g={m['pins']['10g']['prep_ratio']} " +
      f"stage10g idparse={m['stage10g']['idparse']['wall_ratio']} vocab={m['stage10g']['vocab']['wall_ratio']} lift={m['stage10g']['lift']['wall_ratio']} " +
      f"lift_internal={m['stage10g']['lift']['internal_ratio']} route={m['stage10g']['lift']['route_ratio']} " +
      f"proj_prep={proj['candidate_prep_s']}s ({proj['prep_ratio']}) full={proj['full_100g_proj_s']}s gap={proj['gap_to_one_day_s']}s one_day=NOT_CLAIMED")
