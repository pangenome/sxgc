import mmap, numpy as np, sys
with open(sys.argv[1], "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
    raw = np.frombuffer(mm, dtype=np.uint8)
    seen=0
    while data:=sys.stdin.buffer.read(12*65536):
        wire=np.frombuffer(data, dtype="<u4").reshape(-1,3)
        p=wire[:,0].astype(np.int64) | (((wire[:,2].astype(np.int64)>>9)&2047)<<32)
        expected=np.where(p,raw[p-1],256)
        assert np.all((wire[:,2]&511)==expected), seen
        seen+=len(p)
    assert seen==len(raw)+1,seen
    del raw
    print(f"PASS every wire predecessor equals RAW[p-1] or END: rows={seen}")
