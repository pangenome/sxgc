env -i PATH=/home/erikg/.cargo/bin:/usr/bin:/bin HOME=/home/erikg \
  CARGO_TARGET_DIR=/tmp/w82-target-default \
  /usr/bin/time -v -o /tmp/w82-staging/identity/build-default.time.txt \
  cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa
