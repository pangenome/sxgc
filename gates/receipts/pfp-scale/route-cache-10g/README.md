# Route cache at 10 GB: exact bytes, slower encode — reverted

The root-band/word/group-extent cache from `8f2f8433` was an exact posting
optimization at 1 GB (`encode_s` improvement of roughly 6–10%). The same two
binaries were then run back-to-back on the same 10 GB columns with matching
arguments (64 lanes, 40 GB grant, cap 1,761,328,351, target 6,978,209).

| arm | posting bytes | posting SHA-256 | encode_s | wall |
|---|---:|---|---:|---:|
| pre-cache | 15,297,547,424 | `aea886a06c1859ef1b8bfe094229a34f229770c40e15d6b8b10f5bbfa3f5f91c` | 476.285 s | 555.98 s |
| cache | 15,297,547,424 | same | 518.627 s | 618.07 s |

The cache is **8.9% slower in encode_s and 11.1% slower end-to-end** at the
10 GB geometry, with identical output. It remains a useful small-corpus
shape but is not the production shape for the one-day target. The merge was
reverted (`git revert -m 1 3901c56e`); the A/B logs and load are in this
directory. This is a scale decision, not a correctness failure.

Recorded load at A/B completion is in `load.txt`; both arms ran in the same
window, so the direction is meaningful even though absolute times are not a
quiet-system headline.
