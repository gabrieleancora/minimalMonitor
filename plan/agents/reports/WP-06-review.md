# WP-06 independent review (2026-10-27)

Status: **WP06-R1 closed after independent re-review; WP-06 accepted for scoped preparation handoff**.
Production acceptance remains separately open. WP-07 is ready for separate owner
assignment and remains unassigned. The original finding and first-review evidence
below are historical; see the closure section at the end.

## WP06-R1 - P2: interrupted-restore instructions cannot complete as written

Locations: [operator runbook](../../../deploy/README.md), lines 167-173;
[restore preconditions](../../../src/storage/recovery.rs), lines 115-124;
[current interruption check](../../../validation/wp06/recovery.py), lines 72-75.

After interruption during replacement, the durable `restore-in-progress` marker
correctly prevents normal startup. The runbook instructs the operator to retain
that marker, install a verified database set, revoke sessions through a successful
supported restore, and only then retire the marker. However, `restore` rejects an
existing marker before doing any work. It also rejects `restore.tmp` and
`damaged.db`, which are expected artifacts of the interrupted operation. Holding
the persistent owner lock in another process while invoking the CLI would also
prevent the CLI from acquiring it. The documented sequence therefore cannot
reach its successful-restore step. This leaves a recoverable interruption without
an executable supported recovery procedure; it is not evidence of lost data.

The supplied test only creates the marker, checks startup refusal, and unlinks
it. It does not rehearse recovery from partial renames or completion before marker
removal. Successful ordinary restore tests do not close this gap.

Required correction: provide a concrete, executable manual procedure or supported
resume path. Specify artifact handling and exclusive-lock ownership/handoff,
keep service startup prevented until a verified durable database with revoked
sessions is ready, preserve the lock inode and original main/sidecar associations,
and retain verified evidence off-host before deliberate cleanup. Do not solve
this by blindly deleting the marker or weakening ordinary startup checks.
Rehearse the documented procedure at representative interruption boundaries
(before original renames, after partial renames, and after new-main installation
but before marker removal), checking readiness, session revocation, retained
notification state and disk limits. This closes existing V-04/V-08 recovery
requirements and D-26; automatic recovery is not required.

## Independent validation

- Windows: `cargo fmt --all -- --check`, `cargo clippy --locked --all-targets --offline -- -D warnings`, `cargo test --locked --offline` and `cargo build --locked` passed using installed stable tooling. **94 Rust tests passed**. Existing CLI recovery runner passed seven checks; preflight runner passed two tests.
- Existing isolated Debian 12 development container: `cargo test --locked --offline` passed **95 tests**, with one namespace-only denied-ping test ignored. Eight release-CLI recovery checks, seven Nginx TLS/HTTP2/canary checks, five fake-SSH NAS collector checks and two preflight tests passed. Container ran without external networking, with dropped capabilities, no-new-privileges and ping allowed only for test GID 1000. No production host was contacted.
- Debian formatting/clippy were **not independently rerun**: the existing image lacks those components with rustup auto-install disabled. An initial `stable` override also failed because only pinned 1.98.1 is installed. No components were installed. The worker's recorded Debian formatting/clippy passes remain worker evidence, separate from this review's passing Windows checks and Debian tests.
- Before rerun, all 79 selected current local/remote validation inputs matched after LF normalization. Package verifier passed: 476 entries, 55 matching source/operator hashes, safe archive modes/paths and maximum GLIBC symbol requirement 2.34. Archive SHA256: `78e4ed53d3c4a5f3e59e9a76d4e564eda478b3a628ae37d033f342281c2f42d5`.
- The worker's separate denied-ping, systemd lifecycle, rollback and short resource measurements were inspected, not independently repeated. Full systemd protections could not run in the worker's nested environment; the reduced lab override is correctly disclosed.

## Plan relevance and remaining gates

D-26's offline snapshot choice, Debian packaging, scoped proxy/service/ping
configuration, bounded NAS collection and explicit disk preflight fit the agreed
minimal deployment. The plan updates are relevant and distinguish preparation
from production qualification. Keep their evidence; correct R1 and obtain an
independent re-review before accepting this package's scoped handoff.

Production headroom is still unqualified: the latest recorded MemAvailable is
91.4-99.8 MiB without swap. Short small-fixture measurements do not establish
normal-load margin or full-size recovery capacity. Full hardened-unit behavior,
private DNS/TLS, certificate renewal, live Telegram and NAS operation, log bounds,
full-size restore/RTO and WP-07's sustained/fault qualification remain open as
already documented. These are existing gates, not additional implementation
findings. Production changes and WP-07 require separate owner assignments.

This review changes planning/status documents only. No application or maintained
test was changed, no agent dispatched, and no commit, deployment or production
configuration change was made.

## Re-review and closure (2026-10-27)

**WP06-R1 is closed. WP-06 is accepted for scoped preparation handoff.** No new
blocker was found in the correction. Production and full-release gates remain
open; WP-07 is ready for a separate owner assignment, not started by this review.

The explicit `restore-resume` command acquires the persistent owner lock itself
and keeps it through candidate verification, original-file preservation, durable
replacement and marker removal. Normal startup and ordinary restore still fail
closed with a marker. The runbook now gives a usable command, describes the three
artifact layouts and specifies releasing an evidence-export lock before invoking
the CLI. It no longer requires ordinary restore to succeed before marker removal.

Code review confirms bounded candidate hashing, exact schema and standalone-file
checks, zero restored sessions, new-marker fingerprint matching, duplicate-part
refusal, unchanged disk/reserve admission and original sidecar associations. The
legacy empty-marker path has no fingerprint and retains the documented provenance
requirement. No dependency, database schema or steady-state task was introduced.
The accompanying D-26/deployment/acceptance changes are relevant and consistent.

Independent checks:

| Check | Result |
| --- | --- |
| Windows `pwsh -NoProfile -File validation/wp06/run-windows.ps1` with project-local Cargo cache, offline Cargo and rustup auto-install disabled | Formatting, warning-denied clippy, locked tests/build, ordinary recovery, interrupted recovery and preflight all passed; **96 Rust tests** |
| Debian 12 existing correction checkout, pinned Rust 1.98.1 | `cargo test --locked --offline` and `cargo build --release --locked --offline` passed; **98 Rust tests**, one existing namespace-only denied-ping test ignored |
| Native interruption regressions on both platforms | Six actual durable restore boundaries and a second interruption during resume passed; legacy marker, lock exclusion, original bytes, revoked sessions and retained notification state covered |
| Maintained interrupted-restore CLI runner on both platforms | Six phase/marker success combinations and four unchanged-state refusal cases passed; successful continuation followed by real readiness |
| Ordinary recovery and preflight | Seven Windows/eight Debian recovery checks and two preflight tests on each platform passed |
| Corrected bundle verifier | 476 archive entries and 55 current normalized source/operator hashes passed; maximum GLIBC requirement 2.34 |

All 82 selected current local/remote source and validation inputs matched before
rerun. Debian ran in an ephemeral, offline container with capabilities dropped,
no-new-privileges and ping permission limited to test GID 1000. No source transfer,
shared tooling installation or production connection was needed. Windows logs
are in `validation/wp06/evidence/windows-20261027-215558/`; Debian rerun results
were captured in this review's tool output. The corrected archive SHA256 is
`0c87cdaa17fea51c844c15b8759865f061979b81876ad1d27cf279a4e9dffd29`.

Debian formatting/clippy were not independently repeated: the base image lacks
those components and this rerun kept auto-install disabled. The worker's passes
with disposable-container component installation remain separate evidence;
Windows formatting/clippy were independently repeated and passed. Earlier proxy,
NAS collector, lifecycle, denied-ping and resource evidence was retained without
unnecessary repetition for this offline-recovery correction.

These controlled boundary failures and small fixtures do not establish power-cut
behavior, full-size restore/RTO, full hardened-unit operation, normal-load RAM
margin or 24-hour resource qualification. Existing live NAS/Telegram, private
DNS/TLS, certificate renewal and production integration gates are unchanged.
Updated planning status and links only; no application/test edits, commit,
deployment, production change or agent dispatch was made.
