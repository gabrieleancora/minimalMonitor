"""Allowlisted WP-07 source transfer; never traverse owner credentials or prompts."""
import hashlib
import io
import json
from pathlib import Path
import tarfile

root = Path.cwd()
files = [Path(p) for p in ('Cargo.toml', 'Cargo.lock', 'rust-toolchain.toml', 'README.md')]
for folder in ('src', 'tests', 'migrations', 'assets', 'deploy', 'validation/wp07'):
    files += sorted(p.relative_to(root) for p in (root / folder).rglob('*')
                    if p.is_file() and not set(p.parts) & {'evidence', 'results', '__pycache__'}
                    and p.suffix != '.tar' and p.name != 'transfer-manifest.json')
files += [Path(p) for p in ('validation/wp05/fixture.rs', 'validation/wp06/recovery.py',
    'validation/wp06/interrupted-restore.py', 'validation/wp06/proxy.py',
    'validation/wp06/test-preflight.py', 'validation/wp06/test-pull.py',
    'validation/wp06/upgrade.py', 'validation/wp02/interactive-linux.py')]
manifest = {}
with tarfile.open(root / 'validation/wp07/source.tar', 'w') as archive:
    for path in files:
        data = (root / path).read_bytes()
        if path.suffix != '.der':
            data = data.replace(b'\r\n', b'\n')
        manifest[path.as_posix()] = hashlib.sha256(data).hexdigest()
        entry = tarfile.TarInfo(path.as_posix())
        entry.mode, entry.size = 0o644, len(data)
        archive.addfile(entry, io.BytesIO(data))
(root / 'validation/wp07/transfer-manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
print(f'Packed {len(files)} allowlisted inputs')
