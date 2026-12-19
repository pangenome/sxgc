#!/usr/bin/env python3
"""CLI smoke test (not part of construction). Usage: build_pfp.py PATH/TO/xsa"""
import hashlib
import os
from pathlib import Path
import struct
import subprocess as sp
import sys
import tempfile

xsa = str(Path(sys.argv[1]).resolve())


def no_publish_residue(root):
    """Publication is still atomic: no staging directory ever survives."""
    return not list(Path(root).glob('.xsa-publish-*'))


def scratch_shape(parent):
    """The retained scratch is keyed directories only: one per plan, each carrying
    its journal. Anything else (a stray file, a .part, a staging dir) fails here."""
    entries = sorted(p.name for p in Path(parent).iterdir())
    assert all(e.startswith('.xsa-pfp-') for e in entries), entries
    return len(entries)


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
    def run(argv,ok=True,env=None):
        p = sp.run(argv,capture_output=True,timeout=60,env=env)
        assert (p.returncode==0)==ok,(p.returncode,p.stdout,p.stderr)
        return p
    assert b'xsa build --pfp' in run([xsa,'build','--help']).stdout
    assert b'xsa build --pfp' in run([xsa,'build','--pfp','--help']).stdout
    assert b'mutually exclusive' in run([xsa,'build','--dataset',d,'--tape','-o',d/'bad'],False).stderr
    for old in ('build-pfp','build-stream'):
        assert b'use `xsa build --pfp`' in run([xsa,old,*cmd[3:]],False).stderr
    for other in ('--bin','--tape','--agc','--fasta','--fastq','--selftest'):
        assert b'mutually exclusive' in run([xsa,'build',other,*cmd[2:]],False).stderr
    assert b'not allowed' in run([*cmd,'--input',raw],False).stderr
    # Without -o an --input spelling still reaches the legacy chain, which needs --scratch.
    assert b'need --scratch' in run([xsa,'build','--input',raw],False).stderr
    # The genomic source route was REMOVED with the interpreter it ran: the
    # numbered adapter refusal names it and states that nothing was written.
    refused = run([xsa,'build','--fasta',raw],False).stderr
    assert b'INPUT_ADAPTER_REFUSED' in refused and b'NOTHING WAS WRITTEN' in refused, refused
    assert not index.exists() and not list(scratch.iterdir())
    # --shards selects the shard-parallel route (-K/--bands is the deprecated
    # spelling of it and warns once). A stream this small cannot be split into two
    # groups on the m1 block grid, so the build must refuse with the numbers it did
    # the splitting with and leave nothing behind.
    assert b'1..=256 shards' in run([*cmd, '--shards', '0'], False).stderr
    assert b'--bands/-K is now --shards' in run([*cmd, '-K', '0'], False).stderr
    small = [xsa, 'build', '--pfp', raw, '--docs-map', d, '-T', scratch, '-o', d/'bands', '-j', '1', '-K', '2']
    quality = run(small, False).stderr
    assert b'build --pfp: ' in quality and b'retired legacy row pipe' in quality, quality
    assert not (d/'bands').exists() and no_publish_residue(d) and scratch_shape(scratch) == 0
    # The legacy/raw fallback is retired: explicit legacy selectors are refused
    # by name for raw builds rather than silently switching routes.
    for flags, text in (
        (['--shards', '1'], b'--shards/--bands'),
        (['--scanners', '2'], b'--scanners'),
        (['--consumers', '1'], b'--consumers'),
        (['--naming=typed'], b'--naming=typed'),
    ):
        bad = run([xsa, 'build', raw, '--docs-map', d, '-T', scratch,
                   '-o', d/'refused', '-j', '1', *flags], False).stderr
        assert b'retired legacy row pipe' in bad and text in bad, (flags, bad)
        assert not (d/'refused').exists() and no_publish_residue(d)
    bad = run([xsa, 'build', raw, '--docs-map', d, '-T', scratch,
               '-o', d/'refused', '-j', '1', '--range-summaries'], False).stderr
    assert b'--range-summaries' in bad, bad
    assert not (d/'refused').exists() and no_publish_residue(d)
    for mode in ('bucket', 'profile', 'direct'):
        bad = run([xsa, 'build', raw, '--docs-map', d, '-T', scratch,
                   '-o', d/'refused', '-j', '1'],
                  False, env=dict(os.environ, XSA_M20_LOOKUPS=mode)).stderr
        assert b'XSA_M20_LOOKUPS' in bad and b'retired legacy row pipe' in bad, (mode, bad)
    assert not list(scratch.iterdir())
    build = run(cmd)
    assert not build.stdout and not build.stderr, (build.stdout,build.stderr)
    first = index.read_bytes()
    # The ordinary product build no longer needs --pfp: PFP is the default route
    # and --pfp is the accepted compatibility spelling.  Same exact bytes.
    plain_scratch = d/'plain-scratch'
    plain_scratch.mkdir()
    plain_index = d/'plain-index'
    plain = run([xsa, 'build', raw, '--docs-map', d, '-T', plain_scratch,
                 '-o', plain_index, '-j', '1'])
    assert not plain.stdout and not plain.stderr, (plain.stdout, plain.stderr)
    assert plain_index.read_bytes() == first
    # The old XSA_BUILD_RANGE_FRAGMENTS=0 opt-out is gone: setting a stale env
    # cannot switch the raw build off the fast stack and produces the same bytes.
    optout_scratch = d/'optout-scratch'
    optout_scratch.mkdir()
    optout_index = d/'optout-index'
    run([xsa, 'build', raw, '--docs-map', d, '-T', optout_scratch,
         '-o', optout_index, '-j', '1'],
        env=dict(os.environ, XSA_BUILD_RANGE_FRAGMENTS='0'))
    assert optout_index.read_bytes() == first
    optout_journal = next(optout_scratch.glob('.xsa-pfp-*/checkpoint.journal')).read_text()
    assert 'range_native=fragments' in optout_journal and 'unit=range-fragment' in optout_journal
    # The shape and actual backing are build diagnostics, not product bytes.
    journal = next(scratch.glob('.xsa-pfp-*/checkpoint.journal')).read_text()
    forced = os.getenv('XSA_FINISH_CHI_BUCKETS')
    shape = 'bucket' if forced and int(forced) else 'bitmap'
    choice = 'buckets' if shape == 'bucket' else 'resident'
    reason = ('forced_' + choice) if forced is not None else 'footprint_fits_grant'
    assert 'XSA_SHAPE site=vocab choice=resident ' in journal
    rf = next(scratch.glob('.xsa-pfp-*/range-fragment-work/range-fragment'))
    assert 'range_native=fragments' in journal and 'unit=range-fragment' in journal
    if forced is not None:
        line, = [s for s in journal.splitlines() if s.startswith('XSA_SHAPE site=chi ')]
        fields = dict(x.split('=', 1) for x in line.split()[1:])
        assert fields['choice'] == choice and fields['reason'] == reason, line
        assert int(fields['footprint']) == (len(text)+1+7)//8
        assert int(fields['sequential_footprint']) == int(fields['buffer_bytes']) + int(fields['spool_estimate'])
    else:
        writer = (rf / 'full' / 'range.0' / 'writer.stderr').read_text()
        assert 'XSA_FINISH_CHI_BITMAP ' in writer and 'storage=fragment' in writer
        assert 'XSA_FINISH_WRITER_MODE mode=chi-only' in writer, writer[-2000:]
        assert not list(rf.rglob('group')), 'range-native writer produced a group container'
        journal_text = (rf / 'journal.json').read_text()
        assert '"writer_mode": "chi-only"' in journal_text
        assert '"tail_contract": "xsa-range-tail-v2"' in journal_text
        assert (rf / 'full' / 'range.0' / 'tail').read_bytes()[:8] == b'XSAFRGT2'
        assemble = (rf / 'logs' / 'assemble.stderr').read_text()
        for token in ('XSA_CHI_UNION_SORTED', 'BOUNDARY_FULL_M5', 'BOUNDARY_FULL_CONTAINER_WRITTEN'):
            assert token in assemble, (token, assemble[-2000:])
        stages = (rf / 'logs' / 'stages.stderr').read_text()
        assert stages.count('RANGE_FRAG_ROUTE_BUILD builds=1') == 1
        assert stages.count('RANGE_FRAG_ROUTE_PHASES view_s=') == 1
        for token in ('PFP_VIEW_PHASES ', 'PFP_RADIX_PHASES ',
                      'RANGE_FRAG_PLAN_PHASES ', 'RANGE_FRAG_SESSION_PHASES '):
            assert token in stages, token
    ctx = (rf / 'full' / 'range.0' / 'context.stderr').read_text()
    assert 'SIDEBAND_TIME' in ctx and 'text_at_calls=0' in ctx
    assert not list(scratch.rglob('rows.*')) and not list(scratch.rglob('sideband.*'))
    assert not list(scratch.rglob('*.transport')) and not list(scratch.rglob('*.runs'))
    assert first[:4]==b'SXI2' and int.from_bytes(first[4:8],'little')==10
    table = {r[0]:r for r in struct.iter_unpack('<IIQQQQ',first[-400:])}
    assert list(table)==[1,4,5,7,10,11,12,13,15,20] and table[15][4]==2
    assert int.from_bytes(first[table[20][2]+168:table[20][2]+176],'little')==1
    result=run([xsa,'query',index,'--count','banana']).stdout
    assert str(text.count(b'banana')).encode() in result,result
    # RESUME.md's contract, on this route: reissuing the IDENTICAL command against
    # the same scratch adopts what the filesystem proves - byte-identical product,
    # and no new scratch entry (adoption is not a second build).
    entries = sorted(scratch.iterdir())
    again = run([*cmd, '-v'])
    assert b'BUILD_ALREADY_DONE' in again.stderr, again.stderr
    assert again.stderr.count(b'RESUME_ADOPT stage=') == 4, again.stderr
    assert b'RESUME_ADOPT stage=vocab ' in again.stderr
    assert index.read_bytes() == first
    assert sorted(scratch.iterdir()) == entries, 'a no-work resume grew the scratch'
    cols = entries[0]/'columns'
    vocab = cols/'vocab'
    expected_vocab = vocab.read_bytes()
    digest = hashlib.sha256(expected_vocab).hexdigest()
    import struct as _struct
    k = _struct.unpack_from('<Q', (cols/'typemeta').read_bytes(), 8)[0]
    assert f'PFP_VOCAB k={k} bytes={len(expected_vocab)} sha={digest}' in (entries[0]/'checkpoint.journal').read_text()
    # Explicit XSA_M20_LOOKUPS is a retired legacy raw selector (refused by name).
    # A switch of naming implementation must exercise it, not adopt the other
    # arm's receipt. Within an arm, normal resume semantics are unchanged.
    log = run([*cmd, '--naming=hash-split', '-v']).stderr
    assert b'naming=hash-split ' in log and b'PFP_HASH_SPLIT types=' in log and index.read_bytes() == first, log
    assert b'PFP_CHILD_USAGE stage=pfp_parse ' in log
    assert b'RESUME_ADOPT stage=parse ' in run([*cmd, '--naming=hash-split', '-v']).stderr
    log = run([*cmd, '-v']).stderr
    assert b'naming=msd_radix ' in log and index.read_bytes() == first, log
    assert b'--naming expects hash-split' in run([*cmd, '--naming=invalid'],False).stderr
    # Switch the writer on already-banked columns, then switch it back. Neither
    # arm may silently adopt the other arm's vocab; both publish exactly it.
    bucket = run([*cmd, '--vocab=buckets', '-m', '2G', '-v']).stderr
    assert b'XSA_SHAPE site=vocab choice=buckets ' in bucket and b'reason=forced_buckets' in bucket
    assert b'PFP_VOCAB_BUCKETS ' in bucket and vocab.read_bytes() == expected_vocab, bucket
    assert b'RESUME_ADOPT stage=vocab ' in run([*cmd, '--vocab=buckets', '-v']).stderr
    assert b'PFP_VOCAB_GATHER ' in run([*cmd, '-v']).stderr and vocab.read_bytes() == expected_vocab
    assert b'--vocab expects buckets' in run([*cmd, '--vocab=invalid'],False).stderr
    # A correct-size but corrupt type table is never adopted as an input.
    vocab.write_bytes(expected_vocab[:-1]+bytes([expected_vocab[-1]^1]))
    refused = run([*cmd, '-v'], False)
    assert b'RESUME_REUSE_REFUSED stage=vocab field=output_sha256' in refused.stderr
    assert vocab.read_bytes() != expected_vocab and index.read_bytes() == first
    vocab.write_bytes(expected_vocab)  # explicit operator repair, not a silent replay
    # Adoption must not become "accept whatever is at -o": a different file there
    # is REFUSED, not adopted and not overwritten.
    index.write_bytes(first[:-1])
    foreign = run(cmd, False)
    assert b'output exists' in foreign.stderr, foreign.stderr
    assert index.stat().st_size == len(first) - 1
    index.write_bytes(first)
    index.unlink()
    team = str(min(2,len(os.sched_getaffinity(0))))
    # --no-resume is the one way to ask for the stages again: it discards this
    # build's checkpoint and its stage outputs and rebuilds from zero.
    second = run([xsa,'build','--input',raw,'--scratch',scratch,'--pfp',
                  '--docs-map',d,'--output',index,'--threads',team,'-v','--no-resume'])
    assert b'RESUME_DISCARDED' in second.stderr, second.stderr
    assert b'PFP_PARSE' in second.stderr and b'trigger_scans=1' in second.stderr and b'RANGE_FRAG_RANGE_RECORDED' in second.stderr
    assert index.read_bytes()==first  # deterministic across sort workers
    # A changed input is refused BY NAME and its stale product is never adopted.
    index.unlink()
    raw.write_bytes(bytes(range(256)))
    changed = sp.run([*cmd, '-v'], capture_output=True, timeout=120)
    assert b'RESUME_INPUT_CHANGED' in changed.stderr, changed.stderr
    assert str(raw).encode() in changed.stderr or b'seps.bin' in changed.stderr, changed.stderr
    assert not index.exists() or index.read_bytes() != first, 'stale product adopted after the input changed'
    index.unlink(missing_ok=True)
    raw.write_bytes(text)
    assert b'workspace' in run([*cmd, '-m', '1K', '--no-resume'],False).stderr and not index.exists()
    # A downstream map error must cancel the other workers, not publish a short stream.
    (d/'seps.bin').write_bytes(b'bad map')
    run(cmd,False); assert not index.exists()
    assert no_publish_residue(d)
    # ONE keyed directory even though two plans were built here (this command and
    # the -K 2 one): the scratch key hashes the corpus and its map ONLY, never -m,
    # -j, the band count or the output path, because none of those changes a byte
    # of parse or rank. Sharing one directory is what lets a K change adopt the
    # banked front half instead of re-parsing it - the test asserted the old
    # key-per-band-count contract and was stale once that changed.
    assert scratch_shape(scratch) == 1, sorted(p.name for p in scratch.iterdir())
    keyed = [p for p in scratch.iterdir() if p.is_dir()]
    assert all((p/'checkpoint.journal').is_file() for p in keyed), sorted(str(p) for p in keyed)
print('build --pfp: query, document boundaries, deterministic bytes, error cleanup and resume adoption passed')
