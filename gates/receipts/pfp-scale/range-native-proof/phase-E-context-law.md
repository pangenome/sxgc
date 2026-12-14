# Phase E: context lookup law (remaining gap)

The range-native proof intentionally isolates row materialization. It does not
yet solve random raw-corpus context lookups:

* every final pipeline invokes production `xsa stream-context`;
* the environment is `XSA_M20_LOOKUPS=direct`;
* context opens the canonical raw corpus through `forward::Prefix` and performs
  lookups there. No `sideband.*`, transport, or row-equivalent file exists;
* the row echo is still forwarded to the writer through a bounded pipe, and
  only the compact context tail is retained for the production balanced fold.

Measured context cost from `fresh-100m/metrics.json` and `1gb-64/metrics.json`
(user+sys summed over all group contexts):

| input | groups | context CPU (s) | what is measured |
|---|---:|---:|---|
| 100 MB | 4 | 35.48 | `stream-context` direct raw lookups plus compact tail construction |
| 1 GB | 64 | 282.76 | same, 64 independent contexts |

Direct raw mode avoids constructing or storing the existing per-shard
`sideband.*` artifacts in the no-row proof. It is not a bounded streamed
sideband and is not claimed as the machine-law solution.

The existing production builder does have an exact `sideband` mode
(`XSA_PFP_SIDEBAND` / `XSA_CTX_SIDEBAND`), but it is a file-backed shard
artifact. Producing it in range-native would violate this proof's explicit
"no sideband.*" constraint and would add an O(n) storage stream. A conforming
replacement must generate the same sequential LCP/suffix-byte information as a
bounded stream from the producer into context (for example, a pipe/FIFO with
backpressure), or use an equivalent no-random-file construction. That plumbing
and its exact 100 MB/1 GB proofs are not in this checkpoint. The direct-mode
CPU numbers above are the honest remaining cost; no 10 GB+ claim is made.
