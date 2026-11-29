#!/usr/bin/env python3
"""CLI smoke test (not part of construction). Usage: build_pfp.py PATH/TO/xsa"""
import os
from pathlib import Path
import struct
import subprocess as sp
import sys
import tempfile

xsa = str(Path(sys.argv[1]).resolve())
with tempfile.TemporaryDirectory() as directory:
    d = Path(directory)
    raw, index, scratch = d/'corpus', d/'index', d/'scratch dir'
    scratch.mkdir()
    # The map covers a longer stream than the input. The 0x1e inside the
    # first document must NOT create another boundary.
    text = (b'banana\x1e bandana\x00\n'*140) + b'banana'
    raw.write_bytes(text)
    cuts = [0,777,len(text)+5]
    (d/'seps.bin').write_bytes(struct.pack('<4sIII4Q',b'XSEP',1,1,64,3,len(text)+9,1,0)
                                +struct.pack('<3IQ',0,cuts[1],cuts[2]-cuts[1],0))
    cmd = [xsa,'build','--pfp',raw,'--docs-map',d,'-T',scratch,'-o',index,'-j','1']
    def run(argv,ok=True):
        p = sp.run(argv,capture_output=True,timeout=60)
        assert (p.returncode==0)==ok,(p.returncode,p.stdout,p.stderr)
        return p
    assert b'xsa build --pfp' in run([xsa,'build','--help']).stdout
    assert b'xsa build --pfp' in run([xsa,'build','--pfp','--help']).stdout
    for old in ('build-pfp','build-stream'):
        assert b'use `xsa build --pfp`' in run([xsa,old,*cmd[3:]],False).stderr
    for other in ('--bin','--tape','--agc','--fasta','--fastq','--selftest'):
        assert b'mutually exclusive' in run([xsa,'build',other,*cmd[2:]],False).stderr
    assert b'not allowed' in run([*cmd,'--input',raw],False).stderr
    # Without --pfp the raw and genomic forms still go to their original parsers.
    assert b'need --scratch' in run([xsa,'build','--input',raw],False).stderr
    # The genomic source route was REMOVED with the interpreter it ran: the
    # numbered adapter refusal names it and states that nothing was written.
    refused = run([xsa,'build','--fasta',raw],False).stderr
    assert b'INPUT_ADAPTER_REFUSED' in refused and b'NOTHING WAS WRITTEN' in refused, refused
    assert not index.exists() and not list(scratch.iterdir())
    # -K/--bands selects the band-parallel route. A stream this small cannot be
    # split into two groups on the m1 block grid, so the build must refuse with
    # the numbers it did the splitting with and leave nothing behind.
    assert b'1..64 bands' in run([*cmd, '-K', '0'], False).stderr
    small = [xsa, 'build', '--pfp', raw, '--docs-map', d, '-T', scratch, '-o', d/'bands', '-j', '1', '-K', '2']
    quality = run(small, False).stderr
    assert b'build --pfp: ' in quality and b'band' in quality, quality
    assert not (d/'bands').exists() and not list(scratch.iterdir())
    build = run(cmd)
    assert not build.stdout and not build.stderr, (build.stdout,build.stderr)
    first = index.read_bytes()
    assert first[:4]==b'SXI2' and int.from_bytes(first[4:8],'little')==10
    table = {r[0]:r for r in struct.iter_unpack('<IIQQQQ',first[-400:])}
    assert list(table)==[1,4,5,7,10,11,12,13,15,20] and table[15][4]==2
    assert int.from_bytes(first[table[20][2]+168:table[20][2]+176],'little')==1
    result=run([xsa,'query',index,'--count','banana']).stdout
    assert str(text.count(b'banana')).encode() in result,result
    run(cmd,False); assert index.read_bytes()==first  # atomic no overwrite
    index.unlink()
    team = str(min(2,len(os.sched_getaffinity(0))))
    second = run([xsa,'build','--input',raw,'--scratch',scratch,'--pfp',
                  '--docs-map',d,'--output',index,'--threads',team,'-v'])
    assert b'PFP_PARSE' in second.stderr and b'trigger_scans=1' in second.stderr and b'PFP_ROWS' in second.stderr
    assert index.read_bytes()==first  # deterministic across sort workers
    index.unlink(); raw.write_bytes(bytes(range(256)))
    assert b'256' in run(cmd,False).stderr and not index.exists()
    raw.write_bytes(text)
    assert b'workspace' in run([*cmd, '-m', '1K'],False).stderr and not index.exists()
    # A downstream map error must cancel the other workers, not publish a short stream.
    (d/'seps.bin').write_bytes(b'bad map')
    run(cmd,False); assert not index.exists()
    assert not list(scratch.iterdir()) and not list(d.glob('.xsa-publish-*'))
print('build --pfp: query, document boundaries, deterministic bytes and error cleanup passed')
