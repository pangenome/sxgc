#!/usr/bin/env python3
"""Read-only measurement of the accepted W47 100 GB arm disk components.

The W47 receipt records most totals, but the fragment header composition and
the canonical member table are not in its README.  This script reads only
small headers/stat sizes from the accepted arm and emits exact bytes for:

  * immutable inputs (raw, map directory, columns directory)
  * retained work/range-fragment components
  * fragment composition (m1 block records/head bits/length bits, m11, m12,
    m13, fragment headers)
  * canonical container member sizes and offsets

It never writes to, deletes, or hashes the large accepted artifacts.  If the
arm is not present the script exits 2 with a message and does not invent data.
"""
import argparse
import glob
import json
import os
import struct
import sys

FRAG_HEADER_BYTES = 2304          # packed FragHeader: 8 magic + 287 u64
FRAG_BLOCK_RECORD_BYTES = 56      # packed BlockFragDisk: 7 u64
FRAG_HDR_BLOCK_COUNT = 24
FRAG_HDR_M11_COUNT = 25
FRAG_HDR_M12_COUNT = 26
FRAG_HDR_M13_COUNT = 27
FRAG_HDR_HEADER_BYTES = 28
FRAG_HDR_PAYLOAD_BYTES = 29

MEMBER_FMT = "<IIQQQI"
MEMBER_BYTES = 40


def die(msg):
    print("measure_w47_components: " + msg, file=sys.stderr)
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
    }
    counts = {"fragments": len(files), "blocks": 0, "m11": 0, "m12": 0, "m13": 0}
    with open(files[0], "rb") as f0:
        hdr = f0.read(FRAG_HEADER_BYTES)
    if hdr[:8] != b"XSBFRG01":
        die("unexpected fragment magic in " + files[0])
    for path in files:
        sz = stat_size(path)
        with open(path, "rb") as f:
            hdr = f.read(FRAG_HEADER_BYTES)
            if hdr[:8] != b"XSBFRG01" or len(hdr) != FRAG_HEADER_BYTES:
                die("bad fragment header " + path)
            vals = struct.unpack("<287Q", hdr[8:])
            block_count = vals[FRAG_HDR_BLOCK_COUNT]
            m11_count = vals[FRAG_HDR_M11_COUNT]
            m12_count = vals[FRAG_HDR_M12_COUNT]
            m13_count = vals[FRAG_HDR_M13_COUNT]
            header_bytes = vals[FRAG_HDR_HEADER_BYTES]
            payload_bytes = vals[FRAG_HDR_PAYLOAD_BYTES]
            if header_bytes != FRAG_HEADER_BYTES or payload_bytes != sz - FRAG_HEADER_BYTES:
                die("fragment length disagreement " + path)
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
        blocks_disk = block_count * FRAG_BLOCK_RECORD_BYTES + heads + lengths
        m11_bytes = m11_count * 16
        m12_bytes = m12_count * 16
        m13_bytes = m13_count * 32
        if blocks_disk + m11_bytes + m12_bytes + m13_bytes != payload_bytes:
            die("fragment component sum disagreement " + path)
        tot["fragments"] += sz
        tot["fragment_headers"] += FRAG_HEADER_BYTES
        tot["block_records"] += block_count * FRAG_BLOCK_RECORD_BYTES
        tot["block_heads"] += heads
        tot["block_lengths"] += lengths
        tot["m11_records"] += m11_bytes
        tot["m12_records"] += m12_bytes
        tot["m13_records"] += m13_bytes
        counts["blocks"] += block_count
        counts["m11"] += m11_count
        counts["m12"] += m12_count
        counts["m13"] += m13_count
    tot["counts"] = counts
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
    ap.add_argument("--arm", default="/mnt/nvme1n1/erikg/w47/100g-wide256")
    ap.add_argument("--raw", default="/mnt/nvme2n1/erikg/pile-head100.txt")
    ap.add_argument("--map", default="/mnt/nvme2n1/erikg/pilemap100")
    ap.add_argument("--columns", default="/mnt/nvme2n1/erikg/m5-100g/columns")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    work = os.path.join(a.arm, "work", "range-fragment")
    out_index = os.path.join(a.arm, "out", "index")
    if not os.path.isdir(work) or not os.path.isfile(out_index):
        die("accepted W47 arm/out not present: " + a.arm)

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
    parts = {
        "full": full["chi"] + full["tail"] + full["chi_carry"] + full["writer_carry"] + full["logs"],
        "fragments": fragments["fragments"],
        "wires": dir_files_sum(os.path.join(work, "wires")),
        "carries": carries["compact"] + carries["full"],
        "trailer": stat_size(os.path.join(work, "trailer")),
        "logs": dir_files_sum(os.path.join(work, "logs")),
        "state": dir_files_sum(os.path.join(work, "state")),
        "root_files": sum(
            stat_size(p) for p in glob.glob(os.path.join(work, "*"))
            if os.path.isfile(p) and os.path.basename(p) != "trailer"),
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
        "inputs": inputs,
        "work": {
            "total": work_total,
            "parts": parts,
            "full": full,
            "carries": carries,
        },
        "fragments": fragments,
        "container": container,
    }
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w") as f:
        json.dump(result, f, indent=1, sort_keys=True)
        f.write("\n")
    print("W47_COMPONENTS_MEASURED work_total=%d parts_ok=1 fragments=%d container_bytes=%d"
          % (work_total, fragments["fragments"], container["file_bytes"]))
    print("inputs raw=%d map=%d columns=%d" % (inputs["raw"], inputs["map_dir"], inputs["columns_dir"]))
    print("fragments blocks=%d m11=%d m12=%d m13=%d"
          % (fragments["counts"]["blocks"], fragments["counts"]["m11"],
             fragments["counts"]["m12"], fragments["counts"]["m13"]))


if __name__ == "__main__":
    main()
