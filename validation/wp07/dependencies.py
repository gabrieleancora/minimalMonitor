"""Local dependency/license inventory only. No networking or metadata upload."""
import json
from pathlib import Path
import subprocess

out = Path('validation/wp07/evidence/dependencies')
out.mkdir(parents=True, exist_ok=True)
metadata = json.loads(subprocess.check_output(
    ['cargo', 'metadata', '--offline', '--locked', '--format-version', '1'], text=True))
inventory = [{'name': p['name'], 'version': p['version'], 'license': p['license'], 'source': p['source']}
             for p in metadata['packages']]
(out / 'licenses.json').write_text(json.dumps(inventory, indent=2) + '\n')
print(json.dumps({'inventory_packages': len(inventory), 'network_requests': 0,
                  'next': 'offline-advisories.py with the downloaded public ecosystem archive'}))
