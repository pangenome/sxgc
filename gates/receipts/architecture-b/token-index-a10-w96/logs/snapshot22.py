#!/usr/bin/env python3
import json, sys
from pathlib import Path
A3_T1_MANIFEST = Path("/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/tokenizer_sidecar_a3/manifest.json")
A10_T1_MANIFEST = Path("/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/tokenizer_sidecar_a10/manifest.json")
A3_T2_MANIFEST = Path("/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/tier2_a3_reference/manifest.json")
A10_T2_MANIFEST = Path("/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/tier2_a10_reference/manifest.json")
CANONICAL_VECTORS = Path("/home/erikg/emender/docs/paper/architecture_b/canonical_oracle_vectors_v1.json")
QUERY_EVAL_REPORT = Path("/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/tier2_query_eval/tier2_query_eval_report.json")
A10_ORACLE_JSONL = Path("/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/tier2_query_eval/a10_pattern_oracle.jsonl")
TOKENIZER_JSON = Path("/mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer.json")
HERE = Path("/home/erikg/worktrees/sxgc/pi-worktree-33e25906-3228-4ac7-a68a-65f3410cfcb8-s0-0")
A3_FRAMING_PROBE = HERE / "gates/receipts/architecture-b/a3_framing_probe_v1.json"
A10_DEPTH_SAMPLE = HERE / "gates/receipts/architecture-b/a10_depth_sample_v1.json"

def snapshot_paths():
    paths = [A3_T1_MANIFEST, A10_T1_MANIFEST, A3_T2_MANIFEST, A10_T2_MANIFEST,
             CANONICAL_VECTORS, QUERY_EVAL_REPORT, A10_ORACLE_JSONL, TOKENIZER_JSON,
             A3_FRAMING_PROBE, A10_DEPTH_SAMPLE]
    for mp in (A3_T2_MANIFEST, A10_T2_MANIFEST):
        m = json.loads(mp.read_text())
        for rec in m.get("files", {}).values():
            if isinstance(rec, dict) and "path" in rec:
                paths.append(Path(rec["path"]))
        for shard in m.get("shards", []):
            for rec in shard.get("files", {}).values():
                if isinstance(rec, dict) and "path" in rec:
                    paths.append(Path(rec["path"]))
    seen, out = set(), []
    for p in paths:
        if str(p) not in seen and p.exists():
            seen.add(str(p)); out.append(p)
    return out

def snap(paths):
    d = {}
    for p in paths:
        st = p.stat()
        d[str(p)] = {"size": st.st_size, "mtime_ns": st.st_mtime_ns}
    return d

mode = sys.argv[1]
out = Path(sys.argv[2])
paths = snapshot_paths()
if len(paths) != 22:
    raise SystemExit(f"expected 22 paths, got {len(paths)}: {[str(p) for p in paths]}")
out.write_text(json.dumps({"checked_paths": len(paths), "snapshot": snap(paths)}, indent=1) + "\n")
print("snapshot", mode, "paths", len(paths), "->", out)
