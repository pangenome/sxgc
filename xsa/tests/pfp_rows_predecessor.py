"""Gate the phrase-boundary predecessor hypothesis on an actual row43 stream.

    XSA_PFP_KEEP_COLUMNS=1 pfp_rows RAW COLS ... | python3 pfp_rows_predecessor.py RAW COLS

Qualification only. Reconstruct occurrence boundaries from the parse, not from
emitted ranks. phrases.ref references bytes in RAW; its stride excludes overlap.
"""
from array import array
from bisect import bisect_right
from contextlib import ExitStack
import mmap
from pathlib import Path
import struct
import sys


ROW = struct.Struct('<III')
REF = struct.Struct('<QQQ')
ID = struct.Struct('<Q')


def check(raw, columns):
    with ExitStack() as stack:
        def mapped(path):
            f = stack.enter_context(path.open('rb'))
            return stack.enter_context(mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ))

        text = mapped(raw)
        refs = mapped(columns / 'phrases.ref')
        parse = mapped(columns / 'parse.u64')
        starts = array('Q', [0])
        for (phrase_id,) in ID.iter_unpack(parse):
            _, stride, _ = REF.unpack_from(refs, phrase_id * REF.size)
            starts.append(starts[-1] + stride)
        if starts[-1] != len(text):
            sys.exit('bad parse extent')
        seen = 0
        while packet := sys.stdin.buffer.read(ROW.size * 1024):
            for low, _, tag in ROW.iter_unpack(packet):
                p = low | (((tag >> 9) & 2047) << 32)
                raw_pred = text[p-1] if p else 256
                if (tag & 511) != raw_pred:
                    sys.exit(f'bad reference row={seen} p={p}: wire={tag & 511} raw={raw_pred}')
                # starts includes the terminal boundary n: the sentinel row's
                # predecessor is the last owned byte of the terminal phrase.
                occurrence = bisect_right(starts, p) - 1
                before = occurrence - 1
                pred = 256
                phrase_id = None
                if before >= 0:
                    phrase_id, = ID.unpack_from(parse, before * ID.size)
                    ref, stride, _ = REF.unpack_from(refs, phrase_id * REF.size)
                    pred = text[ref + stride - 1]
                if pred != raw_pred:
                    sys.exit(f'FAIL row={seen} p={p} occurrence={occurrence} '
                             f'own_start={starts[occurrence]} next_boundary={starts[occurrence+1] if p<len(text) else None} '
                             f'previous_id={phrase_id} boundary_predecessor={pred} '
                             f'raw_predecessor={raw_pred} emitted_predecessor={tag & 511}')
                seen += 1
        if seen != len(text) + 1:
            sys.exit(f'incomplete row stream: {seen} != {len(text)+1}')
        print(f'PASS rows={seen}')


if __name__ == '__main__':
    check(Path(sys.argv[1]), Path(sys.argv[2]))
