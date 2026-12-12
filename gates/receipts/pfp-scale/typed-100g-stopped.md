# The first typed 100 GB attempt is stopped (2026-12-12, ~11 h in)

Not a result. The run was stopped deliberately once its phase timings
made the remaining cost clear; no product exists and no pin is claimed.

- Started 2026-12-12 02:16Z on the merged typed route (xsa-626102b1ffd0,
  identity logged).
- Typed phases at 100 GB:
  scan 2,383.9 s; name 10,701.6 s; tape 1,450.5 s; types 1,201.7 s;
  vocab 818.0 s; lift 1,506.4 s. That is ~5.2 h before the emit, in the
  same range as the shipped parse+vocab+lift (parse 545 s + vocab
  14,788 s + lift 1,037 s = ~5.0 h) - the one-scan route does not win
  at this scale, but it does not lose either.
- The emit was the wall, as measured all night: by 11 h 10 m elapsed it
  was 26,013,393,505 row positions into 100,000,000,001 at ~4.3 G
  rows/hour; a full 100 GB emit was ~20 h more. A finished 100 GB
  container would only certify a design that cannot reach the
  operational target.
- Scratch removed (242 GB). The log is retained at
  /mnt/nvme2n1/erikg/ladder/t100-stopped.log.

Decision: do not spend a day proving a 10-day Pile path. The remaining
work is to remove the per-row random accesses in the container builder
(position-keyed witnesses, docstarts, rank directory, anchors), then
re-run the ladder. The typed naming front end remains useful where it
is exact and required for those replacements; it is not itself the
speedup.
