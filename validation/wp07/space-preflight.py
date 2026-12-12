"""Exercise backup refusal and retry on a separate bounded FUSE image."""
import hashlib
import http.client
import json
import os
from pathlib import Path
import signal
import socket
import sqlite3
import subprocess
import sys
import time

binary, mount = (Path(arg).resolve(strict=True) for arg in sys.argv[1:3])
project = Path.cwd().resolve()
assert str(project).startswith('/home/gabriele/rust-develop/minimalMonitor/validation/wp07/run-')
assert binary == project / 'target/release/minimalmonitor'
assert mount.is_relative_to(project) and mount.is_mount()
mounts = [line.split(' - ', 1) for line in Path('/proc/self/mountinfo').read_text().splitlines()]
matching = [right.split() for left, right in mounts if left.split()[4] == str(mount)]
assert len(matching) == 1 and matching[0][0] == 'fuse.ext4'
image = Path(matching[0][1]).resolve(strict=True)
assert image.is_relative_to(project) and image.is_file() and image.stat().st_size <= 2 * 1024**3
stats = os.statvfs(mount)
assert 800 * 1024**2 <= stats.f_blocks * stats.f_frsize <= 2 * 1024**3
work = mount / 'minimalmonitor-preflight-fixture'
work.mkdir(mode=0o700)
filler = work / 'controlled-filler'
with socket.socket() as sock:
    sock.bind(('127.0.0.1', 0))
    port = sock.getsockname()[1]
config = work / 'config.toml'
config.write_text(f'mode="development"\nlisten="127.0.0.1:{port}"\n'
                  f'state_dir="state"\npublic_origin="http://localhost:{port}"\n')
evidence = project / 'evidence' / ('space-preflight-' + time.strftime('%Y%m%d-%H%M%S', time.gmtime()))
evidence.mkdir()
result = {'completed': False, 'binary_sha256': hashlib.file_digest(binary.open('rb'), 'sha256').hexdigest(),
          'limitations': ['isolated FUSE image, not the production filesystem',
                          'low-space backup preflight; no power-loss durability claim']}
process = None

def available():
    current = os.statvfs(mount)
    return current.f_bavail * current.f_frsize

def backup():
    p = subprocess.run([str(binary), 'backup', str(config)], capture_output=True, timeout=60)
    return {'exit': p.returncode, 'stderr': p.stderr.decode(errors='replace').strip()[:300]}

try:
    process = subprocess.Popen([str(binary), 'serve', str(config)], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    deadline = time.monotonic() + 15
    while True:
        assert process.poll() is None, 'fixture service exited before readiness'
        try:
            conn = http.client.HTTPConnection('127.0.0.1', port, timeout=1)
            conn.request('GET', '/health/ready')
            response = conn.getresponse()
            response.read()
            conn.close()
            if response.status == 200:
                break
        except OSError:
            pass
        assert time.monotonic() < deadline
        time.sleep(.1)
    process.send_signal(signal.SIGTERM)
    _, stderr = process.communicate(timeout=15)
    assert process.returncode == 0 and not stderr
    result['initial_available_bytes'] = available()
    db = work / 'state/monitor.db'
    before = hashlib.file_digest(db.open('rb'), 'sha256').hexdigest()
    block = b'\0' * (1024 * 1024)
    with filler.open('xb', buffering=0) as out:
        while available() > 512 * 1024**2:
            out.write(block)
    result['pressure_available_bytes'] = available()
    assert 128 * 1024**2 < result['pressure_available_bytes'] < 768 * 1024**2
    result['under_pressure'] = backup()
    assert result['under_pressure']['exit'] != 0 and result['under_pressure']['stderr'] == 'minimalmonitor: disk_pressure'
    assert not (work / 'state/recovery.db').exists() and not (work / 'state/recovery.tmp').exists()
    assert hashlib.file_digest(db.open('rb'), 'sha256').hexdigest() == before
    filler.unlink()
    result['recovered_available_bytes'] = available()
    result['after_release'] = backup()
    assert result['after_release']['exit'] == 0
    with sqlite3.connect(work / 'state/recovery.db') as snapshot:
        result['snapshot_integrity'] = snapshot.execute('PRAGMA integrity_check').fetchone()[0]
    assert result['snapshot_integrity'] == 'ok'
    result['completed'] = True
except BaseException as exc:
    result['failure'] = {'type': type(exc).__name__, 'message': str(exc)[:300]}
    raise
finally:
    if process and process.poll() is None:
        process.send_signal(signal.SIGTERM)
        process.communicate(timeout=15)
    if filler.exists():
        filler.unlink()
    (evidence / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2), flush=True)
