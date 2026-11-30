#!/usr/bin/env python3
"""§8.3 gate: every answer past ~32 bytes carries §2.2's exclusion state.

    usage: consult_deep_flags.py ROWS_OFF ROWS_ON

Both files are `xsa consult` row files written by
gates/requirements_reporting.sh for the SAME window with
`--exclude-doc-source` off and on. The check:

  (a) both runs report the same DEPTH on every deep row (the exclusion never
      changes what was asked, only what was counted);
  (b) flag bit 5 (document exclusion) is CLEAR on every deep row of the
      off run and SET on every deep row of the on run - the row states
      QUOTATION vs PREDICTION on its own, §8.3's requirement;
  (c) on at least one deep row the support (width) actually differs, so the
      flag is not cosmetic.

Exit 0 only when all three hold.
"""
import struct
import sys

VER = 3


def rows(path):
    b = open(path, 'rb').read()
    assert b[:8] == b'XSACONS1', b[:8]
    ver = struct.unpack_from('<I', b, 8)[0]
    assert ver == VER, (path, ver)
    o, out = 16, {}
    while o < len(b):
        nsym, ctxlen, flags, doc, off, width, eof = struct.unpack_from('<IHHQQQQ', b, o)
        o += 40 + 9 * nsym
        docid, base, depth = struct.unpack_from('<QQQ', b, o)
        o += 24
        out[off] = dict(ctxlen=ctxlen, flags=flags, width=width, depth=depth)
    return out


def main():
    a_path, b_path = sys.argv[1], sys.argv[2]
    a, b = rows(a_path), rows(b_path)
    deep = [off for off, r in a.items() if r['ctxlen'] > 32]
    if not deep:
        print('FAIL no answer past 32 bytes in %s' % a_path)
        return 1
    depth_ok = all(a[o]['depth'] == b[o]['depth'] for o in deep)
    bits_off = {((a[o]['flags'] >> 5) & 1) for o in deep}
    bits_on = {((b[o]['flags'] >> 5) & 1) for o in deep}
    width_differs = sum(1 for o in deep if a[o]['width'] != b[o]['width'])
    print('DEEP_ROWS deep=%d depth_equal=%d bit5_off=%s bit5_on=%s width_differs=%d'
          % (len(deep), int(depth_ok), sorted(bits_off), sorted(bits_on), width_differs))
    o = deep[0]
    print('DEEP_ROW off=%d ctxlen=%d depth=%d | noexcl flags=0x%04x bit2=%d bit5=%d width=%d'
          ' || docexcl flags=0x%04x bit2=%d bit5=%d width=%d'
          % (o, a[o]['ctxlen'], a[o]['depth'], a[o]['flags'], (a[o]['flags'] >> 2) & 1,
             (a[o]['flags'] >> 5) & 1, a[o]['width'], b[o]['flags'], (b[o]['flags'] >> 2) & 1,
             (b[o]['flags'] >> 5) & 1, b[o]['width']))
    ok = depth_ok and bits_off == {0} and bits_on == {1} and width_differs > 0
    print(('PASS ' if ok else 'FAIL ')
          + '§8.3: deep rows carry the exclusion state in flag bit 5, depth unchanged')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
