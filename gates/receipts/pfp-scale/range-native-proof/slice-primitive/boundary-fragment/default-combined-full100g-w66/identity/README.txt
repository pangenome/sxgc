Identity captured from clean worktree at git 475fad8b28b510219e7bd019bf1e9fb0c58e2a45
(git status --porcelain empty before build; receipt files added only after capture).
Build command (no XSA_BUILD_*, no PFP_*, no ONE_EXPANSION_*):
env -i PATH=/home/erikg/.cargo/bin:/usr/bin:/bin HOME=/home/erikg \
  CARGO_TARGET_DIR=/tmp/w66-target-default \
  /usr/bin/time -v -o build-default.time.txt \
  cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa
Binary: /tmp/w66-target-default/release/xsa
Bundle: /tmp/w66-target-default/release/build/xsa-2dfcfb6cbbc0de33/out/stages-x6pae892/bundle
Guard: python3 xsa/tests/default_fast_stack_guard.py -> DEFAULT_FAST_STACK_GUARD_PASS
Chi tools (compiled from xsa/runtime/bit6/chi_witness_chunks.hpp at 475fad8b):
  chi_witness_chunks_test a0bb2b9e92a86e2a0cbafae307eba88faa1dd13cb976493978c83ffe84d812b3
  chi_chunks_selfcheck  d221b561b5f5a3aa3d26f3730bfc935bfb7cc38ff4fcd32fa35838787d1f5231
  (both differ from W57 because W63 changed chi_witness_chunks.hpp fan-in/FdCache)
  selftest: CHI_CHUNKS_SELFTEST_PASS roundtrips=258 determinism=136 queries=2400
  refusals=24 pool_fd_bound=3 zero_witness=1 union=1 cursor_windows=38025
  cursor_merges=7060 append_merges=6 append_determinism=4 fanin_merges=3
  fd_cache_peak=64 merge_tree_depth=4
Note: W66 was aborted mid-run (supervisor decision B). No output/pin is claimed.
