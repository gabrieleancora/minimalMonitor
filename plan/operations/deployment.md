# Deployment, upgrades and recovery

This document specifies the deployment contract. WP-06 supplies reviewable service/proxy/recovery artifacts and scoped tests under `deploy`; applying them to production requires an explicit assignment. See the implemented operator contract below.

## Existing environment and required inputs

The [production environment record](production-environment.md) contains owner-supplied Debian 12/glibc 2.36/systemd 252 evidence and integration inputs. The 2026-10-11 snapshot has 873 MiB RAM, only 147 MiB available and no swap; /var/lib and /opt share an ext4 root with 2.9G reported available. Preserve the 256 MiB incremental RAM ceiling and firm 2 GiB disk budget, but remeasure real headroom and complete-app usage before deployment. The ceiling does not establish that the host can spare that much memory.

Dashboard origin is `https://monitor.gabry.win` with existing wildcard TLS. Targets use private endpoints over WireGuard, authorized by D-21; private DNS already resolves and internal HTTPS uses Let's Encrypt certificates for `*.local.gabry.win`. Before deployment, refresh resource measurements and verify Nginx version, certificate coverage/renewal, backend port, DNS path, narrow ping-group permissions, and backup destination/access. Inspect only relevant existing Nginx/WireGuard configuration; do not redesign the network. Keep secrets out of handoff reports.

## Development and delivery

- An owner-provided Fedora x86_64 remote development machine is available through `remote-dev`. Use only `/home/gabriele/rust-develop/minimalMonitor` for this project's remote files, caches, builds and evidence. Follow the [Linux development access and workflow](linux-development.md); this machine is separate from the confirmed Debian 12/glibc 2.36 production baseline.
- Develop and run ordinary tests natively on Windows. Isolate OS-specific ping, service lifecycle and filesystem permissions behind small interfaces.
- Pin stable Rust and dependency versions at implementation time. Build the production release for `x86_64-unknown-linux-gnu` in a Debian 12-compatible build environment away from the production host, using glibc 2.36-compatible dependencies. Inspect artifact requirements and verify real execution on Debian 12. Native Fedora/glibc 2.43 test results alone do not qualify delivery. Preparing a compatible builder belongs to the assigned build/DevOps work; a musl build is optional only after DNS/TLS/ping compatibility tests.
- Test both Windows and the selected Linux baseline. A successful cross-compile alone does not prove Linux runtime behavior. The [Rust platform-support reference](https://doc.rust-lang.org/rustc/platform-support.html) documents target support; actual deployment compatibility still needs verification.
- Ship a stripped binary containing web assets, checksums, version/build information, dependency/license inventory, operator documentation and later-tested deployment templates. Do not require Rust, Node, compilers, Docker, or a SQLite server on the target.
- Embed/bundle the intended SQLite library and record its actual runtime version for advisory review. TLS trust roots and custom internal CA configuration must be documented and tested on Linux.

## Proposed filesystem layout

| Purpose | Proposed Linux location / access |
| --- | --- |
| Versioned executable | `/opt/minimalmonitor/releases/<version>/`; root-owned, service read/execute |
| Active executable reference | `/opt/minimalmonitor/current`; root-controlled |
| Nonsecret operator configuration | `/etc/minimalmonitor/config.toml`; root-managed, service-readable |
| Telegram token | `/etc/minimalmonitor/secrets/telegram-token`; owner-only or restricted service-group read |
| SQLite and state | `/var/lib/minimalmonitor/`; service writable, private |
| Persistent ownership lock | `/var/lib/minimalmonitor/owner.lock` inside the configured `state_dir`; private, never unlinked |
| Logs | Journal or dedicated rotated output; choose one primary sink |

The service and every local database command, including bootstrap/reset and offline migration/restore, must acquire the same exclusive OS lock at `state_dir/owner.lock` and retain it through database close. Stop the service before local commands. Preserve the lock file and state directory during restore; replacing/unlinking the lock could create a second lock inode. Do not use a separate runtime-directory lock or remove the persistent lock at startup/shutdown.

The future configuration reference must document listen address, public origin, state path, target policy, trust roots, secret-file path, retention and all limits. Invalid production settings fail startup with safe diagnostics. A Windows development profile can use local paths and loopback HTTP, but insecure cookies/bind settings must not leak into production mode.

## Integration sequence

1. Record current host/proxy memory and disk usage; confirm headroom and compatible artifact.
2. Create dedicated service identity and private state directories; securely bootstrap the admin locally.
3. Prove Linux ping permission using the intended group on both configured address families. If this fails, resolve the adapter/host requirement before release; do not quietly remove ping.
4. Start on loopback, verify liveness/readiness, and check HTTP/TCP/ping against explicitly authorized test endpoints.
5. Add one dedicated Nginx virtual host/location with TLS, forwarding, local health-route exclusion and scoped limits. Validate configuration before reload; verify existing sites after reload.
6. Confirm home-network checks use the existing intended routing/DNS, then configure the Telegram secret and chat. Send a test and observe a controlled down/recovery cycle.
7. Complete the acceptance/security/resource gates before declaring internet exposure ready.

## Service management and resource controls

Propose systemd MemoryHigh 96 MiB and MemoryMax 128 MiB for the Rust service; test cgroup accounting and pressure behavior before adopting them. Limits can trigger throttling/OOM and are not performance guarantees. Use restart backoff/start-rate limits, bounded stop time, restricted paths and no new privileges. Leave the existing shared Nginx service limits intact. Review the upstream [systemd execution settings](https://github.com/systemd/systemd/blob/main/man/systemd.exec.xml) and resource controls against the installed version.

Bound aggregate application and monitor-vhost logs to 64 MiB. Avoid changing system-wide journald retention in a way that removes unrelated services' logs; choose per-service storage or a verified namespace where available. Keep a small amount of actionable error metadata and rate-limit repeated failures.

## Backup and restore

The owner is considering NAS-initiated SSH pull backups. Prefer fetching a
completed, consistent SQLite snapshot produced through the supported service
backup mechanism. Do not copy live DB/WAL files independently or let an SSH
helper bypass the shared process-ownership contract. The NAS path, restricted
SSH account/key, collection schedule and remote retention remain operator inputs.
No backup automation or SSH access is authorized by this planning update.

Propose daily backup and before upgrades. Keep one local snapshot at most; preflight worst-case snapshot size and available reserve before starting. Use incremental SQLite backup, copy to an existing external destination if available, verify checksum/integrity and permissions, then rotate staging deliberately. If no external destination exists, disclose that the single local backup does not survive host/disk loss.

Back up nonsecret operator config separately; protect the Telegram token through the operator's existing secret backup method. Database backups contain private target/history information. Default recovery objectives are up to 24 hours data loss for a restored daily backup and a documented manual restore in 30 minutes, subject to rehearsal and infrastructure availability.

Restore with the service stopped: preserve the damaged original, restore a verified snapshot into staging, run database integrity and schema compatibility checks, replace state atomically where supported, revoke restored sessions, restart, and confirm new observations and Telegram state. Do not send obsolete pending alerts without applying notification expiry/ordering rules. Verify the recovered instance does not run alongside another scheduler.

## Upgrade and rollback

Keep at most current and previous release artifacts inside the disk budget. Preflight space including migration/backup temporary files, verify checksums, back up, stop service, switch binary, migrate, restart and smoke-test. Publish migration compatibility explicitly.

Binary rollback is safe only if the old binary supports the current database schema. Otherwise stop and restore the matching pre-upgrade database, acknowledging loss of subsequent observations/configuration. Never automatically downgrade schema. Retain a recovery path when readiness fails and record exact rollback evidence.

## Operational checks

The dashboard should expose last scheduler progress, persistence health, retention window, disk pressure, alert backlog/failure and version. Local health checks must not label target outages as process failure. Add an independent external watchdog for the monitor when practical; shared-host or WireGuard failure domains remain visible limitations. Provider DDoS mitigation complements local limits; setting up a new external protection service is outside this planning task.

## WP-06 implemented operator contract (2026-10-26)

The earlier future-deliverable wording describes the specification baseline.
WP-06 now supplies [tested preparation and an operator runbook](../../deploy/README.md)
and [evidence](../agents/reports/WP-06.md); no production changes were applied.
D-26 records implementation details and the [fresh read-only environment](production-environment.md#read-only-wp-06-inspection-2026-10-26).

The supported snapshot mechanism is explicitly **offline**: stop service, run
`minimalmonitor backup CONFIG` under the service identity, then restart and check
readiness even on failure. Every CLI uses the persistent owner lock. A completed
standalone `recovery.db` is private, immutable until deliberately retired, and
NAS-readable through a forced fixed-file command only. No live backup API or
competing DB reader bypass is introduced. Existing recovery or migration snapshots
block another snapshot; do not auto-delete a recovery point to permit upgrade.

`minimalmonitor restore CONFIG` requires a checked snapshot of this release's
exact schema, a conservative disk preflight, private staging and exclusive
ownership. It clears sessions, preserves damaged main/sidecars and retains
notification cooldown/history. A durable interruption marker blocks startup;
ambiguous interrupted-file sets require explicit operator recovery, not automatic
marker deletion. Full-size recovery may need verified off-host collection and
local retirement of damaged evidence before satisfying the unchanged reserve.
Use a temporary private recovery config pointing at the same state directory
with the optional token field omitted if the token file is unavailable; no sender
runs in recovery commands. Never put the token in arguments or config text.

Proposed port 18080 was observed unused. Nginx monitor-only zone reservation is
4 MiB; vhost request/error logs are disabled to bound growth and prevent raw URI
leaks, with safe app diagnostics in a separate bounded journal namespace. No
shared journald/Nginx limits or WireGuard routes are changed. Namespace journal
metadata/current-file overshoot must still be measured within the 64 MiB total.

The full production unit's filesystem sandbox remains unverified at runtime:
Debian rootless nesting returns 226/NAMESPACE. A test-only override measured
limited lifecycle/resources; it is not part of deployment. Retain production
hardening and require target-kernel verification under an explicit assignment.

### WP06-R1: explicit continuation after interrupted replacement (2026-10-27)

The corrected supported command is `minimalmonitor restore-resume CONFIG`; follow
the executable [operator procedure](../../deploy/README.md#resume-an-interrupted-replacement-wp06-r1).
Ordinary `restore` and startup continue to reject the marker. The resume command
itself is the only persistent owner-lock holder; any external evidence-export
lock must be released before invoking it. There is no child CLI/lock handoff.

A ready stage is consumed only after each original main/sidecar component has
been durably moved to its matching damaged filename. Resume finishes remaining
moves or verifies an already installed main; it never opens a fractured original
SQLite set. Candidates must be compatible standalone DELETE-journal files with
zero restored sessions. New markers contain a private 32-byte SHA256; an exact
match is required. Legacy empty markers retain the private protocol layout checks
but have no fingerprint; unexplained manual edits/loss require investigation.

Every resume counts all retained files plus future installed-main/WAL growth,
preserving the unchanged reserve/2 GiB limit. It makes no new DB copy and no
original/snapshot cleanup. It closes verification handles and flushes the ready
main/directory before removing the marker. Failed validation, ambiguity or budget
admission leaves startup blocked. Retain and verify the full evidence set off-host
before any later deliberate original/staging cleanup. See the correction evidence
in [WP-06](../agents/reports/WP-06.md#wp06-r1-correction-2026-10-27). Independent
[re-review](../agents/reports/WP-06-review.md#re-review-and-closure-2026-10-27) closes
WP06-R1 and accepts scoped preparation; production acceptance remains open.

### Live observation after deployment (D-27)

The owner waived the mandatory 24-hour pre-release soak on 2026-10-29 and chose
to assess sustained behavior live. After an explicitly assigned deployment,
record the deployed artifact and observe ordinary operation: process/cgroup
memory and host headroom, CPU, disk/WAL/journal growth, dashboard responsiveness,
check timeliness/coverage, delivery faults, restarts and OOM events. Use the
existing acceptance thresholds and 256 MiB/2 GiB ceilings; no additional runtime
service or fixed observation duration is required by this decision.

Keep existing sites healthy and use the deployment runbook's stop/rollback
procedure if the new service causes resource pressure or regression. Live
observation uses normal traffic and actual incidents; it does not authorize
intentional flooding, storage exhaustion or disruption of home targets. Record
actual duration and limitations when reporting results. Other deployment and
release gates remain; see [D-27](../decisions.md#d-27-skip-the-24-hour-pre-release-soak-confirmed-2026-10-29).
