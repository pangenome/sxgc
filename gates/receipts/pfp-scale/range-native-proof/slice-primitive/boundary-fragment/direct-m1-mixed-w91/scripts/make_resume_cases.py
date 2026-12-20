#!/usr/bin/env python3
"""Build cross-session resume and direct-m1 refusal cases from a completed arm.

The mixed retained/oversize default shape keeps the ordered m1 stream open
across the Wires and Run stages of one helper session.  These copies exercise
what a fresh helper session sees:

  adopt       complete direct state (fragments + partial + directory stage +
              checkpoint), journal stripped back to the Wires record and index
              removed; the Run stage adopts the checkpoint and assembly
              re-verifies it.
  incomplete  retained direct fragments + stage files present, the deferred
              oversize range's artifacts and the checkpoint removed; the Run
              stage rebuilds every range in lexical order on a fresh ordered
              stream.
  refuse-*    complete direct state with one checkpoint/directory/partial byte
              mutated; assembly must refuse by name.
"""
import argparse
import json
import shutil
import struct
from pathlib import Path


def ckpt_fields(path):
    b = Path(path).read_bytes()
    assert len(b) == 96 and b[:8] == b"XSAM1DR1", (path, len(b), b[:8])
    vals = struct.unpack_from("<11Q", b, 8)
    return {"version": vals[0], "range_count": vals[1], "runs_total": vals[2],
            "block_count": vals[3], "payload_bytes": vals[4],
            "directory_bytes": vals[5], "direct_blocks": vals[6],
            "seam_blocks": vals[7], "m1_crc": vals[8], "directory_fnv": vals[9],
            "checksum": vals[10]}


def rewrite_paths(obj, old_root, new_root):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "path" and isinstance(v, str) and v.startswith(old_root):
                obj[k] = new_root + v[len(old_root):]
            else:
                rewrite_paths(v, old_root, new_root)
    elif isinstance(obj, list):
        for v in obj:
            rewrite_paths(v, old_root, new_root)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", type=Path, required=True)
    ap.add_argument("--dst", type=Path, required=True)
    ap.add_argument("--mode", choices=["adopt", "incomplete", "refuse-ckpt",
                                       "refuse-dir", "refuse-partial"],
                    required=True)
    ap.add_argument("--drop-range", type=int, action="append", default=[])
    a = ap.parse_args()
    src = a.src.resolve()
    dst = a.dst.resolve()
    if dst.exists():
        shutil.rmtree(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dst)
    base = dst / "range-fragment"
    ckpt = base / "state" / "m1-direct.ckpt"
    dir_stage = base / "state" / "m1-direct.dir"
    index = base / "index"
    partial = base / "index.tmp-range-fragment.partial"
    c = ckpt_fields(ckpt) if ckpt.is_file() else None
    payload_bytes = c["payload_bytes"] if c else 0
    # The completed container starts with the 64 B header reserve, the 2336 B
    # canonical m1 member header and the contiguous m1 payload; that frontier
    # is exactly the streaming partial assembly reopens.
    if index.is_file():
        want = 64 + 2336 + payload_bytes
        with open(index, "rb") as f:
            frontier = f.read(want)
        assert len(frontier) == want, (index, len(frontier), want)
        partial.write_bytes(frontier)
    # Strip the journal back to the post-Wires record: plan + ranges + wires +
    # identity.  Groups, trailer and index are re-derived on resume.
    jpath = base / "journal.json"
    j = json.loads(jpath.read_text())
    for k in ("groups", "index", "trailer"):
        j.pop(k, None)
    j["state"] = "wires"
    rewrite_paths(j, str(src / "range-fragment"), str(base))
    jpath.write_text(json.dumps(j, indent=2) + "\n")
    (base / "groups.ndjson").unlink()
    index.unlink()
    shutil.rmtree(base / "logs", ignore_errors=True)
    (base / "logs").mkdir()
    if a.mode == "incomplete":
        assert a.drop_range, "incomplete case needs --drop-range"
        for g in a.drop_range:
            (base / "fragments" / f"frag.{g}").unlink()
            shutil.rmtree(base / "full" / f"range.{g}", ignore_errors=True)
        ckpt.unlink()
    elif a.mode == "refuse-ckpt":
        b = bytearray(ckpt.read_bytes())
        b[16] ^= 0x01
        ckpt.write_bytes(b)
    elif a.mode == "refuse-dir":
        b = dir_stage.read_bytes()
        dir_stage.write_bytes(b[:-1])
    elif a.mode == "refuse-partial":
        b = partial.read_bytes()
        partial.write_bytes(b[:-1])
    info = {"src": str(src), "dst": str(dst), "mode": a.mode,
            "drop_ranges": a.drop_range, "ckpt": c,
            "partial_bytes": partial.stat().st_size if partial.is_file() else 0,
            "dir_stage_bytes": dir_stage.stat().st_size if dir_stage.is_file() else 0}
    (dst / "resume-case.json").write_text(json.dumps(info, indent=2) + "\n")
    print(json.dumps(info))


if __name__ == "__main__":
    main()
