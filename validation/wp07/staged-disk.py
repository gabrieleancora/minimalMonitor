"""Account a disposable retained fixture plus staged binaries, archive and logs."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import time

binary, work, archive, journal = (Path(arg).resolve(strict=True) for arg in sys.argv[1:5])
root = Path.cwd().resolve()
assert str(root).startswith('/home/gabriele/rust-develop/minimalMonitor/validation/wp07/run-')
assert binary == root / 'target/release/minimalmonitor'
assert work.is_relative_to(root / 'target') and work.name.startswith('wp07-retained-recovery-')
assert archive.is_relative_to(root / 'target') and archive.name == 'minimalmonitor-0.1.0.tar.gz'
assert journal.is_relative_to(root / 'evidence') and journal.name == 'journal-files'
assert (work / 'state/monitor.db').is_file() and (work / 'state/recovery.db').is_file()
assert (work / 'state/damaged.db').is_file()
assert len(list(journal.glob('*.journal'))) == 4
binary_sha = hashlib.file_digest(binary.open('rb'), 'sha256').hexdigest()
with tarfile.open(archive, 'r:gz') as package:
    packaged = package.extractfile('minimalmonitor-0.1.0/minimalmonitor')
    assert packaged is not None
    assert hashlib.file_digest(packaged, 'sha256').hexdigest() == binary_sha, 'binary differs from verified package'
for name in ('current-binary', 'rollback-binary'):
    assert hashlib.file_digest((work / name).open('rb'), 'sha256').hexdigest() == binary_sha
stage = work / 'staged-upgrade-verified'
stage.mkdir()  # Never overwrite an earlier stage.
shutil.copyfile(binary, stage / 'candidate-binary')
shutil.copyfile(archive, stage / archive.name)
shutil.copytree(root / 'deploy', stage / 'deploy', ignore=shutil.ignore_patterns('__pycache__'))
shutil.copytree(journal, stage / 'synthetic-journal')
files = [p for p in work.rglob('*') if p.is_file()]
logical = sum(p.stat().st_size for p in files)
allocated = int(subprocess.check_output(['du', '-s', '-B1', str(work)], text=True).split()[0])
result = {'completed': True, 'file_count': len(files), 'logical_bytes': logical,
          'allocated_du_bytes': allocated, 'safety_reserve_bytes': 800 * 1024**2,
          'logical_plus_reserve_bytes': logical + 800 * 1024**2,
          'allocated_plus_reserve_bytes': allocated + 800 * 1024**2,
          'archive_sha256': hashlib.file_digest(archive.open('rb'), 'sha256').hexdigest(),
          'binary_sha256': binary_sha,
          'extra_prior_fixture_stage_included': (work / 'staged-upgrade').exists(),
          'includes': ['active database', 'snapshot', 'preserved original', 'current and rollback binaries',
                       'staged candidate and archive', 'deployment assets', 'four synthetic journal files'],
          'limitations': ['development filesystem; du does not quantify all filesystem metadata',
                          'journal generated in a separate private tmpfs then copied',
                          'no real NAS or production proxy/filesystem overhead']}
assert logical + result['safety_reserve_bytes'] <= 2 * 1024**3
assert allocated + result['safety_reserve_bytes'] <= 2 * 1024**3
evidence = root / 'evidence' / ('staged-disk-' + time.strftime('%Y%m%d-%H%M%S', time.gmtime()))
evidence.mkdir()
(evidence / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps(result, indent=2))
