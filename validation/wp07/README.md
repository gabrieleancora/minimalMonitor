# WP-07 QA/security validation

Owner assigned on 2026-10-28. See [acceptance assessment](../../plan/agents/reports/WP-07.md).
The release remains unqualified until all listed gates have evidence. These
development-only fixtures never install production services or contact real
monitor targets, Telegram channels or NAS endpoints. Generated output is ignored.

## Repeatable checks

From the Windows repository root, using its project-local Cargo cache:

```powershell
$env:CARGO_HOME = Join-Path (Get-Location) '.cargo'
cargo fmt --all -- --check
cargo clippy --locked --all-targets -- -D warnings
cargo test --locked
cargo build --release --locked
python validation/wp06/recovery.py target/release/minimalmonitor.exe
python validation/wp06/interrupted-restore.py target/release/minimalmonitor.exe
python validation/wp06/test-preflight.py
python validation/wp07/security-wire.py target/release/minimalmonitor.exe
cargo build --locked --offline --example gui-review
# Set NODE_PATH to the bundled packages returned by load_workspace_dependencies.
pwsh -NoProfile -File validation/wp07/run-browser.ps1
```

The browser wrapper changes only output destinations in the established WP-05
runners. It preserves previous evidence. It uses actual Rust auth/HTTP/SQLite,
explicitly injected state/faults, installed Edge and disposable credentials;
it does not run a probe scheduler or Telegram sender. Screenshots and JSON are
under `evidence/browser/` and `evidence/corrections/`.
Set `MM_WP07_BROWSER_EVIDENCE=validation/wp07/evidence/fixes` for correction
evidence, preserving those original outputs.

`security-wire.py` performs a bounded loopback-only twelve-attempt login burst,
24 slow-header clients, Host/forwarding/CSRF/header/body checks and a controlled
SQLite writer lock. Readiness degradation is eventual, within an eight-second
test deadline, not asserted immediately upon lock acquisition. It accepts native
Windows aborted/reset connection closure. It does not certify distributed floods
or sustained memory bounds. Windows stops are forced; Linux stops use SIGTERM.

## Linux workspace and resources

Additional short, development-only checks (2026-12-12):

```sh
python3 validation/wp07/measure-linux.py /path/to/tested/binary --seconds 120 --login-burst
# The caller must first create and mount a fresh bounded disposable filesystem.
python3 validation/wp07/enospc-linux.py /path/to/tested/binary /path/to/disposable/mount
python3 validation/wp07/snapshot-boundary-linux.py /path/to/tested/binary 254 255 256
```

The login burst uses twelve wrong passwords and eight clients; the results do
not replace simultaneous visible browser tabs or a full fault workload. The
ENOSPC helper accepts only a `fuse.ext4` mount and regular backing image inside
the fresh approved run directory, checks the 300 MiB–2 GiB filesystem bound,
and creates a fresh named fixture without overwriting one. Mount and unmount are
the caller's responsibility. The snapshot helper uses dropped synthetic padding
to exercise file-size and restore-budget boundaries, not realistic history. It
leaves its disposable case directories for inspection. See the WP-07 report for
the exact environment, observed results and unresolved checks.

The continuation adds `namespace-fault.sh`/`.py` for loopback-only mixed-protocol
timeouts and synchronized saturation; it requires subordinate UID/GID mappings,
`unshare`, `nft`, `ip`, and `setpriv` on the approved Linux development host.
It changes ping permission and firewall rules only inside a verified private
network namespace. The Python helper removes its temporary test private keys.
Use `bash validation/wp07/namespace-fault.sh target/release/minimalmonitor`
for staggered waves, or append `synchronized` for the saturation case.

`journal-flood.sh`/`.py` uses the cached Debian root filesystem and private
bounded tmpfs mounts to exercise the exact journal configuration; it does not
run the production unit. `retained-recovery.py` and `retention-check.py` build
and examine a large disposable synthetic-history fixture; `space-preflight.py`
accepts only a mounted, bounded `fuse.ext4` image inside the test run.
`staged-disk.py` accounts for a retained fixture, a candidate verified against
its archive, deployment assets and synthetic journal files. These helpers leave
generated data and failures in the ignored development evidence/work directories.

`instrument-scheduler.py` only operates in a fresh `run-instrumented-*` source
copy and makes a **non-deployable** timing build. `scheduler-starts.py` joins
its timestamp records to persisted slots. The unit test
`wp07_combined_notifications` runs actual scheduler/sender code with a controlled
clock and injected outcomes; `measure-combined.sh` measures its release-profile
executable in a temporary 128 MiB/no-swap scope. See the report for the exact
commands, provenance, measured sample size and limitations.

`visible-tabs.mjs` supervises a short remote baseline and opens two visible Edge
windows over a strict-host-key SSH tunnel. It consumes the disposable session
cookie from a private subprocess pipe and must not log that pipe. Run it from
the repository root with `MM_QA_KEY_PATH` and `NODE_PATH` set to the existing
local SSH key and bundled Playwright directory. It records only non-secret
counts, response statuses and visibility. The remote run must already contain
the matching `measure-linux.py`; the bridge mode is test-only and must never be
used to expose production credentials or services.

Follow [documented SSH access](../../plan/operations/linux-development.md), strict
host-key checks and the approved root. `prepare-transfer.py` walks only explicit
source/operator/fixture roots and normalizes text CRLF while preserving binary
DER fixtures. It excludes credentials,
build caches, generated evidence and the excluded owner folder. Extract into a
fresh `validation/wp07/run-*` directory beneath that root. Keep previous runs.
`run-linux.sh` uses the existing project-local Debian image/cache, performs locked
checks/build/recovery/Nginx/NAS-fake-SSH/preflight, then separately tests denied
and one-group ping with no capabilities in disposable network namespaces.
Container tooling stays on the development machine.
For owner-authorized dependency updates only, `WP07_FETCH=1` fetches the locked
public dependencies into the existing project-local cache before offline checks.

```sh
# In the fresh approved remote run directory:
bash validation/wp07/run-linux.sh
python3 validation/wp07/security-wire.py target/release/minimalmonitor
python3 validation/wp07/measure-linux.py target/release/minimalmonitor --seconds 600
# Separate, explicitly labeled sustained surrogate run:
python3 validation/wp07/measure-linux.py target/release/minimalmonitor --seconds 86400
```

The measurement script executes the Debian-built binary on the Fedora
development host, in a transient non-root user service with MemoryHigh=96 MiB,
MemoryMax=128 MiB, MemorySwapMax=0 and NoNewPrivileges. It does not apply the
production filesystem sandbox or capability bounding set. The local HTTP/HTTPS
simulators, polling and sampler run outside the measured service cgroup.
Production service settings are unchanged. Existing broad host ping policy is
not acceptance of production permissions; the narrow namespace tests are separate.

Fifteen monitors use default cadence/deadlines/threshold, three HTTP/two HTTPS,
five TCP and five IPv4/IPv6 ping targets. A generated account performs real
hashing/login. Synthetic physical load has 151,200 seven-day raw records,
32,400 90-day hourly records and 10,001 young closed incidents, all clearly
distinguished from real observations. Two authenticated summary API streams poll
every 15 seconds, with bounded 90-day history reads. These are browser surrogates.

Phases: successful probes through 120 seconds, HTTP 503 through 270 seconds,
HTTP response timeouts through 450 seconds, oversized HTTP response headers
through 540 seconds, then recovery/success. TCP and ping continue succeeding;
this is **not** an all-target-timeout phase. Telegram is disabled; controlled
sender/transport fault tests run in the Rust suite. Instrumented scheduler-start
timing is unavailable; reported delay is completion minus transport elapsed,
including bounded surrounding work. It cannot by itself close the p99 gate.

Samples flush every second and summaries every minute, with phase transitions
recorded separately. JSON includes RSS/HWM, cgroup/cache accounting, CPU, API
latency and state/DB/WAL logical bytes. Only a completed `result.json` with no
failure establishes a finished run. Progress is not success. Logs are bounded
by the maximum 24-hour duration; sample memory is outside the service budget.
After the run, the script stops the service, copies current/rollback binaries,
rehearses retained-fixture backup/restore/readiness and records logical file totals.
Measure allocated blocks separately (`du -s -B1`); neither measure includes
production journal/proxy/filesystem overhead. Failed fixture runs remain retained.

The current supervisor explicitly handles SIGINT/SIGTERM and records an
incomplete interrupted result while stopping its own unit. To stop an unattended
run, first identify its exact supervisor PID/path and send SIGTERM only to that
process. Older fixture versions inherited ignored background SIGINT; for those,
stop only their exact `minimalmonitor-wp07-<timestamp>.service` and allow the
supervisor to record the failed readiness/poll. Never use broad name termination.

`package-linux.sh` prepares a new allowlisted bundle only when the output does
not already exist. Set `WP07_SOURCE_REVISION` to the tested source revision.
Verify it with `validation/wp06/verify-package.py`; preparing a bundle does not
publish or deploy it. The initial package has its own source/lock/image hashes.

## Dependency review without metadata disclosure

An initial public query was blocked: automatic approval review rejected sending
private-repository package names/versions to OSV. Its failed evidence remains
retained. The safe replacement downloads the **whole public crates.io database**
with a generic GET and compares locally; no repository metadata is sent. This is
the documented [OSV bulk-data workflow](https://google.github.io/osv.dev/data/).
`dependencies.py` now only inventories locally. It has no network operation.

```powershell
python validation/wp07/dependencies.py
Invoke-WebRequest -Uri 'https://storage.googleapis.com/osv-vulnerabilities/crates.io/all.zip' -OutFile validation/wp07/evidence/dependencies/crates-io-all.zip
python validation/wp07/offline-advisories.py --test
python validation/wp07/offline-advisories.py validation/wp07/evidence/dependencies/crates-io-all.zip
```

The local matcher tests semantic-version precedence, prerelease/build metadata,
inclusive/exclusive endpoints and disjoint ranges; unsupported relevant shapes
fail closed as incomplete. It skips withdrawn records and preserves alias data
for deduplication. The initial comparison completed with **findings**. The
owner-authorized correction's comparison has no matches/unresolved records in
the same snapshot; use `--output validation/wp07/evidence/fixes/dependencies` to
preserve both. The [report](../../plan/agents/reports/WP-07.md) records findings,
correction, patched-version floors and remaining native-library review.

The correction adds two tests in `tests/tls_distrust.rs`. To prove the old
dependencies fail them without downgrading the application lockfile, run
`python validation/wp07/tls-before-fix.py` with the project-local cache. It creates
an isolated offline test package under `target/`; both expected failures must
occur. `cargo test --locked --test tls_distrust` must pass with the corrected
application dependencies. The [fixtures](../../tests/fixtures/tls-distrust/README.md)
are public keys only, with upstream provenance/licenses.

For the owner-authorized December dependency update, run
`python validation/wp07/dependencies-before-fix.py` with the project-local
cache and baseline revision `95725f5` available. It builds an isolated
old-version test package under `target/`; all three expected regressions must
fail. The updated application's `cargo test --locked --test dependency_security`
must pass. The snapshot comparison and current scope are in the WP-07 report.

No production changes, external artifact publishing, real channel messages,
shared tooling installation or other-agent dispatch belong to these runners.
