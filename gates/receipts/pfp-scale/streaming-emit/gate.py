#!/usr/bin/env python3
"""Same row bytes into the existing --from-rows ABI and the qualification fold."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import struct
import subprocess as sp
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[3] / 'xsa/tests'))
from stream_finish_seam import finite_rows, seam_texts
from typed_fixture import named_tape, expand

PIN = 'ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c'
ENV = dict(os.environ, XSA_SA_STRIDE='6', OMP_NUM_THREADS='4', XSA_PFP_KEEP_COLUMNS='1')


def directory(path):
    with path.open('rb') as f:
        assert f.read(8) == b'SXI2\x0a\0\0\0'
        f.seek(32)
        count, = struct.unpack('<I', f.read(4))
        f.seek(-40 * count, 2)
        entries = list(struct.iter_unpack('<IIQQQQ', f.read()))
        assert len(entries) == count and len({e[0] for e in entries}) == count
        return {mid: (codec, off, size, n, crc) for mid, codec, off, size, n, crc in entries}


def parts(path, start, n):
    with path.open('rb') as f:
        f.seek(start)
        while n:
            data = f.read(min(1 << 20, n))
            assert data
            yield data
            n -= len(data)


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def compare(expected, actual):
    a, b = directory(expected), directory(actual)
    assert a == b, (a, b)
    for mid in (1, 5, 11, 12, 13, 15):
        codec, off, size, n, _ = a[mid]
        sha = hashlib.sha256()
        for left, right in zip(parts(expected, off, size), parts(actual, off, size), strict=True):
            assert left == right, (mid, sha.hexdigest())
            sha.update(left)
        print(f'member={mid} codec={codec} bytes={size} count={n} sha256={sha.hexdigest()} cmp=exact')
    sp.run(['cmp', expected, actual], check=True)
    print(f'container={actual.name} bytes={actual.stat().st_size} sha256={digest(actual)} cmp=exact', flush=True)


def timed(name, command, data, trailer=()):
    sha = hashlib.sha256()
    # Two consecutive producer walks (not tee timing, not a row spool); the row
    # digests include no trailer. /usr/bin/time meters only the consumer child.
    with open(name+'.log', 'wb') as log, sp.Popen(['/usr/bin/time', '-o', name+'.time', '-f',
            'wall=%e user=%U system=%S maxrss_KiB=%M', *command], stdin=sp.PIPE, stderr=log, env=ENV) as proc:
        for block in data:
            sha.update(block)
            proc.stdin.write(block)
        for block in trailer:
            proc.stdin.write(block)
        proc.stdin.close()
        assert proc.wait()==0, name+'.log'
    print(f'{name} row43_sha256={sha.hexdigest()} {Path(name+".time").read_text().strip()}', flush=True)
    return sha.digest()


def gate(args):
    a = args
    a.work.mkdir()
    os.chdir(a.work)
    hist = Path('hist')
    if a.raw:
        assert a.raw.stat().st_size == 100000503 and digest(a.index) == PIN
        cols = Path('columns'); cols.mkdir()
        for name in ('phrases.ref','parse.u64','inverse','vocab','histogram'):
            shutil.copyfile(a.columns / name, cols / name)
        shutil.copyfile(cols/'histogram', hist)
        def rows(label):
            cmd = [a.native/'pfp_rows', a.raw, cols, '4', '1073741824', '200001006']
            with open(label+'.rows.log', 'wb') as log, sp.Popen(cmd, stdout=sp.PIPE, stderr=log, env=ENV) as p:
                while block := p.stdout.read(1 << 20):
                    yield block
                assert p.wait()==0
        index, xsep = a.index, a.xsep
    else:
        text = seam_texts()[0] + seam_texts()[0][200:600] + b'aaa'
        typed = Path('synthetic.named'); typed.write_bytes(named_tape(text))
        frames, inversions = expand(typed.read_bytes())
        assert inversions and frames == b''.join(finite_rows(text))
        print(f'TT01 named_bytes={typed.stat().st_size} equal_key_ordinal_descents={inversions} raw_SA_oracle=exact')
        def rows(label):
            yield frames
        Path('raw').write_bytes(text)
        starts = [0, *range(3, len(text), 37)]
        deltas = [s-p for s,p in zip(starts, [0,*starts[:-1]])]
        xsep = Path('seps.bin'); grid = 9; anchors = starts[::grid]
        xsep.write_bytes(struct.pack('<4sIII4Q', b'XSEP',1,0,grid,len(starts),len(text),len(anchors),0)
                         +struct.pack(f'<{len(deltas)}I', *deltas)+struct.pack(f'<{len(anchors)}Q', *anchors))
        hist.write_bytes(struct.pack('<256Q', *(text.count(c) for c in range(256))))
        index = Path('public')
        sp.run([a.xsa, 'build','--pfp','raw','--docs-map','.', '-T','scratch','-o',index,
                '-m','256M','-j','4'], check=True, env=ENV, stderr=open('public.log','wb'))
    m = directory(index); m20 = Path('m20')
    with m20.open('wb') as out:
        out.writelines(parts(index,m[20][1],m[20][2]))
    def trailer():
        yield struct.pack('<Q',m[20][2]); yield from parts(index,m[20][1],m[20][2])
        yield struct.pack('<QQ',m[15][3],m[15][2]); yield from parts(index,m[15][1],m[15][2])
    sha = timed('reference',[a.native/'xsa_finish','--from-rows',hist,'reference-tmp','reference'],rows('reference'),trailer())
    sp.run(['cmp','reference',index], check=True)
    for packet in ([65536] if a.raw else [1,113,65536]):
        name = f'probe-{packet}'
        command = [a.emit,hist,xsep,m20,name+'-tmp',name,str(packet)]
        assert timed(name,command,rows(name)) == sha
        compare(index,Path(name))
    if not a.raw:
        command[-2]='invalid'
        for data in (frames[:-1], frames+b'!', bytes(12)+frames[12:]):
            p = sp.run(command, input=data, env=ENV, capture_output=True)
            assert p.returncode and not Path('invalid').exists()
            Path('invalid.partial').unlink(missing_ok=True)
        print('truncated/extra/invalid sentinel: refused without publication')


if __name__ == '__main__':
    if not __debug__:
        sys.exit('gate requires assertions')
    p=argparse.ArgumentParser(description=__doc__)
    for arg in ('work','emit','native','xsa','raw','columns','index','xsep'):
        p.add_argument('--'+arg, type=lambda v: Path(v).resolve(), required=arg in ('work','emit','native'))
    a=p.parse_args()
    if a.raw and not all((a.columns,a.index,a.xsep)) or not a.raw and not a.xsa:
        p.error('supply --xsa for synthetic, or --raw --columns --index --xsep for the 100 MB pin')
    gate(a)
