"""Prove the TLS regressions fail against old crates in an isolated test package.
Offline, no production executable, no edits to the application manifest/lockfile.
"""
from pathlib import Path
import subprocess
import tempfile

root = Path.cwd().resolve()
work = Path(tempfile.mkdtemp(prefix='wp07-old-tls-', dir=root / 'target'))
(work / 'Cargo.toml').write_text(f'''[package]
name = "wp07-old-tls-regression"
version = "0.0.0"
edition = "2024"
publish = false
[workspace]
[dependencies]
rustls = {{ version = "=0.23.45", default-features = false, features = ["ring", "std", "tls12"] }}
webpki = {{ package = "rustls-webpki", version = "=0.103.15", default-features = false, features = ["ring", "std"] }}
webpki-roots = {{ version = "=1.0.9", default-features = false }}
tokio-rustls = {{ version = "=0.26.6", default-features = false, features = ["ring", "tls12"] }}
rcgen = {{ version = "=0.14.10", default-features = false, features = ["crypto", "ring"] }}
[[test]]
name = "tls_distrust"
path = "{(root / 'tests/tls_distrust.rs').as_posix()}"
''')
result = subprocess.run(['cargo', 'test', '--offline', '--manifest-path', str(work / 'Cargo.toml'),
                         '--test', 'tls_distrust'], capture_output=True, text=True, timeout=180)
evidence = root / 'validation/wp07/evidence/fixes'
evidence.mkdir(exist_ok=True, parents=True)
(evidence / 'tls-before-fix.log').write_text(result.stdout + result.stderr)
assert result.returncode == 101
assert 'test result: FAILED. 0 passed; 2 failed;' in result.stdout
assert 'bundled_public_roots_exclude_distrusted_emsign_anchor ... FAILED' in result.stdout
assert 'distrusted_public_keys_fail_verification_while_fresh_keys_pass ... FAILED' in result.stdout
print('Expected baseline: both regressions fail against pre-fix TLS crates; application lockfile unchanged.')
