#!/usr/bin/env python3
"""Read-only measurement of the accepted W76 100 GB default arm disk components.

W83 updates the W53 Pile disk ledger to the accepted W76 ordinary-default full
100 GB arm (main 69887343, merged W60/W70/W72/W73/W74/W75).  This script reads
only file sizes and the small v3 fragment headers / 56-byte block records /
container member directory; it never writes, deletes or hashes the large
accepted artifacts.  If the accepted arm is not present it exits 2 and invents
nothing.

Fragment v3 (W70) stores m11 tails (8 B), m12 run-start rows (8 B) and m13
final-format (cum, run, stride) entries (24 B) plus a fixed 6,144 B per-fragment
m13 staging directory; the header is 2,312 B (8 B magic + 288 u64).  The
script verifies every fragment payload byte-for-byte against those formulas.
"""
import argparse
import glob
import json
import os
import struct
import sys

FRAG_HEADER_BYTES = 2312          # packed v3 FragHeader: 8 magic + 288 u64
FRAG_BLOCK_RECORD_BYTES = 56      # packed BlockFragDisk: 7 u64
M11_BYTES = 8                     # final-format tail value
M12_BYTES = 8                     # final-format run-start row value
M13_BYTES = 24                    # final-format (cum, run, stride)
M13_STAGE_DIR_BYTES = 6144        # 3 * 256 * 8 per fragment
FRAG_HDR_VERSION = 0
FRAG_HDR_BLOCK_COUNT = 25
FRAG_HDR_M11_COUNT = 26
FRAG_HDR_M12_COUNT = 27
FRAG_HDR_M13_COUNT = 28
FRAG_HDR_HEADER_BYTES = 29
FRAG_HDR_PAYLOAD_BYTES = 30

MEMBER_FMT = "<IIQQQI"
MEMBER_BYTES = 40


def die(msg):
    print("measure_w76_components: " + msg, file=sys.stderr)
    sys.exit(2)


def stat_size(path):
    try:
        return os.path.getsize(path)
    except OSError as e:
        die("stat %s: %s" % (path, e))


def dir_files_sum(d):
    return sum(stat_size(p) for p in glob.glob(os.path.join(d, "*"))
               if os.path.isfile(p))


def tree_files_sum(d):
    total = 0
    for root, _dirs, files in os.walk(d):
        for name in files:
            total += stat_size(os.path.join(root, name))
    return total


def read_fragment_components(frag_dir):
    files = sorted(glob.glob(os.path.join(frag_dir, "frag.*")),
                   key=lambda p: int(p.rsplit(".", 1)[1]))
    if not files:
        die("no fragments under " + frag_dir)
    tot = {
        "fragments": 0,
        "fragment_headers": 0,
        "block_records": 0,
        "block_heads": 0,
        "block_lengths": 0,
        "m11_records": 0,
        "m12_records": 0,
        "m13_records": 0,
        "m13_stage_dir": 0,
    }
    counts = {"fragments": len(files), "blocks": 0, "m11": 0, "m12": 0, "m13": 0}
    versions = set()
    band_runs = []
    run_cursor = 0
    run_contiguous = True
    for path in files:
        sz = stat_size(path)
        with open(path, "rb") as f:
            hdr = f.read(FRAG_HEADER_BYTES)
            if hdr[:8] != b"XSBFRG01" or len(hdr) != FRAG_HEADER_BYTES:
                die("bad fragment header " + path)
            vals = struct.unpack("<288Q", hdr[8:])
            versions.add(vals[FRAG_HDR_VERSION])
            if vals[FRAG_HDR_VERSION] != 3:
                die("unexpected fragment version %d in %s" % (vals[FRAG_HDR_VERSION], path))
            run_base = vals[5]
            runs_closed = vals[6]
            if run_base != run_cursor:
                run_contiguous = False
            run_cursor += runs_closed
            band_runs.append(runs_closed)
            block_count = vals[FRAG_HDR_BLOCK_COUNT]
            m11_count = vals[FRAG_HDR_M11_COUNT]
            m12_count = vals[FRAG_HDR_M12_COUNT]
            m13_count = vals[FRAG_HDR_M13_COUNT]
            header_bytes = vals[FRAG_HDR_HEADER_BYTES]
            payload_bytes = vals[FRAG_HDR_PAYLOAD_BYTES]
            if header_bytes != FRAG_HEADER_BYTES:
                die("fragment header_bytes disagreement " + path)
            if payload_bytes != sz - FRAG_HEADER_BYTES:
                die("fragment payload disagreement " + path)
            brec = f.read(block_count * FRAG_BLOCK_RECORD_BYTES)
        heads = lengths = 0
        for i in range(block_count):
            (block_index, first_run, run_count, heads_nbits, lengths_nbits,
             heads_bytes, lengths_bytes) = struct.unpack_from(
                 "<7Q", brec, i * FRAG_BLOCK_RECORD_BYTES)
            if heads_bytes != (heads_nbits + 7) // 8:
                die("heads byte/bit disagreement " + path)
            if lengths_bytes != (lengths_nbits + 7) // 8:
                die("lengths byte/bit disagreement " + path)
            heads += heads_bytes
            lengths += lengths_bytes
        payload = (block_count * FRAG_BLOCK_RECORD_BYTES + heads + lengths +
                   m11_count * M11_BYTES + m12_count * M12_BYTES +
                   M13_STAGE_DIR_BYTES + m13_count * M13_BYTES)
        if payload != payload_bytes:
            die("fragment v3 component sum disagreement %s (%d != %d)" %
                (path, payload, payload_bytes))
        tot["fragments"] += sz
        tot["fragment_headers"] += FRAG_HEADER_BYTES
        tot["block_records"] += block_count * FRAG_BLOCK_RECORD_BYTES
        tot["block_heads"] += heads
        tot["block_lengths"] += lengths
        tot["m11_records"] += m11_count * M11_BYTES
        tot["m12_records"] += m12_count * M12_BYTES
        tot["m13_records"] += m13_count * M13_BYTES
        tot["m13_stage_dir"] += M13_STAGE_DIR_BYTES
        counts["blocks"] += block_count
        counts["m11"] += m11_count
        counts["m12"] += m12_count
        counts["m13"] += m13_count
    tot["counts"] = counts
    tot["versions"] = sorted(versions)
    tot["band_run_counts"] = band_runs
    tot["run_base_contiguous"] = run_contiguous
    tot["runs_total"] = run_cursor
    return tot


def read_container_members(path):
    sz = stat_size(path)
    with open(path, "rb") as f:
        h = f.read(64)
        if h[:4] != b"SXI2":
            die("unexpected container magic " + path)
        n, k, r = struct.unpack_from("<3Q", h, 8)
        count, hdrsz = struct.unpack_from("<2I", h, 32)
        length, flags = struct.unpack_from("<2Q", h, 40)
        if length != sz:
            die("container length mismatch")
        dir_off = length - MEMBER_BYTES * count
        f.seek(dir_off)
        d = f.read(MEMBER_BYTES * count)
    members = []
    for i in range(count):
        mid, codec, off, bytes_, cnt, crc = struct.unpack_from(MEMBER_FMT, d, i * MEMBER_BYTES)
        members.append({
            "id": mid, "codec": codec, "offset": off, "bytes": bytes_,
            "count": cnt, "crc": crc,
        })
    return {
        "path": path, "file_bytes": sz, "n": n, "k": k, "r": r,
        "container_version": struct.unpack_from("<I", h, 4)[0],
        "member_count": count, "header_bytes": 64, "directory_bytes": MEMBER_BYTES * count,
        "trailing_bytes": sz - sum(m["bytes"] for m in members),
        "members": members,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm", default="/mnt/nvme1n1/erikg/w76/100g-default")
    ap.add_argument("--raw", default="/mnt/nvme2n1/erikg/pile-head100.txt")
    ap.add_argument("--map", default="/mnt/nvme2n1/erikg/pilemap100")
    ap.add_argument("--columns",
                    default="/mnt/nvme1n1/erikg/w76/100g-default/scratch/"
                            ".xsa-pfp-9664dd677c7f5b31/columns")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    work = None
    for cand in (os.path.join(a.arm, "work", "range-fragment"),
                 os.path.join(a.arm, "scratch", ".xsa-pfp-9664dd677c7f5b31",
                              "range-fragment-work", "range-fragment")):
        if os.path.isdir(cand):
            work = cand
            break
    out_index = os.path.join(a.arm, "out", "index")
    if work is None or not os.path.isfile(out_index):
        die("accepted W76 arm/out not present: " + a.arm)

    fragments = read_fragment_components(os.path.join(work, "fragments"))

    full_dirs = sorted(glob.glob(os.path.join(work, "full", "range.*")))
    full = {"chi": 0, "tail": 0, "chi_carry": 0, "writer_carry": 0, "logs": 0}
    for d in full_dirs:
        for name, key in (("chi", "chi"), ("tail", "tail"),
                          ("chi-carry", "chi_carry"),
                          ("writer-carry", "writer_carry")):
            p = os.path.join(d, name)
            if os.path.isfile(p):
                full[key] += stat_size(p)
        for p in glob.glob(os.path.join(d, "*.stderr")) + glob.glob(os.path.join(d, "*.stdout")):
            if os.path.isfile(p):
                full["logs"] += stat_size(p)

    carries = {"compact": 0, "full": 0}
    for p in glob.glob(os.path.join(work, "carries", "*")):
        if not os.path.isfile(p):
            continue
        if os.path.basename(p).startswith("full."):
            carries["full"] += stat_size(p)
        else:
            carries["compact"] += stat_size(p)

    work_total = tree_files_sum(work)
    root_files = sum(
        stat_size(p) for p in glob.glob(os.path.join(work, "*"))
        if os.path.isfile(p) and os.path.basename(p) != "trailer")
    parts = {
        "full": full["chi"] + full["tail"] + full["chi_carry"] + full["writer_carry"] + full["logs"],
        "fragments": fragments["fragments"],
        "wires": dir_files_sum(os.path.join(work, "wires")),
        "carries": carries["compact"] + carries["full"],
        "trailer": stat_size(os.path.join(work, "trailer")),
        "logs": dir_files_sum(os.path.join(work, "logs")),
        "state": dir_files_sum(os.path.join(work, "state")),
        "root_files": root_files,
    }
    rest = work_total - sum(parts.values())
    if rest != 0:
        die("work component sum mismatch rest=%d" % rest)

    inputs = {
        "raw": stat_size(a.raw),
        "map_dir": dir_files_sum(a.map),
        "map_files": {os.path.basename(p): stat_size(p) for p in sorted(glob.glob(os.path.join(a.map, "*"))) if os.path.isfile(p)},
        "columns_dir": dir_files_sum(a.columns),
        "columns_files": {os.path.basename(p): stat_size(p) for p in sorted(glob.glob(os.path.join(a.columns, "*"))) if os.path.isfile(p)},
    }

    container = read_container_members(out_index)
    result = {
        "arm": a.arm,
        "work_dir": work,
        "inputs": inputs,
        "work": {
            "total": work_total,
            "parts": parts,
            "full": full,
            "carries": carries,
            "root_files_detail": {
                "groups.ndjson": stat_size(os.path.join(work, "groups.ndjson")),
                "journal.json": stat_size(os.path.join(work, "journal.json")),
                "range-plan.txt": stat_size(os.path.join(work, "range-plan.txt")),
                "ranges.txt": stat_size(os.path.join(work, "ranges.txt")),
            },
        },
        "fragments": fragments,
        "container": container,
    }
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w") as f:
        json.dump(result, f, indent=1, sort_keys=True)
        f.write("\n")
    print("W76_COMPONENTS_MEASURED work_total=%d parts_ok=1 fragments=%d "
          "fragment_versions=%s container_bytes=%d"
          % (work_total, fragments["fragments"], fragments["versions"],
             container["file_bytes"]))
    print("inputs raw=%d map=%d columns=%d"
          % (inputs["raw"], inputs["map_dir"], inputs["columns_dir"]))
    print("fragments blocks=%d m11=%d m12=%d m13=%d m13_stage_dir=%d"
          % (fragments["counts"]["blocks"], fragments["counts"]["m11"],
             fragments["counts"]["m12"], fragments["counts"]["m13"],
             fragments["m13_stage_dir"]))


if __name__ == "__main__":
    main()
