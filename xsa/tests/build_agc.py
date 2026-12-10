#!/usr/bin/env python3
"""Native AGC build and independent flat-file control. Usage: build_agc.py PATH/TO/xsa"""
import hashlib
import os
from pathlib import Path
import re
import struct
import subprocess as sp
import sys
import tempfile
import time

# Deliberate pin: changing it for a format, member layout or byte-changing default (e.g. m11 stride) is a decision, not a fix for a red test.
RAW_PIN = 'db1275738f3fbd7124ec0780f94e99609350f85b9eb11faeddd136f7b2118de7'
PIN = 'e793a5137bf788b1cd4c5b75c8b64375c59797390de63ea08c22d598de01ac76'
ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / 'agc2flat/tests/data/two-contigs.agc'
XSA = Path(sys.argv[1]).resolve()
ENV = os.environ.copy()
ENV.pop('XSA_SA_STRIDE', None)  # test the default encoded by the pin


def run(argv, *, ok=True, timeout=60):
    r = sp.run(argv, capture_output=True, text=True, env=ENV, timeout=timeout)
    assert (r.returncode == 0) == ok, (argv, r.returncode, r.stdout, r.stderr)
    return r


start = time.monotonic()
with tempfile.TemporaryDirectory() as tmp:
    d = Path(tmp)
    direct, control = d/'direct.sxi2', d/'control.sxi2'
    opts = ['-j', '1', '-m', '256M', '--shards', '1']
    cmd = [XSA, 'build', '--agc', FIXTURE, '-T', d/'scratch', '-o', direct, *opts, '-v']
    first = run(cmd)
    assert 'AGC_ADAPTER ' in first.stderr and 'corpus_bytes=45' in first.stderr, first.stderr

    # This is the OLD, manual route: frame the forward records, then derive
    # starts from the flat bytes, independently of the native XSEP writer.
    flat = d/'flat.bin'
    run(['cargo', 'run', '--release', '--offline', '--locked', '--quiet',
         '--manifest-path', ROOT/'agc2flat/Cargo.toml', '-j', '4',
         '--target-dir', ROOT/'xsa/target', '--', FIXTURE, '-o', flat], timeout=240)
    records = flat.read_bytes().split(b'\x1e')
    assert records.pop() == b''
    assert list(map(len, records)) == [32, 13]
    raw = b''.join(records)
    starts, deltas, pos, prev = [], [], 0, 0
    for record in records:
        starts.append(pos)
        deltas.append(pos - prev)
        prev, pos = pos, pos + len(record)
    docs = len(starts)
    seps = (struct.pack('<4sIII4Q', b'XSEP', 1, 0, 1, docs, len(raw), docs, 0)
            + struct.pack(f'<{docs}I', *deltas) + struct.pack(f'<{docs}Q', *starts))
    (d/'corpus.bin').write_bytes(raw)
    (d/'seps.bin').write_bytes(seps)
    run([XSA, 'build', '--pfp', '--input', d/'corpus.bin', '--docs-map', d,
         '-T', d/'control-scratch', '-o', control, *opts])
    assert hashlib.sha256(control.read_bytes()).hexdigest() == RAW_PIN
    # Independent name source: the FASTA used to make the two-contig archive.
    names = [line[1:] for line in (FIXTURE.parent/'sample.fa').read_bytes().splitlines()
             if line.startswith(b'>')]
    (d/'names.tsv').write_bytes(b''.join(str(i).encode() + b'\t' + name + b'\n'
                                       for i, name in enumerate(names)))
    named_control = d/'named-control.sxi2'
    run([XSA, 'build', '--pfp', d/'corpus.bin', '--docs-map', d,
         '-T', d/'control-scratch', '-o', named_control, *opts])
    assert direct.read_bytes() == named_control.read_bytes(), 'AGC and named manual containers differ'
    assert hashlib.sha256(control.read_bytes()).hexdigest() == RAW_PIN, 'resume changed a published inode'
    digest = hashlib.sha256(direct.read_bytes()).hexdigest()
    assert digest == PIN, digest
    stats = run([XSA, 'stats', '--sxi', direct]).stdout
    # m15 counts contigs; header n is the 45 corpus bytes PLUS the virtual END.
    assert re.search(r'^member=15 count=2 ', stats, re.M), stats
    assert re.search(r'^member=16 count=2 bytes=48 ', stats, re.M), stats
    assert re.search(r'^n\s+= 46$', stats, re.M), stats

    for flag, value in [('--docs-map', d), ('--input', d/'corpus.bin')]:
        refusal = run([*cmd, flag, value], ok=False).stderr
        diagnostic = refusal.split('error:')[-1]
        assert '--agc' in diagnostic and flag in diagnostic, refusal
    for flag in ['--fasta', '--fastq']:
        refusal = run([XSA, 'build', flag, FIXTURE, *opts], ok=False).stderr
        assert 'INPUT_ADAPTER_REFUSED' in refusal and 'not yet ported' in refusal, refusal
        assert '--fasta' in refusal and '--fastq' in refusal and '--agc' not in refusal, refusal

    journal, = (d/'scratch').glob('.xsa-pfp-*/checkpoint.journal')
    before = journal.read_bytes()
    assert b'PFP_STAGE\tparse\t' in before
    again = run(cmd).stderr
    for stage in ['agc', 'parse', 'rank', 'emit']:
        assert f'RESUME_ADOPT stage={stage} ' in again, again
    assert 'BUILD_ALREADY_DONE' in again and 'AGC_ADAPTER ' not in again, again
    # Adoption does not rewrite receipts, but every launch (even a complete
    # adoption) records its checked binary identity. Require that precise delta.
    identities = [line for line in before.splitlines(keepends=True) if line.startswith(b'XSA_IDENTITY ')]
    assert len(identities) == 1 and before.startswith(identities[0]) and identities[0].endswith(b'\n')
    assert journal.read_bytes() == before + identities[0], 'adoption must append exactly its original identity line'
    assert hashlib.sha256(direct.read_bytes()).hexdigest() == PIN

print(f'build --agc: manual identity, stats (2 contigs, n=46), conflicts and resume passed; '
      f'sha256={PIN} wall_s={time.monotonic() - start:.3f}')
