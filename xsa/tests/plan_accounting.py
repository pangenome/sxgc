#!/usr/bin/env python3
"""Plan-only phase accounting: `--range-native-plan` must build one Engine/View/Route,
write only the plan, stay silent under --range-native-quiet, and report exact
View/Route/planner/boundary phase counters.

Usage: plan_accounting.py XSA [--raw RAW --map MAP --columns DIR]
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess as sp
import tempfile

DEFAULT_INPUTS = "/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs"
DEFAULT_COLUMNS = "/tmp/range-summary-100m/columns"
DEFAULT_RAW = Path(DEFAULT_INPUTS) / "raw"
DEFAULT_MAP = Path(DEFAULT_INPUTS) / "map"
DEFAULT_COLUMNS_PATH = Path(DEFAULT_COLUMNS)
# Exact plan bytes for the default 100 MB fixture at the fixed test geometry.
PLAN_SHA_100M = "84dab417549563c19de0e092610574844dfdb29040c5bfdeb778d8c8a28931a2"


def fields(line):
    return dict(tok.split("=", 1) for tok in line.split()[1:])


def one(log, prefix):
    line, = [s for s in log.splitlines() if s.startswith(prefix + " ")]
    return fields(line)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("xsa", type=Path)
    ap.add_argument("--raw", type=Path, default=DEFAULT_RAW)
    ap.add_argument("--map", dest="docs_map", type=Path, default=DEFAULT_MAP)
    ap.add_argument("--columns", type=Path, default=DEFAULT_COLUMNS_PATH)
    ap.add_argument("--timeout", type=int, default=300)
    a = ap.parse_args()
    xsa = a.xsa.resolve()
    with tempfile.TemporaryDirectory(prefix="xsa-plan-accounting-") as tmp:
        work = Path(tmp)
        cmd = [str(xsa), "build", "--pfp", str(a.raw), "--docs-map", str(a.docs_map),
               "--range-native-internal", str(a.columns),
               "--range-native-work", str(work), "--range-native-fragments",
               "--range-native-groups", "16", "--range-native-workers", "16",
               "--range-native-expand-lanes", "16",
               "--range-native-target", "1048576",
               "--range-native-grant", str(1 << 30),
               "--range-native-cap", str(1 << 30),
               "--range-native-plan", "--range-native-quiet"]
        p = sp.run(cmd, capture_output=True, text=True, timeout=a.timeout)
        assert p.returncode == 0, p.stderr[-8000:]
        assert p.stdout == "" and p.stderr == "", (p.stdout[-2000:], p.stderr[-2000:])
        base = work / "range-fragment"
        plan = base / "range-plan.txt"
        assert plan.is_file() and plan.stat().st_size > 0, plan
        assert not list(base.rglob("rows.*")) and not list(base.rglob("sideband.*"))
        assert not list(base.rglob("*.transport")) and not list(base.rglob("*.runs"))
        assert not (base / "index").exists()
        stages = (base / "logs" / "stages.stderr").read_text()
        assert stages.count("RANGE_FRAG_ROUTE_BUILD builds=1") == 1
        view = one(stages, "PFP_VIEW_PHASES")
        for k in ("vocab_open_s", "columns_open_s", "census_s", "scatter_s",
                  "aligned_open_s", "plcp_s", "rmq_s", "total_s", "scratch_peak_bytes",
                  "rchar", "wchar", "minflt", "majflt", "pss_anon_kib", "pss_file_kib"):
            assert k in view, (k, view)
        scratch = one(stages, "PFP_VIEW_SCRATCH")
        for k in ("scratch_bytes", "peak_bytes", "ordinal_bytes", "starts_bytes",
                  "position_bytes", "psi_bytes", "heads_bytes", "stride_bytes",
                  "aligned_bytes", "rmq_bytes", "input_parse_bytes", "input_vocab_bytes"):
            assert k in scratch, (k, scratch)
        assert int(view["scratch_bytes"]) == int(scratch["scratch_bytes"])
        assert int(view["scratch_peak_bytes"]) == int(scratch["peak_bytes"])
        assert int(scratch["peak_bytes"]) >= int(scratch["scratch_bytes"])
        phases = sum(float(view[k]) for k in ("vocab_open_s", "columns_open_s", "census_s",
                                              "scatter_s", "aligned_open_s", "plcp_s",
                                              "rmq_s"))
        assert 0.0 <= float(view["scatter_s"]) <= float(view["total_s"]), view
        assert phases <= float(view["total_s"]) + 1e-3, (phases, view["total_s"])
        radix = one(stages, "PFP_RADIX_PHASES")
        assert radix["final_bands"] == one(stages, "PFP_RADIX")["ranges"]
        assert radix["max_depth"] == one(stages, "PFP_RADIX")["w"]
        assert radix["refined_offsets"] == one(stages, "PFP_RADIX")["refined_offsets"]
        route = one(stages, "RANGE_FRAG_ROUTE_PHASES")
        for k in ("view_s", "route_s", "root_census_s", "root_plan_s", "root_encode_s",
                  "refine_s", "refine_decode_s", "refine_encode_s", "planner_s",
                  "prepare_s", "engine_s", "refine_parents", "refine_splits",
                  "refine_write_offsets", "final_bands", "max_depth",
                  "refined_offsets", "posting_extent", "posting_peak", "workers",
                  "grant", "rchar", "wchar", "pss_anon_kib", "pss_file_kib"):
            assert k in route, (k, route)
        assert int(route["workers"]) == 16 and int(route["grant"]) == 1 << 30
        assert abs(float(route["view_s"]) + float(route["route_s"]) +
                   float(route["prepare_s"]) - float(route["engine_s"])) < 1e-3, route
        assert float(route["engine_s"]) <= float(route["route_wall_s"]) + 1e-3, route
        assert float(route["refine_s"]) >= 0 and float(route["refine_decode_s"]) >= 0
        assert int(route["final_bands"]) > 0 and int(route["root_offsets"]) > 0
        assert int(route["refine_splits"]) >= 0 and int(route["refine_write_offsets"]) >= 0
        plan_fields = one(stages, "RANGE_FRAG_PLAN")
        phases = one(stages, "RANGE_FRAG_PLAN_PHASES")
        assert plan_fields["jobs"] == phases["jobs"] and plan_fields["ranges"] == phases["ranges"]
        assert int(phases["ranges"]) == 16 and float(phases["plan_s"]) >= 0
        assert int(phases["edge_peeks"]) == 15, phases
        assert int(phases["parallel_workers"]) == 15, phases
        assert int(phases["parallel_probes"]) == 15, phases
        assert 1 <= int(phases["max_in_flight"]) <= int(phases["parallel_workers"]), phases
        plan_sha = hashlib.sha256(plan.read_bytes()).hexdigest()
        if a.raw == DEFAULT_RAW and a.docs_map == DEFAULT_MAP and a.columns == DEFAULT_COLUMNS_PATH:
            assert plan_sha == PLAN_SHA_100M, (plan_sha, PLAN_SHA_100M)
        assert "RANGE_FRAG_SESSION_PHASES" in stages
        print(json.dumps({"plan_only": "pass", "jobs": int(plan_fields["jobs"]),
                          "ranges": int(plan_fields["ranges"]),
                          "final_bands": int(route["final_bands"]),
                          "max_depth": int(route["max_depth"]),
                          "plan_sha256": plan_sha,
                          "parallel_workers": int(phases["parallel_workers"]),
                          "parallel_probes": int(phases["parallel_probes"]),
                          "max_in_flight": int(phases["max_in_flight"])}))


if __name__ == "__main__":
    main()
