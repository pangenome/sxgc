# Full 100 MB public-container exactness (boundary ranges)

This is an additive receipt for the boundary-fragment phase.  The earlier
seven-section receipts are unchanged.

## Result

K=4, K=16, and K=64 private fragment builds now produce the complete public
container:

```
bytes  = 91,598,584
sha256 = ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c
```

For every K, external `cmp` against `/tmp/alt-run-1-2/index` returns 0.
m5, m20, and m15 are individually byte-identical as well (`cmp-proof.txt`).

This closes the earlier full-container gap for the private boundary-fragment
prototype.  It does **not** change public `xsa`/`build_pfp` defaults or the v10
format.

## How the missing members are formed

* **m5/chi:** the range row expansion is teed into a production
  `xsa_finish --from-rows ... --chi-fragment` child.  The child receives the
  production Wires-derived `GroupCarry` sweep/open state.  Its local m1 stream
  is unused; its run origin is reset to zero only for that unused m1 stream,
  which avoids the m1-concatenation grid check without changing sweep state.
  The chi fragments are unioned with production `WitnessBitmap` sorted-union
  logic and encoded by production `rowfinish::write_chi`.  The union has
  29,716,347 distinct positions, zero overlaps, and exactly 13,679,143 m5
  bytes for every K.
* **m20/m15 context:** the same ordered row stream is teed through a bounded
  pipe to production `xsa stream-context` with `XSA_CTX_ROWS=A:B`.  The
  context's stdout is a row echo followed by the compact tail; a pump thread
  discards the echo through the pipe and writes only the tail, so no row spool
  exists.  Production `xsa range-fold`/`balanced_fold` combines tails and
  emits the trailer that the lab attaches as m20/m15.
* **m1/m4/m7/m10/m11/m12/m13:** the previously proven fragment assembler.
  Member write order is production order
  (`m1,m5,m4,m7,m10,m11,m12,m13,m20,m15`) and the header is v10, so exact
  member bytes yield exact public container bytes.

**Context-law status: INCOMPLETE.**  `XSA_M20_LOOKUPS=direct` is used for this
exactness gate, as permitted.  This demonstrates composable exactness, not a
production context-law solution; carry/sideband context laws remain separate
work.

## Work and resource accounting

`metrics.tsv` is the machine-readable summary; `range-artifacts.tsv` has every
range's chi, tail, and group artifact sizes.  Highlights:

| K | chi fragment bytes | context tail bytes | local group bytes | route s | Wires s | teed fragment/chi/context s | wall s | CPU s | max RSS KiB |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 4 | 237,730,776 | 12,727,040 | 71,229,888 | 13.34 | 87.53 | 130.59 | 245.55 | 296.76 | 1,572,348 |
| 16 | 237,730,776 | 13,200,216 | 71,341,432 | 13.68 | 66.39 | 116.98 | 211.74 | 255.62 | 1,784,248 |
| 64 | 237,730,776 | 15,083,464 | 71,795,120 | 13.63 | 65.95 | 119.32 | 213.96 | 257.27 | 1,720,612 |

There are still two row expansions per job per range: one Wires scan and one
teed fragment/chi/context scan.  The m5/chi and context children are range
local and fed from the same rows as the fragment encoder, not from an extra
global row pass.  Route construction is one process/Route and is reported, not
amortized or presented as scaling evidence.  `scaling_claim=0` remains in
every summary.

`forbidden-spool.txt` audits the output trees.  There are no `rows.*`,
`sideband.*`, `*.transport`, or `*.runs` files.  The local group files are
production writer artifacts used for chi extraction; the chi files are final
m5 witness fragments, and tails are final context fold inputs.

## Files

* `k4/`, `k16/`, `k64/`: full build logs, wall/RSS, fold logs, and index SHA.
* `metrics.tsv`: machine-readable totals.
* `range-artifacts.tsv`: per-range chi/tail/group sizes and wall time.
* `cmp-proof.txt`: full external `cmp` and per-member results.
* `forbidden-spool.txt`: filename audit.
