Identity captured from clean worktree at git 0158eb7a1f3d1d547115ab2e1cb2a86f50bc2665
(git status --porcelain empty before build). Build command (no XSA_BUILD_*, no PFP_*):
env -i PATH=/home/erikg/.cargo/bin:/usr/bin:/bin HOME=/home/erikg \
  CARGO_TARGET_DIR=/tmp/w57-target-default \
  /usr/bin/time -v -o build-default.time.txt \
  cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa
Binary: /tmp/w57-target-default/release/xsa
