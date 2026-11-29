#!/usr/bin/env python3
"""I1 step 2: `xsa_finish --assemble OUT GROUP...` -- the band-parallel product.

The row-range contract (docs/pfp-emission-speedups.md, I1 step 1) lets K writers
each own a contiguous rank range [A,B) of one ordered row stream. Their
containers hold the same members, sliced, and this gate proves the assembler
turns them back into the ONE container a single chain writes:

  (a) the default `--from-rows` path is untouched: the 100 MB anchor still
      produces 87,069,576 B / e99fb40e... The build runs through a wrapper that
      keeps the producer's ordered rows and the context worker's trailer, so the
      same bytes feed the single chain and the two bands.
  (b) two band containers, written with `--rows A:B --carry-in/out --chi-shared`,
      assemble into a file BYTE-IDENTICAL to the single-chain container -- every
      member, not just the ones the merge recomputes: m1, m4, m5, m7, m10, m11,
      m12, m13 are rebuilt from the groups and m20/m15 come from the trailer.
  (c) both files open (`xsa sxi-info`) and `xsa query --count` answers the same
      for three patterns.
  (d) an empty group list, a group that disagrees with the others about n or the
      run totals, and a missing group file each refuse with numbers and leave no
      output (not even the .partial).

usage: xsa_assemble_test.py XSA BUNDLE XSA_FINISH [--raw R] [--map M] [--work DIR]
                            [--cpus LIST] [--threads N] [--memory 2G] [--pin SHA]
"""
import argparse, hashlib, json, os, shutil, struct, subprocess as sp, sys, tempfile, zlib
from pathlib import Path

ANCHOR = Path('/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs')
PIN_SHA = 'e99fb40e1e11d57a2a4687b4c75491ed83dd3d6308fc27fb2336dd35efdd7f28'
PIN_BYTES = 87069576
ROW = 12
M1_BLOCK_RUNS = 1024

WRAPPER = r'''#!/usr/bin/env python3
"""Stand in for the pipeline's xsa_finish: keep the histogram, split stdin into
the producer's ordered ROWS and the context worker's TRAILER, and pass every
byte through to the real writer unchanged."""
import os, shutil, struct, subprocess, sys
cap = os.environ['XSA_ASSEMBLE_CAPTURE']
argv = sys.argv[1:]
assert argv[0] == '--from-rows', argv
shutil.copyfile(argv[1], os.path.join(cap, 'histogram'))
n = 1 + sum(struct.unpack('<256Q', open(argv[1], 'rb').read(2048)))
left = ROW * n
child = subprocess.Popen([os.path.join(cap, 'xsa_finish.bin')] + argv, stdin=subprocess.PIPE)
rows = open(os.path.join(cap, 'rows.bin'), 'wb')
trailer = open(os.path.join(cap, 'trailer.bin'), 'wb')
try:
    while True:
        chunk = os.read(0, 1 << 22)
        if not chunk:
            break
        child.stdin.write(chunk)                  # the real writer sees every byte
        take = min(left, len(chunk)); left -= take
        rows.write(chunk[:take])
        if take < len(chunk):
            trailer.write(chunk[take:])
except BrokenPipeError:
    pass
rows.close(); trailer.close()
child.stdin.close()
sys.exit(child.wait())
'''


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 22), b''):
            h.update(block)
    return h.hexdigest()


# ------------------------------------------------------------------ containers
def container(path):
    b = Path(path).read_bytes()
    assert b[:4] == b'SXI2', (path, b[:4])
    version, = struct.unpack_from('<I', b, 4)
    n, k, r = struct.unpack_from('<QQQ', b, 8)
    count, hs = struct.unpack_from('<II', b, 32)
    length, flags = struct.unpack_from('<QQ', b, 40)
    assert length == len(b), (path, length, len(b))
    members = {}
    for i in range(count):                   # v7/v10: the member table TRAILS the bytes
        mid, codec, off, nbytes, cnt, crc = struct.unpack_from('<IIQQQI', b, length - 40*count + 40*i)
        members[mid] = dict(codec=codec, off=off, bytes=nbytes, count=cnt, crc=crc,
                            data=b[off:off+nbytes])
    return dict(version=version, n=n, k=k, r=r, flags=flags, members=members, size=length)


def header_crc(data, count):
    """The header CRC of this shape: the 64-byte header (its own crc word zeroed)
    followed by the trailing directory."""
    h = bytearray(data[:64])
    h[56:60] = b'\0\0\0\0'
    return zlib.crc32(bytes(h) + data[len(data) - 40*count:])


# ------------------------------------------------------------------------ run
def arm(cmd, stdin=None, env=None):
    fin = open(stdin, 'rb') if stdin else open(os.devnull, 'rb')
    with fin:
        return sp.run(cmd, stdin=fin, capture_output=True, env=env, timeout=7200)


def run_wall(cmd, stdin=None, env=None):
    import time
    t = time.time()
    p = arm(cmd, stdin, env)
    return p, time.time() - t


def band_cut(rows, n):
    """The row where the two bands are cut: it must OPEN a run (the producer cuts
    on a byte change) and that run's GLOBAL index must be a multiple of the m1
    block grid, which is the row-range contract's condition for concatenating
    the groups' m1 blocks."""
    import numpy as np
    tags = np.fromfile(rows, dtype=np.uint32, count=3*n).reshape(-1, 3)[:, 2]
    byte = tags & 511
    change = np.zeros(n, dtype=np.int32)
    change[1:] = (byte[1:] != byte[:-1])
    run_of_row = np.cumsum(change)                     # run index of the run starting at row r
    lo, hi = n // 4, 3 * n // 4
    mid = n // 2
    cand = [r for r in range(lo, hi) if change[r] and run_of_row[r] % M1_BLOCK_RUNS == 0
            and run_of_row[r] > 0]
    assert cand, 'no run boundary on the m1 block grid inside the middle of the stream'
    r = min(cand, key=lambda r: abs(r - mid))
    return r, int(run_of_row[r])


def main():
    a = argparse.ArgumentParser()
    a.add_argument('xsa'); a.add_argument('bundle'); a.add_argument('xsa_finish')
    a.add_argument('--raw', default=str(ANCHOR/'raw'))
    a.add_argument('--map', default=str(ANCHOR/'map'))
    a.add_argument('--work', default='')
    a.add_argument('--cpus', default='0-7')
    a.add_argument('--threads', type=int, default=6)
    a.add_argument('--memory', default='2G')
    a.add_argument('--pin', default=PIN_SHA)
    args = a.parse_args()
    work = Path(args.work) if args.work else Path(tempfile.mkdtemp(prefix='xsa-assemble-'))
    work.mkdir(parents=True, exist_ok=True)
    cap = work/'cap'; cap.mkdir(exist_ok=True)
    bundle = work/'bundle'
    if not bundle.exists():
        shutil.copytree(args.bundle, bundle)
        (bundle/'xsa_finish').unlink()
    real = (cap/'xsa_finish.bin').resolve()
    shutil.copy(args.xsa_finish, real)
    real.chmod(0o700)
    wrap = bundle/'xsa_finish'
    wrap.write_text(WRAPPER.replace('ROW', str(ROW)))
    wrap.chmod(0o700)
    env = dict(os.environ, XSA_PFP_TOOLS=str(bundle), XSA_ASSEMBLE_CAPTURE=str(cap),
               XDG_CACHE_HOME=str(work/'cache'))
    env.pop('XSA_FINISH_SPOOL', None)
    xsa = str(Path(args.xsa).resolve())
    raw = str(Path(args.raw).resolve())
    n = os.path.getsize(raw) + 1

    # ------------------------------------------ (a) the default path, unchanged
    index = work/'index.sxi2'
    if index.exists() and sha256(index) == args.pin:
        print('PASS (a) single chain reused: %d B sha256=%s' % (index.stat().st_size, args.pin))
    else:
        cmd = ['taskset', '-c', args.cpus, xsa, 'build', '--pfp', raw, '--docs-map', str(Path(args.map).resolve()),
               '-T', str(work/'scratch'), '-j', str(args.threads), '-m', args.memory, '-v', '-o', str(index)]
        p, wall = run_wall(cmd, env=env)
        text = (p.stdout + p.stderr).decode(errors='replace')
        assert p.returncode == 0, text[-4000:]
        got = sha256(index)
        assert index.stat().st_size == PIN_BYTES and got == args.pin, (index.stat().st_size, got)
        print('PASS (a) default --from-rows: %d B sha256=%s wall=%.1fs' % (index.stat().st_size, got, wall))
    rows, trailer = cap/'rows.bin', cap/'trailer.bin'
    assert rows.stat().st_size == ROW*n, (rows.stat().st_size, ROW*n)
    print('capture: rows=%d B trailer=%d B (rows are what the single chain consumed)' %
          (rows.stat().st_size, trailer.stat().st_size))

    # ------------------------------------- (b) two bands, one assembled container
    cut, run_base = band_cut(rows, n)
    print('split: cut row=%d (%.3f of n) global run=%d (= %d mod %d) n=%d' %
          (cut, cut/n, run_base, run_base % M1_BLOCK_RUNS, M1_BLOCK_RUNS, n))
    b0, b1 = work/'rows.band0', work/'rows.band1'
    with open(rows, 'rb') as f:
        for dest, lo, hi in ((b0, 0, cut), (b1, cut, n)):
            with open(dest, 'wb') as g:
                f.seek(ROW*lo); left = ROW*(hi - lo)
                while left:
                    blk = f.read(min(left, 1 << 24)); g.write(blk); left -= len(blk)
    groups, carries = [work/'g0.sxi2', work/'g1.sxi2'], [work/'carry.0', work/'carry.1']
    bmp = work/'chi.shared'
    for p in [bmp] + groups + [Path(str(g) + '.partial') for g in groups]:
        if p.exists(): p.unlink()
    for k, (lo, hi) in enumerate(((0, cut), (cut, n))):
        cmd = [real.as_posix(), '--from-rows', str(cap/'histogram'), str(work/('scratch.%d' % k)),
               str(groups[k]), '--rows', '%d:%d' % (lo, hi), '--carry-out', str(carries[k]),
               '--chi-shared', str(bmp)]
        if k:
            cmd += ['--carry-in', str(carries[0])]
        p, wall = run_wall(['taskset', '-c', args.cpus] + cmd, stdin=str(work/('rows.band%d' % k)))
        text = (p.stdout + p.stderr).decode(errors='replace')
        assert p.returncode == 0, text[-4000:]
        g = container(groups[k])
        assert g['n'] == n and g['k'] == 1, (g['n'], g['k'])
        assert g['members'][10]['count'] % M1_BLOCK_RUNS == 0 or k == 1, 'a continued band is off the m1 grid'
        print('band %d: rows=%d..%d runs=%d (m10) global_R=%d members=%d bytes=%d wall=%.1fs'
              % (k, lo, hi, g['members'][10]['count'], g['r'], len(g['members']), g['size'], wall))
        if k + 1 < 2:
            c = extract_carry(carries[k])
            print('carry %d: row_base=%d run_base=%d m13_fixes=%d' % (k, c['row_base'], c['run_base'], c['nfix']))

    assembled = work/'assembled.sxi2'
    for p in (assembled, Path(str(assembled) + '.partial')):
        if p.exists(): p.unlink()
    cmd = [real.as_posix(), '--assemble', str(assembled), str(groups[0]), str(groups[1]),
           '--carry', str(carries[0]), '--carry', str(carries[1]), '--trailer', str(trailer)]
    p, wall = run_wall(['taskset', '-c', args.cpus] + cmd)
    text = (p.stdout + p.stderr).decode(errors='replace')
    assert p.returncode == 0, text[-4000:]
    line = [l for l in text.splitlines() if l.startswith('XSA_ASSEMBLE ')][0]
    log = dict(kv.split('=', 1) for kv in line.split()[1:] if '=' in kv)
    ref, got = container(index), container(assembled)
    assert set(ref['members']) == set(got['members']), (sorted(ref['members']), sorted(got['members']))
    bad = []
    print('%-4s %14s %14s %s' % ('m', 'single chain', 'assembled', 'equal'))
    for mid in sorted(ref['members']):
        a_, b_ = ref['members'][mid], got['members'][mid]
        eq = a_['data'] == b_['data'] and a_['count'] == b_['count']
        print('%-4d %14d %14d %s' % (mid, len(a_['data']), len(b_['data']), 'YES' if eq else 'NO'))
        if not eq:
            bad.append(mid)
    tail = (ref['n'], ref['k'], ref['r'], ref['flags'], ref['version']) == \
           (got['n'], got['k'], got['r'], got['flags'], got['version'])
    print('tail n=%d k=%d R=%d flags=%d version=%d equal=%s' %
          (got['n'], got['k'], got['r'], got['flags'], got['version'], tail))
    whole = sha256(assembled) == args.pin
    print('%s (b) assembled %d B sha256=%s wall=%.1fs xsa_finish says %s'
          % ('PASS' if (not bad and tail and whole) else 'FAIL', assembled.stat().st_size,
             sha256(assembled), wall, json.dumps(log)))
    assert not bad and tail and whole, 'the assembled container is not the single-chain container'

    # the trailer is the only member source this tool cannot merge: without it the
    # container stops at m13 and does not declare the two absent members
    bare = work/'assembled8.sxi2'
    for p_ in (bare, Path(str(bare) + '.partial')):
        if p_.exists(): p_.unlink()
    r = arm(['taskset', '-c', args.cpus, real.as_posix(), '--assemble', str(bare), str(groups[0]),
             str(groups[1]), '--carry', str(carries[0]), '--carry', str(carries[1])])
    assert r.returncode == 0, (r.stdout + r.stderr).decode(errors='replace')[-2000:]
    eight = container(bare)
    same = all(eight['members'][m]['data'] == ref['members'][m]['data'] for m in (1, 4, 5, 7, 10, 11, 12, 13))
    print('%s (b) WITHOUT --trailer: %d members (m20/m15 absent), %d B, flags=%d (m15+m20 bits cleared), '
          'm1..m13 identical=%s' % ('PASS' if same and eight['flags'] == ref['flags'] & ~(256 | 512) and
                                    sorted(eight['members']) == [1, 4, 5, 7, 10, 11, 12, 13] else 'FAIL',
                                    len(eight['members']), bare.stat().st_size, eight['flags'], same))
    assert same and eight['flags'] == ref['flags'] & ~(256 | 512), 'the trailer-less arm moved a member'

    # -------------------------------------- (c) both files open and answer alike
    out = arm(['taskset', '-c', args.cpus, xsa, 'sxi-info', str(assembled)]).stdout.decode()
    ref_out = arm(['taskset', '-c', args.cpus, xsa, 'sxi-info', str(index)]).stdout.decode()
    assert 'member=20' in out and 'member=15' in out, out
    assert out == ref_out, (out, ref_out)
    print('PASS (c) xsa sxi-info opens the assembled container and prints the same header and members')
    for pat in patterns(raw):
        q = [xsa, 'query', str(assembled), pat, '--count']
        r = [xsa, 'query', str(index), pat, '--count']
        pa = arm(['taskset', '-c', args.cpus] + q)
        pr = arm(['taskset', '-c', args.cpus] + r)
        ta, tr = pa.stdout.decode(errors='replace').strip(), pr.stdout.decode(errors='replace').strip()
        assert pa.returncode == 0 and pr.returncode == 0, (ta, tr, pa.stderr.decode()[-2000:])
        assert ta == tr, (ta, tr)
        print('PASS (c) query --count %r: assembled=%s single=%s' % (pat[:24], ta, tr))

    # ------------------------------------------------------- (d) the refusals
    refusals = []
    def refuse(name, cmd, needle):
        for p in (work/name, Path(str(work/name) + '.partial')):
            if p.exists(): p.unlink()
        r = arm([real.as_posix()] + cmd)
        text = (r.stdout + r.stderr).decode(errors='replace')
        assert r.returncode != 0, text[-2000:]
        line = [l for l in text.splitlines() if needle in l]
        assert line, text[-2000:]
        assert not (work/name).exists() and not Path(str(work/name) + '.partial').exists(), 'a refusal left output'
        print('PASS (d) %s: %s' % (name, line[0].strip()))
        refusals.append(name)
    refuse('refuse.empty.sxi2', ['--assemble', str(work/'refuse.empty.sxi2')], 'at least one group')
    refuse('refuse.runs.sxi2', ['--assemble', str(work/'refuse.runs.sxi2'), str(groups[0]), str(groups[0])],
           'records R=')
    patched = work/'g1.n.sxi2'
    data = bytearray(Path(groups[1]).read_bytes())
    count, = struct.unpack_from('<I', data, 32)
    struct.pack_into('<Q', data, 8, n + 1)
    struct.pack_into('<I', data, 56, header_crc(data, count))
    patched.write_bytes(data)
    assert header_crc(bytearray(Path(groups[1]).read_bytes()), count) == \
           struct.unpack_from('<I', Path(groups[1]).read_bytes(), 56)[0], 'header CRC model'
    refuse('refuse.n.sxi2', ['--assemble', str(work/'refuse.n.sxi2'), str(groups[0]), str(patched)],
           'records corpus extent')
    refuse('refuse.missing.sxi2', ['--assemble', str(work/'refuse.missing.sxi2'),
                                   str(groups[0]), str(work/'no-such-group.sxi2')], 'open group container')
    print('ASSEMBLE_PASS pin=%s cut=%d run_base=%d members=%d m13_repairs=%s'
          % (args.pin, cut, run_base, len(got['members']), log.get('m13_repairs')))
    if not args.work:
        shutil.rmtree(work, ignore_errors=True)
    return 0


def extract_carry(path):
    w = struct.unpack('<%dQ' % (Path(path).stat().st_size // 8), Path(path).read_bytes())
    return dict(n=w[2], row_base=w[3], run_base=w[4], nfix=w[19])


def patterns(raw):
    """Three patterns the corpus contains: the query contract reads a pattern as
    records separated by 0x1e, so each one is a record-local run of corpus bytes."""
    out = []
    with open(raw, 'rb') as f:
        for base, width in ((1000, 24), (31_000_000, 31), (70_000_050, 40)):
            f.seek(base)
            cand = f.read(width)
            for stop in (b'\x1e', b'\n', b'\0'):
                if stop in cand:
                    cand = cand.split(stop)[0]
            if len(cand) >= 12 and b'\n' not in cand:
                out.append(cand.decode('latin-1'))
    assert len(out) == 3, out
    return out


if __name__ == '__main__':
    sys.exit(main())
