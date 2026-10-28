#!/usr/bin/env bash
set -euo pipefail
mkdir -p .tmp target/wp06-package
cargo fmt --all -- --check
cargo clippy --locked --all-targets -- -D warnings
cargo test --locked
cargo build --release --locked
python3 validation/wp06/recovery.py target/release/minimalmonitor
python3 validation/wp06/interrupted-restore.py target/release/minimalmonitor
python3 deploy/build/package.py target/release/minimalmonitor
