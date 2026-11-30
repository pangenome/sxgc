#!/usr/bin/env python3
"""REQUIREMENTS §2.2/§2.3/§2.4 gate: `--exclude-doc-source` (DOCUMENT exclusion).

    usage: doc_exclusion_gate.py XSA [WORKDIR]

Builds a 3-document container whose document 0 contains the SAME 300-byte
passage twice and whose documents 1 and 2 contain it once each, then queries the
passage with the four exclusion combinations and asserts:

  (a) one document holds a repeated passage (two copies of P in doc 0);
  (b) support(none)=4, support(--exclude-source)=3,
      support(--exclude-doc-source)=2 (= the occurrences OUTSIDE the source
      document), support(both)=2; the row names the exclusion in flag bits 2/5;
  (c) neither flag implies the other: 3 != 2, and each differs from 4;
  (d) the journal carries a distinct field for each flag.
"""
import json
import os
import random
import struct
import subprocess as sp
import sys
import tempfile

XSA = os.path.abspath(sys.argv[1])
WORK = sys.argv[2] if len(sys.argv) > 2 else None
FAILED = []


def check(ok, what):
    print(('PASS ' if ok else 'FAIL ') + what)
    if not ok:
        FAILED.append(what)


def run(argv, ok=True, timeout=300):
    p = sp.run(argv, capture_output=True, timeout=timeout,
               env=dict(os.environ, XSA_CONSULT_STRICT='0'))
    if ok != (p.returncode == 0):
        raise SystemExit('UNEXPECTED rc=%d for %r\n%s\n%s'
                         % (p.returncode, argv, p.stdout[-3000:], p.stderr[-3000:]))
    return p


def rows(path):
    b = open(path, 'rb').read()
    assert b[:8] == b'XSACONS1', b[:8]
    ver = struct.unpack_from('<I', b, 8)[0]
    assert ver == 3, ver
    o = 16
    out = []
    while o < len(b):
        nsym, ctxlen, flags, doc, off, width, eof = struct.unpack_from('<IHHQQQQ', b, o)
        o += 40
        pairs = [struct.unpack_from('<BQ', b, o + 9 * i) for i in range(nsym)]
        o += 9 * nsym
        docid, base, depth = struct.unpack_from('<QQQ', b, o)
        o += 24
        out.append(dict(ctxlen=ctxlen, flags=flags, doc=doc, off=off, width=width,
                        eof=eof, pairs=pairs, docid=docid, base=base, depth=depth))
    return out


def field(journal, key):
    val = None
    for line in open(journal, 'rb').read().decode().splitlines():
        for tok in line.split():
            if tok.startswith(key + '='):
                val = tok.split('=', 1)[1]
    return val


def main():
    tmp = WORK or tempfile.mkdtemp(prefix='docx-')
    os.makedirs(tmp, exist_ok=True)
    d = tmp
    rnd = random.Random(7)
    P = bytes(c if c != 0x1e else 0x1d for c in rnd.randbytes(300))
    docs = [b'HEAD' + P + b'BBBB' + P + b'CCCC',
            b'DDDD' + P + b'EEEE',
            b'FFFF' + P + b'GGGG']
    # 0x1E frames every in-text document start (the separator-framing law)
    text = docs[0] + b'\x1e' + docs[1] + b'\x1e' + docs[2]
    starts = [0, len(docs[0]) + 1, len(docs[0]) + 1 + len(docs[1]) + 1]
    check(text.count(P) == 4, '(a) the passage occurs 4 times: 2 inside doc 0, 1 in doc 1, 1 in doc 2')
    raw = os.path.join(d, 'corpus')
    open(raw, 'wb').write(text)
    # the XSEP v1 map: 48-byte header, u32 delta per doc, one u64 anchor (start[0])
    hdr = struct.pack('<4sIII4Q', b'XSEP', 1, 1, 64, len(starts), len(text) + 9, 1, 0)
    deltas = [starts[0]] + [starts[i] - starts[i - 1] for i in range(1, len(starts))]
    open(os.path.join(d, 'seps.bin'), 'wb').write(
        hdr + struct.pack('<3I', *deltas) + struct.pack('<Q', 0))
    scratch = os.path.join(d, 'scratch')
    os.makedirs(scratch, exist_ok=True)
    index = os.path.join(d, 'index.sxi2')
    run([XSA, 'build', '--pfp', raw, '--docs-map', d, '-T', scratch, '-o', index, '-j', '1'])
    off = 4 + len(P)                      # the position just past doc 0's first copy
    wins = os.path.join(d, 'w.jsonl')
    with open(wins, 'w') as f:
        f.write(json.dumps({'doc': 0, 'base': 0, 'start': off, 'len': 1,
                            'left': len(P)}) + '\n')
    flagsets = [('none', []),
                ('position', ['--exclude-source']),
                ('document', ['--exclude-doc-source']),
                ('both', ['--exclude-source', '--exclude-doc-source'])]
    got = {}
    for tag, extra in flagsets:
        out = os.path.join(d, 'rows-' + tag)
        for p in (out, out + '.journal'):
            if os.path.exists(p):
                os.unlink(p)
        run([XSA, 'consult', '--container', index, '--corpus', raw, '--windows', wins,
             '--output', out, '--rss-gb', '2', '-j', '1'] + extra)
        r = rows(out)[0]
        got[tag] = r
        print('SUPPORT tag=%-8s width=%d eof=%d ctxlen=%d pairs=%s flags=0x%04x '
              'docid=%d base=%d depth=%d bits(position=%d document=%d)'
              % (tag, r['width'], r['eof'], r['ctxlen'], r['pairs'], r['flags'],
                 r['docid'], r['base'], r['depth'],
                 (r['flags'] >> 2) & 1, (r['flags'] >> 5) & 1))
        check(r['ctxlen'] == len(P), '%s: the queried context is the whole passage (%d bytes)'
              % (tag, len(P)))
        check(r['docid'] == 0 and r['base'] == 0, '%s: the row names container doc 0' % tag)
        j = out + '.journal'
        check(field(j, 'exclude_source') == ('1' if '--exclude-source' in extra else '0')
              and field(j, 'exclude_doc_source') ==
              ('1' if '--exclude-doc-source' in extra else '0'),
              '(d) journal carries exclude_source=%s exclude_doc_source=%s (tag %s)'
              % (field(j, 'exclude_source'), field(j, 'exclude_doc_source'), tag))
        check(field(j, 'support_exclusion') ==
              {'none': 'none', 'position': 'position', 'document': 'document',
               'both': 'position+document'}[tag],
              '§2.4 journal names the support exclusion for tag %s: %s'
              % (tag, field(j, 'support_exclusion')))
        want_bit2 = '--exclude-source' in extra
        want_bit5 = '--exclude-doc-source' in extra
        check(bool(r['flags'] & 4) == want_bit2 and bool(r['flags'] & 32) == want_bit5,
              '(b) row flag bits name the exclusion applied: bit2=%d bit5=%d (tag %s)'
              % (bool(r['flags'] & 4), bool(r['flags'] & 32), tag))
    n, pos, doc, both = (got['none']['width'], got['position']['width'],
                         got['document']['width'], got['both']['width'])
    print('FOUR_SUPPORTS none=%d exclude_source=%d exclude_doc_source=%d both=%d'
          % (n, pos, doc, both))
    check(n == 4, '(b) no exclusion: support is all 4 occurrences (got %d)' % n)
    check(doc == 2, '(b) document exclusion: support is the occurrences OUTSIDE the source '
                    'document (want 2, got %d)' % doc)
    check(pos == 3, '(b) position exclusion: support is 4 - 1 own occurrence (want 3, got %d)' % pos)
    check(both == 2, '(b) both: document exclusion subsumes the own occurrence (want 2, got %d)' % both)
    check(pos != doc, '(c) neither flag implies the other: position-only %d != document-only %d'
          % (pos, doc))
    check(pos != n and doc != n, '(c) each flag changes the support on its own: %d, %d vs %d'
          % (pos, doc, n))
    print('GATE %s work=%s' % ('PASS' if not FAILED else 'FAIL', d))
    return 1 if FAILED else 0


if __name__ == '__main__':
    sys.exit(main())
