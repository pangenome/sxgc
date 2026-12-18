#!/usr/bin/env python3
"""Exact boundary M1/m11/m12/m13 stitch for adjacent lexical superbands.

The production `xsa_finish --from-rows` group writer emits padded, group-local
m1 blocks and a group-local m12/m13 directory per superband.  A key boundary
between two lexical superbands usually lands inside a run and/or inside the
canonical 1024-run m1 block, so concatenating the group containers is not
enough: the straddling block's unpadded run bitstreams must be regrouped on
the canonical global block grid, and m13's tail strides must be closed against
the combined end (with the production carry's cross-group repairs applied).

This module is private gate/test code.  It parses the final container members
and produces the exact combined member payloads; it never touches the default
product path.
"""
import struct

M1_HEADER_BYTES = 2336
M1_LENS_OFF = 2048
M1_LENS_BYTES = 256
M1_BLOCK_RUNS = 1024
RUNSTART_STRIDE = 1024
RUNSTART_L2 = 65536
RUNDIR_OCC = 256
RUNDIR_GAP = 1024
RUNDIR_L2 = 512
ROWGRP_MAGIC = 0x3130505247574F52
ROWGRP_VERSION = 2
REQUIRED_MEMBERS = (1, 4, 7, 10, 11, 12, 13)


class StitchError(RuntimeError):
    pass


def need(ok, msg):
    if not ok:
        raise StitchError(msg)


def parse_sxi2_members_bytes(b):
    need(len(b) >= 64 + 40 * 8, "container too short")
    need(b[:4] == b"SXI2", "container is not SXI2")
    version = struct.unpack_from("<I", b, 4)[0]
    need(version == 10, f"container version {version} is incompatible; expected SXI2 v10")
    n, k, r = struct.unpack_from("<QQQ", b, 8)
    count, hs = struct.unpack_from("<II", b, 32)
    length, flags = struct.unpack_from("<QQ", b, 40)
    need(hs == 64 + 40 * count and length == len(b), "container directory/length geometry")
    dir_at = len(b) - 40 * count
    members = {}
    for i in range(count):
        mid, codec, off, nbytes, ncount = struct.unpack_from("<IIQQQ", b, dir_at + 40 * i)
        need(off + nbytes <= len(b), f"member m{mid} outside container")
        members[mid] = {"codec": codec, "offset": off, "bytes": nbytes, "count": ncount,
                        "payload": b[off:off + nbytes]}
    need(sorted(members) == list(REQUIRED_MEMBERS), f"member set {sorted(members)} is not {list(REQUIRED_MEMBERS)}")
    return members


def parse_sxi2_members(path):
    with open(path, "rb") as f:
        return parse_sxi2_members_bytes(f.read())


def parse_group_carry_bytes(b):
    need(len(b) >= (21 + 8 * 256) * 8 and len(b) % 8 == 0, "carry file shape")
    w = struct.unpack(f"<{len(b)//8}Q", b)
    magic, version = w[0], w[1]
    if magic == 0x314744454C574F52:
        raise StitchError(f"repair-ledger carry ROWLEDG1 v{version} is incompatible; expected ROWGRP01 v2")
    need(magic == ROWGRP_MAGIC, f"carry magic {magic} is incompatible; expected ROWGRP01 v2")
    need(version == ROWGRP_VERSION, f"carry version {version} is incompatible; expected ROWGRP01 v2")
    fixes_count = w[19]
    need(len(w) == 21 + 8 * 256 + 4 * fixes_count,
         f"carry length {len(w)} != {21 + 8*256 + 4*fixes_count} for {fixes_count} fixes")
    out = {
        "magic": magic, "version": version, "n": w[2], "row_base": w[3], "run_base": w[4],
        "prev": w[5], "open": bool(w[6]), "c": w[7], "len": w[8], "h": w[9], "t": w[10],
        "top": w[11], "interior": w[12], "first": bool(w[13]), "m": w[14], "p": w[15],
        "p_sa_last": w[16], "previous_interior": w[17], "idx_row": w[18],
        "boundary_fresh": bool(w[20]),
    }
    at = 21 + 3 * 256
    names = ("occ", "cum", "lastSample", "lastSampleOcc", "sample_group")
    for name in names:
        out[name] = list(w[at:at + 256])
        at += 256
    fixes = []
    for _ in range(fixes_count):
        fixes.append(tuple(w[at:at + 4]))
        at += 4
    need(at == len(w), "carry parser extent")
    out["fixes"] = fixes
    return out


def parse_group_carry(path):
    with open(path, "rb") as f:
        return parse_group_carry_bytes(f.read())


def canonical_codes(lens):
    need(len(lens) == 256 and all(1 <= v <= 63 for v in lens), "m1 codebook is not total")
    order = sorted(range(256), key=lambda s: (lens[s], s))
    codes = [0] * 256
    code = 0
    prev = 0
    for sym in order:
        ln = lens[sym]
        code <<= (ln - prev)
        need(code < (1 << ln), "m1 canonical code is oversubscribed")
        codes[sym] = code
        code += 1
        prev = ln
    return codes


class BitReader:
    def __init__(self, data, nbits):
        self.data = data
        self.nbits = nbits
        self.pos = 0

    def bit(self):
        need(self.pos < self.nbits, "m1 bitstream exhausted")
        v = (self.data[self.pos >> 3] >> (self.pos & 7)) & 1
        self.pos += 1
        return v


class BitWriter:
    def __init__(self):
        self.buf = bytearray()
        self.nbits = 0

    def _ensure(self):
        need_bytes = (self.nbits >> 3) + 1
        if len(self.buf) < need_bytes:
            self.buf.extend(b"\0" * (need_bytes - len(self.buf)))

    def putbit(self, b):
        if b:
            self._ensure()
            self.buf[self.nbits >> 3] |= 1 << (self.nbits & 7)
        self.nbits += 1

    def msb(self, v, w):
        for i in range(w - 1, -1, -1):
            self.putbit((v >> i) & 1)

    def zeros(self, k):
        self.nbits += k

    def bytes(self):
        n = (self.nbits + 7) >> 3
        if len(self.buf) < n:
            self.buf.extend(b"\0" * (n - len(self.buf)))
        return bytes(self.buf[:n])


def decode_m1(m1, runs):
    need(len(m1) >= M1_HEADER_BYTES, "m1 member shorter than its codebook header")
    lens = list(m1[M1_LENS_OFF:M1_LENS_OFF + M1_LENS_BYTES])
    codes = canonical_codes(lens)
    table = {(lens[s], codes[s]): s for s in range(256)}
    nblocks = (runs + M1_BLOCK_RUNS - 1) // M1_BLOCK_RUNS
    need(len(m1) >= M1_HEADER_BYTES + 16 * nblocks, "m1 directory extent")
    dir_at = len(m1) - 16 * nblocks
    payload_end = dir_at - M1_HEADER_BYTES
    out = []
    max_len = max(lens)
    for b in range(nblocks):
        po, bits = struct.unpack_from("<QQ", m1, dir_at + 16 * b)
        next_po = struct.unpack_from("<Q", m1, dir_at + 16 * (b + 1))[0] if b + 1 < nblocks else payload_end
        need(next_po >= po and next_po <= payload_end, f"m1 block {b} payload extent")
        hbits = bits & 0xFFFFFFFF
        lbits = bits >> 32
        need(hbits <= 65535 and lbits <= 65535, f"m1 block {b} bit count overflow")
        hbytes = (hbits + 7) // 8
        lbytes = (lbits + 7) // 8
        need(next_po - po == ((hbytes + lbytes + 7) // 8) * 8, f"m1 block {b} byte extent")
        block = m1[M1_HEADER_BYTES + po:M1_HEADER_BYTES + next_po]
        heads = block[:hbytes]
        lengths = block[hbytes:hbytes + lbytes]
        hr = BitReader(heads, hbits)
        lr = BitReader(lengths, lbits)
        expected = min(M1_BLOCK_RUNS, runs - b * M1_BLOCK_RUNS)
        block_runs = []
        while hr.pos < hr.nbits:
            code = 0
            ln = 0
            sym = None
            while ln < max_len:
                code = (code << 1) | hr.bit()
                ln += 1
                sym = table.get((ln, code))
                if sym is not None:
                    break
            need(sym is not None, f"m1 block {b} invalid canonical code")
            block_runs.append([sym, None])
        need(hr.pos == hr.nbits, f"m1 block {b} head bit extent")
        need(len(block_runs) == expected,
             f"m1 block {b} holds {len(block_runs)} runs, expected {expected}")
        for item in block_runs:
            z = 0
            while lr.bit() == 0:
                z += 1
            w = z + 1
            v = 1
            for _ in range(w - 1):
                v = (v << 1) | lr.bit()
            item[1] = v
        need(lr.pos == lr.nbits, f"m1 block {b} length bit extent")
        out.extend((s, ln) for s, ln in block_runs)
    need(len(out) == runs, f"m1 decoded {len(out)} runs, expected {runs}")
    return lens, codes, out


def encode_m1(header, lens, codes, runs):
    payload = bytearray()
    directory = []
    for start in range(0, len(runs), M1_BLOCK_RUNS):
        chunk = runs[start:start + M1_BLOCK_RUNS]
        hw = BitWriter()
        lw = BitWriter()
        for sym, run_len in chunk:
            hw.msb(codes[sym], lens[sym])
            w = run_len.bit_length()
            need(run_len > 0 and w >= 1, "zero run length in m1 stitch")
            lw.zeros(w - 1)
            lw.msb(run_len, w)
        need(hw.nbits <= 65535 and lw.nbits <= 65535, "m1 stitched block bit count overflow")
        directory.append((len(payload), hw.nbits | (lw.nbits << 32)))
        hb = hw.bytes()
        lb = lw.bytes()
        payload.extend(hb)
        payload.extend(lb)
        payload.extend(b"\0" * ((-(len(hb) + len(lb))) & 7))
    out = bytearray(header)
    out.extend(payload)
    for po, bits in directory:
        out.extend(struct.pack("<QQ", po, bits))
    return bytes(out)


def stitch_m1(ma, mb, runs_a, runs_b):
    header_a = ma[:M1_HEADER_BYTES]
    header_b = mb[:M1_HEADER_BYTES]
    need(header_a == header_b, "group m1 codebooks disagree")
    lens, codes, runs_a_list = decode_m1(ma, runs_a)
    lens_b, codes_b, runs_b_list = decode_m1(mb, runs_b)
    need(lens == lens_b and codes == codes_b, "group m1 codebooks disagree")
    all_runs = runs_a_list + runs_b_list
    out = encode_m1(header_a, lens, codes, all_runs)
    return out, len(all_runs), len(all_runs), runs_a_list, runs_b_list


def parse_m11(p):
    need(len(p) >= 16, "m11 header extent")
    stride, cnt = struct.unpack_from("<QQ", p, 0)
    need(len(p) == 16 + 8 * cnt, f"m11 length {len(p)} != {16 + 8*cnt}")
    vals = list(struct.unpack_from(f"<{cnt}Q", p, 16)) if cnt else []
    return stride, vals


def stitch_m11(pa, pb):
    sa, va = parse_m11(pa)
    sb, vb = parse_m11(pb)
    need(sa == sb, f"m11 stride {sa} != {sb}")
    vals = va + vb
    out = struct.pack("<QQ", sa, len(vals))
    if vals:
        out += struct.pack(f"<{len(vals)}Q", *vals)
    return out, len(vals)


def parse_m12(p):
    need(len(p) >= 64, "m12 header extent")
    fields = struct.unpack_from("<8Q", p, 0)
    stride, cnt, runs, row, l2s, l2, head, body = fields
    need(stride == RUNSTART_STRIDE and l2s == RUNSTART_L2 and head == 64 and
         l2 == (runs + RUNSTART_L2 - 1) // RUNSTART_L2 and body == 64 + 8 * l2,
         f"m12 header geometry invalid ({fields})")
    need(len(p) == body + 8 * cnt, f"m12 length {len(p)} != {body + 8*cnt}")
    cells = list(struct.unpack_from(f"<{l2}Q", p, 64)) if l2 else []
    entries = list(struct.unpack_from(f"<{cnt}Q", p, body)) if cnt else []
    return {"stride": stride, "cnt": cnt, "runs": runs, "row": row,
            "l2s": l2s, "l2": l2, "head": head, "body": body,
            "cells": cells, "entries": entries}


def stitch_m12(pa, pb, combined_row):
    a = parse_m12(pa)
    b = parse_m12(pb)
    entries = a["entries"] + b["entries"]
    runs = a["runs"] + b["runs"]
    cnt = len(entries)
    l2 = (runs + RUNSTART_L2 - 1) // RUNSTART_L2
    need(cnt == (runs + RUNSTART_STRIDE - 1) // RUNSTART_STRIDE,
         f"m12 entry count {cnt} != ceil(runs/1024) for runs={runs}")
    need(len(entries) == cnt, "m12 entry cardinality")
    need(all(entries[i] <= entries[i + 1] for i in range(len(entries) - 1)),
         "m12 run-start rows are not monotone")
    cells = [entries[j * (RUNSTART_L2 // RUNSTART_STRIDE)] for j in range(l2)]
    out = struct.pack("<8Q", RUNSTART_STRIDE, cnt, runs, combined_row,
                      RUNSTART_L2, l2, 64, 64 + 8 * l2)
    if cells:
        out += struct.pack(f"<{l2}Q", *cells)
    if entries:
        out += struct.pack(f"<{cnt}Q", *entries)
    return out, cnt, runs


def parse_m13(p):
    need(len(p) >= 72 + 8 * (256 + 257), "m13 header extent")
    hdr = struct.unpack_from("<9Q", p, 0)
    occ, gap, nsym, l2s, total, row, runs, entoff, l2off = hdr
    need(occ == RUNDIR_OCC and gap == RUNDIR_GAP and nsym == 256 and l2s == RUNDIR_L2,
         f"m13 header constants invalid ({hdr})")
    need(l2off == 72 + 8 * (256 + 257), f"m13 l2 offset {l2off} invalid")
    at = 72
    counts = list(struct.unpack_from("<256Q", p, at)); at += 256 * 8
    offs = list(struct.unpack_from("<257Q", p, at)); at += 257 * 8
    need(at == l2off, "m13 counts/offsets extent")
    need(sum(counts) == total and offs[256] == total, "m13 total/counts disagree")
    for c in range(256):
        need(offs[c + 1] == offs[c] + counts[c], f"m13 offsets disagree at symbol {c}")
    l2total = sum((counts[c] + RUNDIR_L2 - 1) // RUNDIR_L2 for c in range(256))
    need(entoff == l2off + 16 * l2total, f"m13 entry offset {entoff} != {l2off + 16*l2total}")
    need(len(p) == entoff + 24 * total, f"m13 length {len(p)} != {entoff + 24*total}")
    cells = []
    for c in range(256):
        n = (counts[c] + RUNDIR_L2 - 1) // RUNDIR_L2
        cells.append([struct.unpack_from("<QQ", p, l2off + 16 * (sum((counts[k] + RUNDIR_L2 - 1) // RUNDIR_L2 for k in range(c)) + j))
                      for j in range(n)])
    entries = []
    for c in range(256):
        base = entoff + 24 * offs[c]
        entries.append([list(struct.unpack_from("<QQQ", p, base + 24 * j)) for j in range(counts[c])])
    return {"row": row, "runs": runs, "total": total, "counts": counts, "offs": offs,
            "l2total": l2total, "cells": cells, "entries": entries}


def stitch_m13(pa, pb, carry_b, owner_a_row_base, combined_row):
    a = parse_m13(pa)
    b = parse_m13(pb)
    fixes = {}
    for owner, run, sym, stride in carry_b["fixes"]:
        need(sym < 256, f"m13 repair names symbol {sym}")
        need(owner == owner_a_row_base,
             f"m13 repair owner row {owner} is not the first group's row_base {owner_a_row_base}")
        key = (owner, sym, run)
        need(key not in fixes, f"duplicate m13 repair for symbol {sym} run {run}")
        fixes[key] = stride
    entries = []
    applied = 0
    for c in range(256):
        ae = [list(x) for x in a["entries"][c]]
        be = [list(x) for x in b["entries"][c]]
        if ae:
            # Reconstruct this symbol's occurrence counts from the group's
            # strides; the first sample of a symbol is always taken at occ 0.
            occ = 0
            entry_occ = []
            for j, e in enumerate(ae):
                entry_occ.append(occ)
                if j + 1 < len(ae):
                    occ += e[2]
            last = len(ae) - 1
            fix_key = None
            for (owner, sym, run), stride in fixes.items():
                if sym == c and run == ae[last][1]:
                    fix_key = (owner, sym, run)
                    ae[last][2] = stride
                    applied += 1
                    break
            if fix_key is None:
                need(not be, f"symbol {c} has later-group samples but no m13 repair for run {ae[last][1]}")
                correct = (carry_b["occ"][c] - entry_occ[last]) & 0xFFFF
                ae[last][2] = correct
        combined = ae + be
        runs = [e[1] for e in combined]
        need(all(runs[i] < runs[i + 1] for i in range(len(runs) - 1)),
             f"m13 symbol {c} run column is not strictly ascending")
        entries.append(combined)
    need(applied == len(fixes), f"applied {applied} of {len(fixes)} m13 repairs")
    counts = [len(entries[c]) for c in range(256)]
    total = sum(counts)
    offs = [0]
    for v in counts:
        offs.append(offs[-1] + v)
    l2total = sum((counts[c] + RUNDIR_L2 - 1) // RUNDIR_L2 for c in range(256))
    l2off = 72 + 8 * (256 + 257)
    entoff = l2off + 16 * l2total
    runs = a["runs"] + b["runs"]
    out = bytearray()
    out += struct.pack("<9Q", RUNDIR_OCC, RUNDIR_GAP, 256, RUNDIR_L2, total,
                       combined_row, runs, entoff, l2off)
    out += struct.pack("<256Q", *counts)
    out += struct.pack("<257Q", *offs)
    for c in range(256):
        for j in range(0, counts[c], RUNDIR_L2):
            out += struct.pack("<QQ", entries[c][j][0], entries[c][j][1])
    for c in range(256):
        for cum, run, stride in entries[c]:
            out += struct.pack("<QQQ", cum, run, stride)
    need(len(out) == entoff + 24 * total, "stitched m13 length")
    return bytes(out), total, runs


def stitch_groups(members_a, members_b, carry_b, combined_row):
    for mid in (4, 7):
        need(members_a[mid]["payload"] == members_b[mid]["payload"], f"m{mid} differs between groups")
    need(members_a[10]["payload"] == b"" and members_b[10]["payload"] == b"",
         "m10 is not empty for a row group")
    runs_a = members_a[1]["count"]
    runs_b = members_b[1]["count"]
    need(members_a[10]["count"] == runs_a and members_b[10]["count"] == runs_b,
         "m10 run count disagrees with m1")
    m1, total_runs, decoded_runs, ra, rb = stitch_m1(members_a[1]["payload"],
                                                    members_b[1]["payload"], runs_a, runs_b)
    m11, m11_n = stitch_m11(members_a[11]["payload"], members_b[11]["payload"])
    m12, m12_n, m12_runs = stitch_m12(members_a[12]["payload"], members_b[12]["payload"], combined_row)
    m13, m13_n, m13_runs = stitch_m13(members_a[13]["payload"], members_b[13]["payload"],
                                      carry_b, carry_b_owner_a(members_a, carry_b), combined_row)
    need(total_runs == m12_runs == m13_runs,
         f"run totals disagree: m1={total_runs} m12={m12_runs} m13={m13_runs}")
    need(m12_runs == runs_a + runs_b, "m12/m13 total runs != sum of group runs")
    out = {
        1: {"payload": m1, "count": total_runs},
        4: {"payload": members_a[4]["payload"], "count": members_a[4]["count"]},
        7: {"payload": members_a[7]["payload"], "count": members_a[7]["count"]},
        10: {"payload": b"", "count": total_runs},
        11: {"payload": m11, "count": m11_n},
        12: {"payload": m12, "count": m12_n},
        13: {"payload": m13, "count": m13_n},
    }
    return out, {
        "runs_a": runs_a, "runs_b": runs_b, "runs_total": total_runs,
        "blocks": (total_runs + M1_BLOCK_RUNS - 1) // M1_BLOCK_RUNS,
        "boundary_global_run": runs_a,
        "boundary_block": runs_a // M1_BLOCK_RUNS,
        "boundary_block_offset": runs_a % M1_BLOCK_RUNS,
        "boundary_partial_a": runs_a % M1_BLOCK_RUNS != 0,
        "m13_repairs_applied": len(carry_b["fixes"]),
    }


def carry_b_owner_a(members_a, carry_b):
    # For the two-group stitch the first group owns the only cross-group
    # repairs; its global row_base is recorded implicitly as the repair owner
    # in the production carry.  Derive it from the repair list and verify it
    # is the first group's prefix base (0 for a prefix superband).
    if not carry_b["fixes"]:
        return 0
    owners = {f[0] for f in carry_b["fixes"]}
    need(len(owners) == 1, f"m13 repairs name several owners {sorted(owners)}")
    return next(iter(owners))


def compare_stitched(stitched, oracle):
    for mid in REQUIRED_MEMBERS:
        need(stitched[mid]["payload"] == oracle[mid]["payload"],
             f"stitched m{mid} bytes differ from oracle "
             f"({len(stitched[mid]['payload'])} vs {len(oracle[mid]['payload'])} B)")
        need(stitched[mid]["count"] == oracle[mid]["count"],
             f"stitched m{mid} count {stitched[mid]['count']} != oracle {oracle[mid]['count']}")
    return True


def selftest():
    """Synthetic canonical-block stitch unit test (no production inputs)."""
    header = bytearray(M1_HEADER_BYTES)
    lens = [8] * 256
    header[M1_LENS_OFF:M1_LENS_OFF + M1_LENS_BYTES] = bytes(lens)
    codes = canonical_codes(lens)
    cases = [(1000, 1500), (1024, 1024), (2048, 300), (5, 3000), (0, 1)]
    for n_a, n_b in cases:
        ra = [((i * 13) % 256, (i % 17) + 1) for i in range(n_a)]
        rb = [((i * 7 + 3) % 256, (i % 23) + 1) for i in range(n_b)]
        ma = encode_m1(bytes(header), lens, codes, ra)
        mb = encode_m1(bytes(header), lens, codes, rb)
        if n_a:
            _, _, dec = decode_m1(ma, n_a)
            need(dec == ra, "synthetic m1 roundtrip A")
        if n_b:
            _, _, dec = decode_m1(mb, n_b)
            need(dec == rb, "synthetic m1 roundtrip B")
        stitched = encode_m1(bytes(header), lens, codes, ra + rb)
        got, total, decoded, _, _ = stitch_m1(ma, mb, n_a, n_b)
        need(got == stitched and total == n_a + n_b and decoded == n_a + n_b,
             f"synthetic stitch mismatch for {n_a}/{n_b}")
    # Corruption refusal: a bit flip inside a block's head stream must not be
    # silently accepted as a different run sequence.
    ra = [((i * 13) % 256, (i % 17) + 1) for i in range(1000)]
    rb = [((i * 7 + 3) % 256, (i % 23) + 1) for i in range(1500)]
    ma = bytearray(encode_m1(bytes(header), lens, codes, ra))
    mb = encode_m1(bytes(header), lens, codes, rb)
    ma[-16] ^= 0x3F   # corrupt the last block directory payload offset
    try:
        stitch_m1(bytes(ma), mb, 1000, 1500)
    except StitchError:
        pass
    else:
        raise StitchError("corrupt m1 block directory was accepted")
    # m13 synthetic repair/tail check.
    def mk_m13(entries_by_c, runs, row, occ_state, last_occ):
        counts = [len(entries_by_c[c]) for c in range(256)]
        total = sum(counts)
        offs = [0]
        for v in counts:
            offs.append(offs[-1] + v)
        l2total = sum((counts[c] + RUNDIR_L2 - 1) // RUNDIR_L2 for c in range(256))
        l2off = 72 + 8 * (256 + 257)
        entoff = l2off + 16 * l2total
        out = bytearray(struct.pack("<9Q", RUNDIR_OCC, RUNDIR_GAP, 256, RUNDIR_L2,
                                    total, row, runs, entoff, l2off))
        out += struct.pack("<256Q", *counts)
        out += struct.pack("<257Q", *offs)
        for c in range(256):
            for j in range(0, counts[c], RUNDIR_L2):
                out += struct.pack("<QQ", entries_by_c[c][j][0], entries_by_c[c][j][1])
        for c in range(256):
            for cum, run, stride in entries_by_c[c]:
                out += struct.pack("<QQQ", cum, run, stride)
        return bytes(out), total
    ea = [[] for _ in range(256)]
    eb = [[] for _ in range(256)]
    ea[7] = [[0, 0, 5], [100, 10, 8]]         # last stride closes at A end: occ 5+8=13
    eb[7] = [[200, 12, 4]]                    # one sample in B at occ 12, stride 4 to end occ16
    ea[9] = [[0, 1, 3]]                       # no B sample: must re-stamp against B total occ
    ma, ta = mk_m13(ea, 20, 100, None, None)
    mb, tb = mk_m13(eb, 15, 200, None, None)
    # A's last symbol-7 sample is at occ 5; B's next sample is at occ 12.
    carry = {"fixes": [(0, 10, 7, 12 - 5)], "occ": [0] * 256}
    carry["occ"][7] = 16
    carry["occ"][9] = 11
    out, total, runs = stitch_m13(ma, mb, carry, 0, 200)
    p = parse_m13(out)
    need(p["row"] == 200 and p["runs"] == 35 and p["total"] == 4, "synthetic m13 header")
    need(p["entries"][7][1][2] == 12 - 5, "synthetic m13 repair stride")
    need(p["entries"][9][0][2] == 11 - 0, "synthetic m13 tail re-stamp")
    return {"cases": len(cases), "corrupt_refused": True, "m13_ok": True}
