#!/usr/bin/env python3
import hashlib, json, struct, zlib
from pathlib import Path

MANIFEST = Path("/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/tokenizer_sidecar_a10/manifest.json")
OUT = Path("/mnt/nvme1n1/erikg/xsa-w96-monitor/a10_bound_assets_verification.json")

def sha256_file(path, limit=None):
    h = hashlib.sha256()
    n = 0
    with open(path, "rb") as f:
        while True:
            b = f.read(16 << 20)
            if not b:
                break
            if limit is not None and n + len(b) > limit:
                b = b[:limit - n]
            h.update(b)
            n += len(b)
            if limit is not None and n >= limit:
                break
    return n, h.hexdigest()

def canonical_files_checksum(files):
    return hashlib.sha256(json.dumps(files, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

def read_member(path: Path, member_id: int) -> dict:
    with open(path, "rb") as f:
        h = f.read(64)
        magic = h[:4]
        version = struct.unpack_from("<I", h, 4)[0]
        n = struct.unpack_from("<Q", h, 8)[0]
        r = struct.unpack_from("<Q", h, 24)[0]
        count = struct.unpack_from("<I", h, 32)[0]
        hs = struct.unpack_from("<I", h, 36)[0]
        length = struct.unpack_from("<Q", h, 40)[0]
        flags = struct.unpack_from("<Q", h, 48)[0]
        f.seek(0, 2); actual = f.tell()
        dir_off = actual - 40 * count
        f.seek(dir_off)
        d = f.read(40 * count)
        chosen = None
        for i in range(count):
            e = d[40*i:40*(i+1)]
            mid, codec = struct.unpack_from("<II", e, 0)
            off, bytes_, cnt = struct.unpack_from("<QQQ", e, 8)
            crc = struct.unpack_from("<I", e, 32)[0]
            if mid == member_id:
                f.seek(off)
                data = f.read(bytes_)
                chosen = {
                    "member_id": mid, "codec": codec, "offset": off,
                    "bytes": bytes_, "count": cnt, "crc32": crc,
                    "crc32_actual": zlib.crc32(data) & 0xFFFFFFFF,
                    "sha256": hashlib.sha256(data).hexdigest(),
                }
        return {
            "path": str(path), "magic": magic.decode("ascii", "replace"),
            "version": version, "n": n, "r": r, "member_count": count,
            "header_plus_dir_bytes": hs, "file_bytes_header": length,
            "actual_file_bytes": actual, "flags": flags,
            "m15": chosen,
        }

m = json.loads(MANIFEST.read_text())
res = {
    "manifest_path": str(MANIFEST),
    "manifest_sha256": sha256_file(MANIFEST)[1],
    "manifest_declared_checksum": m["checksum"]["value"],
    "manifest_files_canonical_checksum": canonical_files_checksum(m["files"]),
    "manifest_checksum_matches": canonical_files_checksum(m["files"]) == m["checksum"]["value"],
    "assets": [],
    "m15_embedded_in_container": None,
}

def add(label, path_str, want_sha, want_bytes=None):
    p = Path(path_str)
    rec = {"label": label, "path": path_str, "exists": p.is_file()}
    if p.is_file():
        st = p.stat()
        rec["stat_bytes"] = st.st_size
        rec["expected_bytes"] = want_bytes
        rec["bytes_match"] = (want_bytes is None or st.st_size == want_bytes)
        n, got = sha256_file(p)
        rec["hashed_bytes"] = n
        rec["sha256"] = got
        rec["expected_sha256"] = want_sha
        rec["sha256_match"] = got == want_sha
    else:
        rec["sha256_match"] = False
        rec["bytes_match"] = False
    res["assets"].append(rec)

add("raw_corpus", m["raw_corpus"]["path"], m["raw_corpus"]["sha256"], m["raw_corpus"]["bytes"])
add("container", m["container"]["path"], m["container"]["sha256"], m["container"]["bytes"])
add("map.seps", m["map"]["seps"]["path"], m["map"]["seps"]["sha256"], m["map"]["seps"]["bytes"])
add("map.meta", m["map"]["meta"]["path"], m["map"]["meta"]["sha256"], m["map"]["meta"]["bytes"])
add("map.source_map_manifest", m["map"]["source_map_manifest"]["path"], m["map"]["source_map_manifest"]["sha256"])
add("boundary_bitvector", m["boundary_bitvector"]["path"], m["boundary_bitvector"]["sha256"], m["boundary_bitvector"]["bytes"])
add("files.content_sha256", m["files"]["content_sha256"]["path"], m["files"]["content_sha256"]["sha256"], m["files"]["content_sha256"]["bytes"])
add("files.documents", m["files"]["documents"]["path"], m["files"]["documents"]["sha256"], m["files"]["documents"]["bytes"])
add("files.token_counts", m["files"]["token_counts"]["path"], m["files"]["token_counts"]["sha256"], m["files"]["token_counts"]["bytes"])
add("files.token_id_stream", m["files"]["token_id_stream"]["path"], m["files"]["token_id_stream"]["sha256"], m["files"]["token_id_stream"]["bytes"])
add("tokenizer", m["tokenizer"]["path"], m["tokenizer"]["sha256"])
ct = read_member(Path(m["container"]["path"]), 15)
res["m15_embedded_in_container"] = {
    "container_path": ct["path"],
    "container_header": {k: ct[k] for k in ("magic","version","n","r","member_count","header_plus_dir_bytes","file_bytes_header","actual_file_bytes","flags")},
    "m15": ct["m15"],
    "expected_m15_bytes": m["m15"]["bytes"],
    "expected_m15_crc32": m["m15"]["crc32"],
    "expected_m15_raw_member_sha256": m["m15"]["raw_member_sha256"],
    "m15_bytes_match": ct["m15"]["bytes"] == m["m15"]["bytes"] if ct["m15"] else False,
    "m15_crc32_match": (ct["m15"]["crc32_actual"] == m["m15"]["crc32"] and ct["m15"]["crc32"] == m["m15"]["crc32"]) if ct["m15"] else False,
    "m15_sha256_match": (ct["m15"]["sha256"] == m["m15"]["raw_member_sha256"]) if ct["m15"] else False,
}
res["all_assets_exist"] = all(a["exists"] for a in res["assets"]) and bool(ct["m15"])
res["all_hashes_match"] = all(a.get("sha256_match") and a.get("bytes_match") for a in res["assets"]) and res["m15_embedded_in_container"]["m15_sha256_match"] and res["m15_embedded_in_container"]["m15_crc32_match"]
OUT.write_text(json.dumps(res, indent=1) + "\n")
print(json.dumps(res, indent=1))
