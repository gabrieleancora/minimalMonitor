# WP-07 independent review (2026-10-29)

Status: **WP07-R1/R2 remediation accepted; WP-07 qualification remains incomplete
and release remains blocked.** Reviewed committed input `e455702` against the
accepted WP-06 base `aba8fdd`. No additional application defect was established
in the reviewed dependency changes. This is not acceptance of the full package.

Owner update after this review (2026-10-29): [D-27](../../decisions.md#d-27-skip-the-24-hour-pre-release-soak-confirmed-2026-10-29) waives the mandatory 24-hour pre-release test and moves sustained observation to live operation. This supersedes the original duration gate; it is a waiver, not a test pass. Other open acceptance checks remain.

## Findings disposition

The four dependency changes retain existing features and package count:
webpki-roots 1.0.10, rustls-webpki 0.103.16, rustls 0.23.46 and Tokio 1.53.3.
Manifest/lockfile inspection and the corrected package hashes agree. Probe and
Telegram production configurations use the patched embedded roots and ordinary
rustls verifier; the new tests exercise that verifier with fresh positive controls
and all eight distrusted public-key fixtures. Their specific `CertDistrusted`
assertions avoid passing because of unrelated expiry/signature/name failures.
The old-dependency failure log was inspected; this review independently reran the
patched tests, not the old-package build.

The published patched floors were checked against upstream RustSec on 2026-10-29:
[roots 0381](https://rustsec.org/advisories/RUSTSEC-2026-0381.html),
[verifier 0382](https://rustsec.org/advisories/RUSTSEC-2026-0382.html),
[rustls 0346](https://rustsec.org/advisories/RUSTSEC-2026-0346.html),
[0347](https://rustsec.org/advisories/RUSTSEC-2026-0347.html),
[0348](https://rustsec.org/advisories/RUSTSEC-2026-0348.html),
[0349](https://rustsec.org/advisories/RUSTSEC-2026-0349.html) and
[Tokio 0386](https://rustsec.org/advisories/RUSTSEC-2026-0386.html).
The current versions meet those floors. **Close WP07-R1/R2 for this artifact**;
retain their historical findings for the pre-fix artifact. This does not close
native-library review or assert that no unknown vulnerability exists.

## Outstanding acceptance gates

These are existing report blockers, not newly discovered implementation bugs.

| Existing blocker | Required before closure |
| --- | --- |
| WP07-B1 / V-07, amended by D-27 | Mandatory 24-hour pre-release duration waived by the owner; sustained trends move to live observation. Remaining bounded baseline/fault evidence still needs disposition, including actual tabs, synchronized failures/all-target timeouts, Telegram load/failure, login pressure and scheduler-start p99. No fixed live observation duration is required. |
| WP07-B2 / V-04/V-08 | Controlled real filesystem exhaustion and log pressure, complete incremental allocation through backup/upgrade, and maximum-supported recovery space/time. Small snapshots and SQLite/preflight simulations do not replace these. |
| WP07-B3 / V-07/V-09/V-10 | Full hardened service on the production kernel, narrow ping, private DNS/TLS/routing, existing-site checks, renewal and fresh normal-load memory margin. Production changes require their own authorized assignment. |
| WP07-B4 / V-11 | Explicitly authorized live Telegram channel test/down/recovery delivery and permission verification. |
| WP07-B5 remainder | Native distribution/runtime dependency review and final qualification of the patched artifact. Cargo remediation is accepted; the stored advisory comparison is snapshot-scoped. |
| WP07-B6 / V-04/V-10 | Actual NAS transport, schedule/retention and operational recovery/RPO/RTO evidence, after the necessary operator inputs and authorization. |

The report and plan changes are relevant and candid about these limits. They
preserve the RAM/disk/retention requirements and distinguish controlled results
from production readiness. Do not mark WP-07 complete or enable internet release
on the strength of its short run. The next development-environment qualification
work is B1/B2 and the remaining native dependency review; live checks are separate.

## Independent validation

| Check | Result |
| --- | --- |
| Windows pinned toolchain, project-local offline Cargo cache | Formatting, warning-denied Clippy all targets, locked tests and release build pass; **98 Rust tests** |
| Isolated Debian 12 container, pinned Rust 1.98.1 | Locked/offline tests and release build pass; **100 Rust tests**, one namespace-only denied-ping case ignored |
| Patched TLS regressions | Both tests pass independently on Windows and Debian |
| Release wire-security runner | Pass on both platforms: private routes, Host/identity, CSRF/body/header limits, bounded invalid logins, SQLite contention/recovery and slow clients |
| Windows interrupted-recovery runner | All ten phase/refusal cases pass |
| Debian real Nginx TLS/HTTP2 runner | Seven checks pass, including unrelated-site canary across reload/rate limiting |
| Offline advisory matcher | Three tests pass; rerun against the recorded 3,002-record snapshot and 166 registry versions finds zero matches and zero unresolved shapes |
| Corrected review archive | All 476 entries/checksums and 55 current source/operator hashes pass; required GLIBC maximum remains 2.34 |

Local commands/results are retained under `target/wp07-review-20261029/`.
Debian used the existing `validation/wp07/run-fixes-20261028` checkout, with no
external container network, dropped capabilities, no-new-privileges and ping
limited to GID 1000. Of 95 selected local/remote inputs, 92 matched; the only
mismatches were `validation/wp07/check-docs.py`, its README and `run-browser.ps1`.
None is used by the independently executed Debian tests. No source transfer was
needed. Debian formatting/clippy remain worker evidence: this independent run
used the base image without installing its missing optional tooling components.

Both rebuilt release hashes match the worker's correction evidence:

- Windows: `843e0925f6e395e1f28b00e14ae2d7c31e700f2ea58f9e922edb63374ba6bff2`.
- Debian: `f09740c4507d0e392c27bca06d8a145945d9e0413bc8335d07e82d3467d77954`.
- Verified corrected archive: `5017a6386a6ed45627befc07f07c61688835aea6bb7590c8114254a75b37e5bb`.

All 15 fix/fixture input hashes match the worker's manifest. Recomputed RSS,
sampled cgroup/state/WAL peaks and one-core CPU from all 600 saved samples agree
with the corrected short-run result: 29.42 MiB peak RSS and about 0.510% CPU.
The result explicitly says `release_qualified=false`. This checks the recorded
measurement arithmetic, not an independent repeat of the run. Browser logs
contain 37 original and 17 focused passes; browser, separate denied-ping, full
resource and NAS rehearsals were inspected as worker evidence rather than rerun.
The advisory archive is the recorded snapshot, not a new ecosystem download.

No long soak, production access, real channel message or NAS transfer was started.
Only review/status documents changed; application/tests were not edited and no
commit, deployment or agent dispatch was made.
