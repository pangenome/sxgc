#!/usr/bin/env python3
"""Product naming/ownership boundaries; test the packaged tool, never a prototype."""
import hashlib
import itertools
import json
import os
from pathlib import Path
import random
import resource
import struct
import subprocess
import sys
import tempfile
import zlib

xsa = Path(sys.argv[1]).resolve()
with tempfile.TemporaryDirectory(prefix='typed-naming-') as tmp:
    root = Path(tmp)
    env = dict(os.environ, XDG_CACHE_HOME=str(root/'cache'))
    env.pop('XSA_PFP_TOOLS', None)
    workers = min(4, len(os.sched_getaffinity(0)))

    def run(args, ok=True, **kwargs):
        p = subprocess.run(list(map(str,args)), capture_output=True, text=True, env=env, timeout=120, **kwargs)
        assert (p.returncode == 0) == ok, (args, p.stderr)
        return p

    info = json.loads(run([xsa, 'version', '--json']).stdout)
    assert info['features']['typed_naming']['value'] == 'present'
    base = [xsa, 'build']
    text = (''.join(random.Random(9).choices('ABC', k=8192)) * 24).encode()
    raw = root/'raw'
    raw.write_bytes(text)
    (root/'seps.bin').write_bytes(struct.pack('<4sIII4QIQ', b'XSEP', 1, 0, 1, 1, len(text), 1, 0, 0, 0))
    common = [*base, '--pfp', raw, '--docs-map', root, '-j', workers, '-m', '256M', '-v']
    flags = ['--naming=typed', '--typed-scratch', '256M']
    for flag in ('--agc', '--dataset', '--input'):
        error = run([*base, flag, raw, '-o', root/'bad', *flags], False).stderr.split('error:')[-1]
        assert flag in error and '--naming=typed' in error, error
    for bad, word in [(['--typed-scratch', '1G'], '--typed-scratch requires'),
                      ([*flags,'--vocab=buckets'], '--vocab=buckets')]:
        assert word in run([*common, '-o', root/'bad', *bad], False).stderr.split('error:')[-1]
    # Check each admission axis on its own. Neither refusal leaves a parse
    # workspace behind; the same scratch can be reissued with a sufficient grant.
    refused_cmd = [*common, '-T', root/'typed-scratch', '-o', root/'typed']
    disk = run([*refused_cmd, '--naming=typed'], False).stderr
    assert 'source=pfp-default' in disk and f'grant={2*len(text)} ' in disk
    assert 'typed naming does not fit' in disk and 'build --pfp: typed scan ' not in disk
    ram = run([*refused_cmd, *flags, '-m', '1K'], False).stderr
    assert 'memory_grant=1024' in ram and 'typed naming does not fit' in ram
    assert not list((root/'typed-scratch').glob('*/parse-work'))
    cmds = {}
    for arm in ('shipped','typed'):
        cmds[arm] = [*common, '-T', root/(arm+'-scratch'), '-o', root/arm]
        log = run(cmds[arm] + (flags if arm == 'typed' else [])).stderr
        assert 'PFP_LIFT_TIME ' in log
        assert ('PFP_VOCAB_GATHER ' in log) == (arm == 'shipped')
        assert ('build --pfp: typed name ' in log) == (arm == 'typed')
    assert (root/'shipped').read_bytes() == (root/'typed').read_bytes()
    digest = hashlib.sha256((root/'typed').read_bytes()).hexdigest()
    assert digest == '25582b709f03a9595c943a614bc259157d821c5ef4ef212018b949a8e27460af'
    for args in [cmds['typed'], [*cmds['shipped'], *flags]]:
        assert 'RESUME_REUSE_REFUSED stage=parse field=naming' in run(args,False).stderr
    journal, = (root/'typed-scratch').glob('*/checkpoint.journal')
    lines = journal.read_text().splitlines()
    cached = root/'cache/xsa'/info['bundle']
    tool = cached/'typed_tape'
    h = hashlib.sha256(tool.read_bytes()).hexdigest()
    assert json.loads((cached/'MANIFEST.sha256').read_text())['files']['typed_tape'] == h
    for stage in ('parse', 'vocab'):
        receipt, = (s for s in lines if s.startswith(f'PFP_STAGE\t{stage}\t'))
        assert 'typed_sha256='+h in receipt and 'naming=typed' in receipt
        assert hashlib.sha256(text).hexdigest() in receipt
    # A caller-supplied changed executable must fail the recorded tool hash
    # before it can run or adopt the previous naming result.
    override = root/'override'; override.mkdir()
    alternate = override/'typed_tape'
    alternate.write_text('#!/bin/sh\nexit 37\n'); alternate.chmod(0o700)
    env['XSA_PFP_TOOLS'] = str(override)
    assert 'stage=parse field=typed_sha256' in run([*cmds['typed'], *flags],False).stderr
    del env['XSA_PFP_TOOLS']
    raw.write_bytes(bytes([text[0]^1])+text[1:])
    assert 'RESUME_INPUT_CHANGED stage=parse' in run([*cmds['typed'], *flags],False).stderr
    print('PASS recursive fresh products/unchanged default, mixed-mode refusals, tool and RAW SHA; container', digest)

    # Four occupied digits at each of four levels. Even the depth-3 jobs
    # contain 16 rows and exceed 1 KiB sort charge, so none sort early.
    words = [bytes(w) for w in itertools.product(range(4), repeat=4)] * 4
    random.Random(13).shuffle(words)
    def stream(kind, rows):
        body = bytearray(b'SXGCTT01' + bytes([kind]) + bytes(7))
        for i, word, flags in rows:
            body.extend(struct.pack('<BIHII', flags, 4, int.from_bytes(word[:2], 'big'), i, 0))
            body.extend(word)
        return body + struct.pack('<BQQI', 0, len(words), 4*len(words), zlib.crc32(body))

    deep = root/'deep.tt'; deep.write_bytes(stream(1, ((i,w,1) for i,w in enumerate(words))))
    private = root/'deep-private'; private.mkdir()
    named = root/'deep-named.tt'
    proc = run([tool, 'name', deep, named, private, 1024])
    assert 'partitions=85 sorted_leaves=256 ' in proc.stderr
    order = sorted(enumerate(words), key=lambda pair: pair[1])  # stable ordinals
    assert named.read_bytes() == stream(2, ((i,w,9 if j%4 == 0 else 17) for j,(i,w) in enumerate(order)))
    # At most 9 pending ancestor siblings, 4 new bins, 1 source. Each
    # stream has at most one partial tail; the source may hold one extra
    # part of already-routed rows. All other full parts hold 53 rows.
    _, peak, refused = struct.unpack('<3Q', (private/'segments.stats').read_bytes())
    assert 0 < peak <= 1024//53 + 1 + 14 and refused == 0, peak
    print(f'PASS four-level DFS stable named bytes; live-path peak={peak} bound=34')

    # With 1 KiB segments, 32 nonterminal 32-byte LocatedRecords per
    # segment. Exceed the real path limit without requiring 32k open FDs.
    raw.write_bytes(b','*((1<<20)+20))
    private = root/'scan-private'; private.mkdir()
    scan = root/'scan.tt'
    run([tool, 'scan', raw, scan, private, 1024])
    private = root/'name-private'; private.mkdir()
    name = [tool, 'name', scan, root/'named.tt', private, 1024, root/'refs']
    def narrow_fds():
        _,hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        resource.setrlimit(resource.RLIMIT_NOFILE, (128, hard))
    assert 'RLIMIT_NOFILE need=288 limit=128' in run(name,False,preexec_fn=narrow_fds).stderr
    env['XSA_TYPED_MAX_LIVE_SEGMENTS']='32768'
    assert 'typed live segment paths requested=32769 limit=32768' in run(name,False).stderr
    assert struct.unpack('<3Q',(private/'segments.stats').read_bytes()) == (32768,32768,32769)
    del env['XSA_TYPED_MAX_LIVE_SEGMENTS']
    print('PASS live-path guard before segment 32769; descriptor headroom refused independently')
