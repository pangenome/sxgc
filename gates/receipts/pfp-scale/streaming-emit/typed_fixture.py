"""Small in-memory TT01 named-tape -> row43 oracle. Not a scale algorithm."""
import struct
import zlib


HEADER = b'SXGCTT01\x02' + bytes(7)
RECORD = struct.Struct('<BIHII')


def named_tape(text):
    def trigger(word):
        h=1469598103934665603
        for b in word:
            h=((h^b)*1099511628211) & ((1<<64)-1)
        return h%31 == 0
    cuts = [0, *(i for i in range(1,len(text)-7) if trigger(text[i:i+8])), len(text)]
    records = []
    for j,(p,e) in enumerate(zip(cuts,cuts[1:])):
        terminal=e==len(text)
        records.append((text[p:e+(0 if terminal else 8)],terminal,j))
    out=bytearray(HEADER); previous=None; total=0
    for word,term,j in sorted(records):
        key=(word,term)
        flags=1 | term<<1 | (len(word)>16)<<2 | (8 if key!=previous else 16)
        out.extend(RECORD.pack(flags,len(word),int.from_bytes(word[:2].ljust(2,b'\0'),'big'),j,0))
        out.extend(word); previous=key; total+=len(word)
    return bytes(out)+struct.pack('<BQQI',0,len(records),total,zlib.crc32(out))


def expand(named):
    assert named.startswith(HEADER)
    at=len(HEADER); previous=None; vocab=[]; occ=[]; total=0
    while named[at]:
        flags,length,prefix,lo,hi=RECORD.unpack_from(named,at); at+=RECORD.size
        word=named[at:at+length]; at+=length; j=lo+(hi<<32); terminal=bool(flags&2)
        key=(word,terminal); head=key!=previous
        assert flags == (1 | terminal<<1 | (length>16)<<2 | (8 if head else 16))
        assert (previous is None or previous<=key) and prefix==int.from_bytes(word[:2].ljust(2,b'\0'),'big')
        if head:
            vocab.append(key)
        else:
            assert j>occ[-1][0]
        occ.append((j,len(vocab)-1)); total+=len(word); previous=key
    assert struct.unpack('<BQQI',named[at:])==(0,len(occ),total,zlib.crc32(named[:at]))
    ids=[t for j,t in sorted(occ)]
    assert [j for j,t in sorted(occ)]==list(range(len(ids)))
    rank={j:r for r,j in enumerate(sorted(range(len(ids)),key=lambda j:ids[j:]),1)}
    text=bytearray(); descriptors=[]
    for j,t in enumerate(ids):
        word,terminal=vocab[t]; assert terminal==(j==len(ids)-1)
        width=len(word)-(0 if terminal else 8)
        for off in range(width):
            descriptors.append((word[off:],terminal,rank.get(j+1,0),j,len(text)+off))
        text.extend(word[:width])
    # Original ordinal as the final tie breaker would get some ranks wrong.
    ordered=sorted(descriptors)
    inversions=sum(a[:2]==b[:2] and a[3]>b[3] for a,b in zip(ordered,ordered[1:]))
    previous=len(text); frames=[]
    for p in [len(text),*(d[-1] for d in ordered)]:
        h=0
        while max(p,previous)+h<len(text) and text[p+h]==text[previous+h]:
            h+=1
        frames.append(struct.pack('<III',p,h,0x80000000|(text[p-1] if p else 256)))
        previous=p
    return b''.join(frames),inversions
