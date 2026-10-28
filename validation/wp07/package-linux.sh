#!/usr/bin/env bash
set -euo pipefail
project=$(pwd -P)
[[ "$project" == /home/gabriele/rust-develop/minimalMonitor/validation/wp07/run-* ]]
base=/home/gabriele/rust-develop/minimalMonitor/validation/wp06
container() { podman --root "$base/containers" --runroot "$base/run" --tmpdir "$project/.tmp" --storage-driver vfs --events-backend=file "$@"; }
image=$(container image inspect --format '{{.Id}}' localhost/minimalmonitor-wp06-builder)
container run --rm --cap-drop all --security-opt no-new-privileges \
  --userns keep-id --user 1000:1000 -v "$project:/work:z" -v "$base/workspace/.cargo:/work/.cargo:z" \
  -e CARGO_NET_OFFLINE=true -e WP06_BUILDER_IMAGE="$image" \
  -e WP06_SOURCE_REVISION="${WP07_SOURCE_REVISION:?record tested source revision}" \
  -e WP06_PACKAGE_ROOT=target/wp07-package "$image" \
  python3 deploy/build/package.py target/release/minimalmonitor > evidence/package.log 2>&1
