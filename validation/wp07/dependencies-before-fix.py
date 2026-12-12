"""Run the security regressions against old crates in an isolated offline package."""
from pathlib import Path
import datetime
import subprocess
import tempfile

root = Path.cwd().resolve()
baseline = '95725f5b64bbc529f7950e1816ab64e243757957'
work = Path(tempfile.mkdtemp(prefix='wp07-old-dependencies-', dir=root / 'target'))
(work / 'src').mkdir()
(work / 'src/lib.rs').write_text('')
manifest = subprocess.check_output(['git', 'show', f'{baseline}:Cargo.toml'], text=True)
manifest = manifest.replace('path = \'validation/wp05/fixture.rs\'',
                            f'path = "{(root / "validation/wp05/fixture.rs").as_posix()}"')
(work / 'Cargo.toml').write_text(manifest + f'''
[workspace]
[[test]]
name = "dependency_security"
path = "{(root / 'tests/dependency_security.rs').as_posix()}"
''')
(work / 'Cargo.lock').write_bytes(subprocess.check_output(['git', 'show', f'{baseline}:Cargo.lock']))
result = subprocess.run(['cargo', 'test', '--locked', '--offline', '--manifest-path', str(work / 'Cargo.toml'),
                         '--test', 'dependency_security'], capture_output=True, text=True, timeout=180)
evidence = root / 'validation/wp07/evidence/20261212/dependency-update'
evidence.mkdir(exist_ok=True, parents=True)
log = evidence / 'before-fix.log'
if log.exists():
    log = evidence / ('before-fix-' + datetime.datetime.now(datetime.UTC).strftime('%Y%m%d-%H%M%S-%f') + '.log')
with log.open('x') as output:
    output.write(result.stdout + result.stderr)
assert result.returncode == 101
for name in ('bundled_sqlite_contains_the_wal_page_size_fix',
             'nested_blob_origins_are_opaque_but_https_blob_origin_is_preserved',
             'raw_value_from_untrusted_map_must_be_one_valid_json_value'):
    assert f'{name} ... FAILED' in result.stdout, name
assert 'test result: FAILED. 0 passed; 3 failed;' in result.stdout
print(f'Expected baseline: all three regressions fail with the prior versions. Log: {log}')
