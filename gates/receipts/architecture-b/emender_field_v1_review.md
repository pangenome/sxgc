# SXGC review — Emender ARCH-B-XSA-FIELD-V1 (bounded dev-only PASS)

- Gate: `ARCH-B-XSA-FIELD-V1`, claim row `C0-ARCH-B-XSA-FIELD-DEV1`.
- Emender commit: `07155bee8`.
- Decision: **reviewed, bounded development-only PASS**; no follow-on authorization.
- Frozen input: fresh S3-PD shard 00001 (shard 00000 consumed split not reused).
- xsa surface: exact `xsa token-view` schema
  `sxgc-arch-b-token-view-next-token-schema-v1`; Emender used main-tree
  binary `0acad183…` (source commit `47dc4785`, unchanged from W67-tested
  `7fd3595b…`).
- Read-only hash check: **23/23** listed artifacts/checkpoints match
  `submission_receipt.json`; no missing/mismatch.

## Result (pre-registered frozen evaluation, one pass)

- Host bpb `0.9994126` → emended `0.9779143`; delta **−0.0214983 bpb**;
  delta bits **−1379.35** over 64,161 bytes.
- Document-cluster bootstrap 95% CI **[−0.0294387, −0.0146395]**, entirely
  below zero; document sign 1,331 improved / 342 worse / 75 tied.
- Gate decision: **PASS** under pre-registered `delta_bpb < 0` and whole CI < 0.
- Coverage/limits: depths 7..16 only; depths 1..6 forced absent; answer-free
  context-only width≤10 eligibility excluded 302/300 docs; only 5.2% of eval
  positions have any present depth; gain concentrated in depth 13–16 and
  support-1; target-unseen positions carry structural cost (+119.04 bits).
- Host Pile exposure unverified; development-only, no multi-tokenizer,
  generation/task, serving/scale, G4, post-cutoff, or final U3/C3 claim.

Machine binding: `emender_field_v1_review.json`. All artifact/checkpoint hashes
were verified read-only; no Tier-1/Tier-2/container or Emender tree mutation by
SXGC. No follow-on gate is authorized.
