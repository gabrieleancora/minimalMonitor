# WP-06 validation

Run from the repository root. All fixtures are controlled; no production token,
NAS key, external probe or channel message is needed.

- `cargo fmt --all -- --check`
- `cargo clippy --locked --all-targets -- -D warnings`
- `cargo test --locked`
- `cargo build --locked` then `python validation/wp06/recovery.py target/debug/minimalmonitor.exe` on Windows.
- `python validation/wp06/test-preflight.py`
- `python validation/wp06/prepare-transfer.py` creates an allowlisted archive;
  transfer to a fresh WP-06 directory under the approved remote project root.
- Build/run `deploy/build/Containerfile` with rootless Podman, project-local
  `--root`, `--runroot` and `--tmpdir`, bind only the isolated WP-06 workspace.
  Use `--userns keep-id --user 1000:1000` and a separate container network
  namespace with `--sysctl net.ipv4.ping_group_range="1000 1000"`.
- `bash deploy/build/build.sh` inside Debian performs Rust checks, release,
  CLI recovery and packaging. `WP06_BUILDER_IMAGE` must record its real ID.
- `/usr/bin/python3 validation/wp06/proxy.py target/release/minimalmonitor`
  inside the isolated Debian test container checks actual Nginx/TLS/HTTP2 and
  a separate canary across reload. Port rewriting is limited to the fixture;
  the production templates stay unchanged. Requires Debian python3-h2/nginx.

The ordinary suite's permission-denied ping case is namespace-only/ignored;
run it separately with permission denied and no capabilities, then run the
v4/v6 success case with only the test GID allowed. Container sysctl writes are
not production policy changes. A container shares the development kernel;
Debian userspace execution does not verify the production kernel or host routes.

Raw results, caches, packages and temporary state are ignored under `target/`
and `validation/wp06/evidence/`. Keep summaries in the WP-06 report. Tests do
not close WP-07's 24-hour, retained-history, resource-fault or production gates.

Local CI runners are `run-windows.ps1` and `run-debian.sh`. The latter confines
Podman storage/run/tmp roots to WP-06 and records exact builder identity, locked
Rust checks, package hash verification, proxy checks, NAS fake-SSH tests and
separate ping denial/one-group success with capabilities dropped. Pass the source
base revision in `WP06_SOURCE_REVISION`; SOURCE.json records the full dirty input.
The owner explicitly omitted GitHub Actions and hosted artifact transfer.

`service-test.sh` is only for an isolated Debian systemd container and fails with
226/NAMESPACE on this nested rootless environment. `lab-override.conf` is TEST
ONLY and disables namespace-dependent filesystem settings. It is not packaged
under deploy or installed on production. With that override, `measure-service.py`
records a short 15-monitor success exercise, a generated-account hash/login and
service-only cgroup/RSS measurements. `lab-postcheck.py` asserts successful
monitor outcomes under the persistent owner lock and tests backup.sh restart.

`upgrade.py PREVIOUS_BINARY CURRENT_BINARY` switches real schema-4 release
symlinks, checks readiness/rollback, injects an unsupported schema and restores
the matching snapshot with disclosed revision loss. It does not downgrade a
schema. The previous binary is built from the allowlisted committed HEAD tree
in a separate development target directory; no production code is changed.

`inspect-production.py` is a read-only SSH-stdin inspection helper; it is not
installed or shipped as a deployment action. Do not run it without an authorized
host and verified host key. It emits scoped summaries rather than secrets/full
configurations. Follow the current owner-managed SSH configuration, not stale
credentials or archived key material.

WP06-R1 correction: `interrupted-restore.py BINARY` is maintained in both local
CI runners. It calls the documented `restore-resume CONFIG` across before-renames,
partial-renames and installed-main layouts, with both fingerprinted and legacy
empty markers. It verifies readiness, revoked sessions, snapshot/cooldown/receipt
retention, original sidecar bytes, persistent lock inode and refusal of conflicting
parts, sessions, hash mismatch and disk pressure. The apparent-byte disk fixture
uses hardlinks to 1 MiB of controlled padding; it does not consume/fill 2 GiB.
Native Rust tests separately inject failure into the actual restore immediately
after its durable marker, after each original component rename and after new-main
installation. They also interrupt a resume and continue again. Injection hooks
are private Rust closures, not environment variables or production CLI flags.
