# WP-06 operator runbook

Status: reviewable deployment preparation; **not production authorization**.
The owner must separately assign installation/reload/production tests. Do not run
these operator steps merely because templates exist. See
[WP-06 evidence](../plan/agents/reports/WP-06.md) for actual tested scope and gates.
No compiler, container engine or Python runtime is required by the Rust service.
`preflight.py` is an optional operator tool (Python 3); NAS scripts run on the NAS.

## Build and inspect away from production

Build `deploy/build/Containerfile` with rootless Podman in the approved Linux
project root. Put image storage, runroot, tmpdir, source and Cargo caches there.
Run `bash deploy/build/build.sh` inside the Debian 12 image with the workspace
mounted at `/work`, as its non-root owner. Set `WP06_BUILDER_IMAGE` to the resolved
image ID/digest. The test network namespace needs only that non-root GID in
`net.ipv4.ping_group_range`; do not change the development host's range.
The runner checks fmt, warning-denied clippy, locked tests, release execution and
CLI recovery, then packages an allowlist into `target/wp06-package/`.

Inspect `BUILD.json`, `DEPENDENCIES.json`, `Cargo.lock` and `SHA256SUMS`.
Record the source revision plus diff hash, image digest, Debian packages and
SQLite version; package a dirty tree only if its exact input manifest is retained.
The license-expression inventory is not bundled third-party license texts:
review redistribution obligations and supply any required notices before release.
The certificate roots are embedded webpki roots; the application does not use
`SSL_CERT_FILE` or environment proxies. Operator-only extra probe roots are DER
files (16 files/128 KiB aggregate maximum). Telegram always uses its fixed public
root set. Current production internal Let's Encrypt targets need no custom root.

## Read-only production prerequisites

Refresh the recorded Debian 12/glibc 2.36/systemd 252 baseline, `MemAvailable`,
CPU/load, swap, filesystem free bytes and dedicated incremental path totals.
Measure normal load, not one quiet sample. Complete-app peak + measured extra
proxy and private journal-daemon usage + an explicit operating margin must fit actual available headroom.
The old 147 MiB snapshot does not pass simply because 256 MiB is the ceiling.

Inspect only relevant Nginx server configuration and version, wildcard SAN/expiry
and renewal mechanism (never private-key contents), port 18080 availability,
private DNS resolution, selected `ip route get` paths and WireGuard AllowedIPs
for the owner-approved ranges. Never collect WireGuard private keys, `wg showconf`
or an indiscriminate `nginx -T` into reports. Use one owner-selected controlled
home endpoint to test reachability; do not scan the ranges. Record unrelated-site
canary URLs/statuses before any assigned reload and repeat afterwards.

## Install under a separate production assignment

1. Verify artifact hashes against the transferred manifest; unpack into a new,
   root-owned `/opt/minimalmonitor/releases/<version-build>/` directory using
   `tar --no-same-owner --no-same-permissions`; verify root ownership and no
   group/world write bits after extraction. Keep at
   most current and previous release; include archive/unpack duplication in the
   128 MiB binary/config allowance. No target-host builds. Review dependency
   advisories and distribution notices before publishing.
2. Create a dedicated fixed user/group `minimalmonitor`, locked password, no
   login shell/home. Create `/var/lib/minimalmonitor` owned by it, mode 0700;
   config directory root-owned/service-group-readable, config 0640. Keep the
   state directory and persistent `owner.lock` inode through every operation.
   Never recursively chown or clean paths belonging to another service.
3. Review `config/production.toml`. Port 18080 is a proposed default requiring an
   availability check. The only private grants are confirmed D-21's two ranges,
   all TCP ports and independent ping. Hard metadata exclusions still apply.
   Provision Telegram token out of band, 0600, owned by the service identity;
   uncomment the file path only when provisioned. Config contains no token.
4. Review existing `ping_group_range` and all its legitimate users. Substitute
   the dedicated fixed GID in `sysctl/ping.conf.in` only if it preserves them.
   One contiguous kernel range cannot encode arbitrary disjoint groups. Stop for
   an owner decision on a conflict; never broaden the range, grant CAP_NET_RAW
   or remove ping silently. Test v4/v6 as the service identity with zero
   capabilities. Preserve WireGuard/DNS/firewall configuration and routes.
5. Set a root-controlled `/opt/minimalmonitor/current` symlink. With the service
   stopped, run `sudo -u minimalmonitor /opt/minimalmonitor/current/minimalmonitor
   admin-bootstrap /etc/minimalmonitor/config.toml` on an interactive terminal.
   The prompt hides input. Never put credentials in arguments or pipelines.
6. Install the service template and the **private namespace** journal drop-in at
   `/etc/systemd/journald@minimalmonitor.conf.d/limits.conf`. Validate against
   systemd 252. MemoryHigh/Max=96/128 MiB, swap=0, empty capability sets, only
   AF_UNIX/INET/INET6 and state-directory writes. No shared Nginx limit change.
   Namespace journal files can exceed retention limits by a current file and
   metadata; measure total application logs against the 64 MiB allocation.
7. Before enabling, check fresh resource evidence and operating margin. Start
   on loopback, check `/health/live` and `/health/ready`, auth and scheduler.
   `systemctl is-active` alone is not readiness. A target failure is not an
   application liveness failure. Check `memory.events`, `MemoryPeak`, restart
   count, filesystem usage and private journal. Never auto-restart on target down.
8. Include `nginx/http.conf` once within existing `http{}`; copy `proxy.conf` to
   `/etc/nginx/minimalmonitor/proxy.conf` and add the dedicated site. Replace TLS
   placeholders with the **existing verified wildcard** paths; preserve current
   renewal hooks and reviewed shared TLS policy. Do not copy certificate keys.
   `nginx -t` must pass before any separately assigned reload. HTTP/2 syntax is
   Debian Nginx 1.22-compatible; inspect installed version. Health is excluded;
   Host and X-Real-IP are overwritten. `limit_req` settings must both be present
   in the login location because location declarations replace inheritance.
9. Verify HTTP redirect, TLS/SAN/chain, secure cookies/auth/Origin/CSRF, private
   health exclusion, bounded HTTP/1 and HTTP/2 requests and existing-site canaries.
   No monitor request logs are written (URI/cookie leakage and flood growth are
   avoided); the app's namespace journal and authenticated health give safe
   diagnostics. This is an explicit log choice, not a global log configuration.
10. Select explicit authorized HTTP/HTTPS/TCP/ping endpoints over existing
    WireGuard routes. Verify the Telegram channel posting permission and a
    user-authorized test/down/recovery cycle; this contacts channel members.
    Complete WP-07/release gates before declaring internet readiness.

## Consistent NAS pull backup

`minimalmonitor backup CONFIG` is an offline command. A timer must stop the
service first and restart it in a failure-safe operator wrapper; do not run a
competing DB process while the service owns the lock. This release intentionally
chooses brief scheduled downtime over adding a live backup API.

1. Check free space and incremental totals. Existing `recovery.db`,
   `pre-migration.db`, partial recovery or preserved damaged state blocks a new
   backup. Collect/verify the old snapshot off-host before deliberately retiring
   it; never auto-delete the only recovery point.
2. Stop the service, confirm inactive, then run as the service identity:
   `/opt/minimalmonitor/current/minimalmonitor backup /etc/minimalmonitor/config.toml`.
   It locks the persistent inode, validates exact schema, uses bounded SQLite
   backup steps, includes committed WAL pages, verifies integrity and publishes
   `state_dir/recovery.db` only after flushing a standalone snapshot. It does
   not alter the lock, bypass permissions or run probes/sender. On failure a
   partial `recovery.tmp` may remain; inspect/retire deliberately before retry.
3. Record `sha256sum` and size of the completed file. Restart and check readiness
   even if backup failed. Backup duration and observation gap count toward RPO.
4. Only after publication let the NAS fetch the immutable file. Review
   `backup/authorized_keys.example` and `backup/sudoers.example`; provision a
   dedicated restricted SSH identity, NAS source CIDR, strict host-key pinning,
   `restrict` forced command and exact cat-only sudo rule. It cannot run SQLite,
   list files, forward ports or read the token. `visudo -cf` must pass. Do not
   grant access to the database directory or copy live monitor.db/WAL pieces.
5. NAS writes a temporary local file, checks transfer exit status, checksum,
   SQLite integrity and application/schema identity, then atomically publishes
   it on NAS storage with private ACLs/encryption/retention. Only then acknowledge
   collection and consider retiring local staging. A failed pull never replaces
   the last good NAS backup. The local completed file is immutable until retired;
   do not rotate it while a pull is active.

NAS address, public key, source CIDR, destination, schedule, retention, encryption
and operational ownership are still owner inputs. No timer, SSH account or live
NAS schedule is installed by WP-06. `backup.sh` is a tested root operator wrapper
that stops this service, runs its non-root backup and restores its prior active
state even on failure. `pull.py` is the NAS-side bounded collector (512 MiB,
60-second transfer, expected trusted SHA256, SQLite checks and no-overwrite
publication); its transport tests use a fake SSH source, not a real NAS. Default proposal: daily snapshot and before
upgrades, <=24 h RPO, 30 min manual RTO subject to actual rehearsal. Config is
backed up separately; token uses the operator's secret backup process.

## Restore and interruption recovery

Stop/disable restart while restoring. Verify an off-host snapshot checksum,
privacy, schema and provenance before placing it as private
`/var/lib/minimalmonitor/recovery.db`; installation must not overwrite an existing
recovery point. Use the release that supports the snapshot's **exact schema**.
Run `minimalmonitor restore CONFIG` as the service identity. It refuses active
ownership and newer/older/foreign/corrupt/symlink snapshots. It stages a checked
copy, revokes all sessions, preserves cooldown/outbox/history, and saves the
original main and sidecars as `damaged.db*`. It never restores `owner.lock`.

A disk preflight includes existing state, staged copy and journal, main/WAL
ceilings plus the full 128 MiB binaries, 64 MiB logs and 800 MiB reserve. Large
recovery sets can be refused even when free disk is plentiful: collect and verify the
damaged original off-host, then deliberately retire its local copy under an
explicit recovery assignment before retrying. Moving it elsewhere on this host
does not remove it from the incremental allocation. Do not spend the safety reserve or
remove the only verified backup to force admission.

### Resume an interrupted replacement (WP06-R1)

The durable `restore-in-progress` marker exists before any original-file rename.
Keep the service stopped and suspend any operator start/backup automation while
recovering. Normal startup remains blocked by this marker. **Do not unlink it,
rename database parts by hand, or call ordinary `restore` against this state.**

1. Inventory the complete state directory without opening any original SQLite
   main/sidecar fragments. Keep `owner.lock` in place. Preserve the whole artifact
   set with filenames, sizes and checksums for later off-host verification. If an
   evidence-export process takes `owner.lock`, let that process finish and release
   it before the next step. Do not hold an external `flock` around the CLI: the
   command itself must be the sole lock owner. Never copy individual live DB/WAL
   files or combine an original sidecar with the restored main.
2. Use this corrected release (same exact database schema) and run:

   ```sh
   sudo -u minimalmonitor /opt/minimalmonitor/current/minimalmonitor restore-resume /etc/minimalmonitor/config.toml
   ```

   It acquires the existing `state_dir/owner.lock` once and retains it through
   all checks, closed SQLite handles, renames, flushes and marker removal. It does
   not start a scheduler/sender, execute another database process, or require a
   lock handoff to a child CLI. Missing token files can use the private recovery
   config described in the deployment contract, with the same state directory.
3. The command recognizes these protocol states; all paths are in `state_dir`:

   | Interrupted point | Expected artifacts | Continuation |
   | --- | --- | --- |
   | Before original renames | Private ready `restore.tmp`; original `monitor.db` and any sidecars; marker | Preserve each original component as the same `damaged.db` suffix, then install the stage |
   | After some original renames | Ready stage remains; each original component is at either its `monitor.db` name or its corresponding `damaged.db` name, never both | Move only remaining components; do not open/reconstruct the fractured original set |
   | After new-main installation, before marker removal | No stage; ready `monitor.db` with no monitor WAL/SHM/journal; originals under `damaged.db*`; marker | Verify the installed main, flush it and retire the marker |

   Every ready candidate must be a standalone DELETE-journal SQLite file of the
   exact supported schema, pass integrity/foreign-key checks, and already contain
   **zero restored sessions**. New restores record its SHA256 in the private
   marker; resume requires that exact fingerprint. Original WP-06 empty markers
   are also supported for these private protocol layouts using the same strict
   candidate/session/layout checks. Legacy markers have no fingerprint: retain
   known snapshot/stage provenance and escalate unexplained edits or missing parts.
4. Resume makes no database copy and never overwrites an existing saved original.
   It checks the **entire** state directory, all retained fragments and future
   installed-main/WAL growth against the unchanged 2 GiB limit and 800 MiB reserve.
   Each original rename is flushed independently. Interruption during resume can
   run the same command again. Conflicting duplicate parts, unrevoked sessions,
   bad fingerprints/schema, unexpected sidecars or disk pressure fail closed;
   the marker stays. Do not clear it to force startup. After verified off-host
   collection, deliberate local retirement of damaged evidence may be necessary
   to satisfy the budget; relocating it elsewhere on this host still counts.
5. Only after successful command exit, start the service and verify readiness,
   login with a fresh session, monitor definitions/history and Telegram delivery
   state. A separate start attempt during recovery cannot acquire the lock; before
   completion it also cannot pass the marker guard. All originals and the source
   snapshot remain locally preserved. Collect and verify them off-host before
   deliberate cleanup under a separate stopped-service exclusive-lock operation.
   Do not keep another process holding that lock when invoking any native CLI.

A missing candidate, malformed marker, or layout outside this protocol requires
operator investigation with evidence retained. No automatic schema downgrade or
blind marker deletion is a supported fallback. A stage left **before any marker
was created** is not a resume state: ordinary originals were not renamed; verify
and retire that abandoned stage under exclusive ownership before a new restore.

After success verify readiness, login (old sessions must fail), monitor definitions,
unknown outage coverage, retained incidents and notification state. The ordinary
sender reapplies expiration/ordering and persistent provider cooldown before
sending; do not erase queued records or claim exactly-once Telegram delivery.
Keep damaged evidence until checks pass, then collect it off-host and deliberately
retire local `damaged.db*` to recover the single snapshot allowance.

## Upgrade and rollback

Preflight current + previous binaries, archive/unpack, main/WAL, migration staging,
one snapshot and the full reserve within 2 GiB. Stop, back up, collect/verify NAS
copy and record schema/version/checksums before switching the root-controlled
symlink. Schema-changing startup makes `pre-migration.db` and refuses to coexist
with `recovery.db`; collect/retire the latter deliberately only after off-host
verification. Start, wait for readiness and smoke-test auth/probes/incidents/
notifications/canaries. Do not automatically delete a failed release or snapshot.

For the **same schema**, stop, switch to the verified previous binary, restart
and check readiness. To revert a schema change, stop, select the matching old
binary and matching pre-upgrade snapshot, then use that binary's supported
recovery procedure. Older releases without the restore CLI need their separately
reviewed offline recovery path. Never feed an unsupported schema to an old
binary or perform an automatic schema downgrade. Restoring loses subsequent
observations/config changes and invalidates sessions; disclose that loss.

Local CI: use validation/wp06/run-windows.ps1 and run-debian.sh in the source
repository. Hosted GitHub Actions was explicitly omitted at the owner's request.
