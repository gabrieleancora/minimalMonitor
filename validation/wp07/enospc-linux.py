"""Bounded real-ENOSPC rehearsal; caller supplies a disposable mounted image."""
import errno
import http.client
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import time

binary, mount = (Path(arg).resolve(strict=True) for arg in sys.argv[1:3])
project = Path.cwd().resolve()
assert str(project).startswith('/home/gabriele/rust-develop/minimalMonitor/validation/wp07/run-')
assert mount.is_relative_to(project) and mount.is_mount(), 'mount must be inside the fresh run directory'
mounts = [line.split(' - ', 1) for line in Path('/proc/self/mountinfo').read_text().splitlines()]
matching = [right.split() for left, right in mounts if left.split()[4] == str(mount)]
assert len(matching) == 1 and matching[0][0] == 'fuse.ext4', 'only a fuse2fs image is allowed'
image = Path(matching[0][1]).resolve(strict=True)
assert image.is_relative_to(project) and image.is_file(), 'source must be an image in the run directory'
assert image.stat().st_size <= 2 * 1024**3
stats = os.statvfs(mount)
capacity = stats.f_blocks * stats.f_frsize
assert 300 * 1024**2 <= capacity <= 2 * 1024**3
work = mount / 'minimalmonitor-enospc-fixture'
work.mkdir(mode=0o700)  # refuses to overwrite an existing fixture
filler = work / 'controlled-filler'
with socket.socket() as sock:
    sock.bind(('127.0.0.1', 0))
    port = sock.getsockname()[1]
config = work / 'config.toml'
config.write_text(f'mode="development"\nlisten="127.0.0.1:{port}"\n'
                  f'state_dir="state"\npublic_origin="http://localhost:{port}"\n')

def ready():
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=3)
    try:
        conn.request('GET', '/health/ready')
        response = conn.getresponse()
        response.read()
        return response.status
    finally:
        conn.close()

def await_status(expected):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError('service exited before expected readiness')
        try:
            if ready() == expected:
                return
        except OSError:
            pass
        time.sleep(.2)
    raise RuntimeError(f'readiness never became {expected}')

process = subprocess.Popen([str(binary), 'serve', str(config)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
result = {'filesystem_capacity_bytes': capacity, 'completed': False}
try:
    await_status(200)
    result['initial_ready'] = 200
    before = os.statvfs(mount)
    result['initial_available_bytes'] = before.f_bavail * before.f_frsize
    written = 0
    try:
        with filler.open('xb', buffering=0) as out:
            block = b'\0' * (1024 * 1024)
            while True:
                written += out.write(block)
    except OSError as exc:
        if exc.errno != errno.ENOSPC:
            raise
        result['write_errno'] = exc.errno
    result['filler_bytes'] = written
    full = os.statvfs(mount)
    result['full_available_bytes'] = full.f_bavail * full.f_frsize
    await_status(503)
    result['full_ready'] = 503
    filler.unlink()
    await_status(200)
    result['recovered_ready'] = 200
    with sqlite3.connect(work / 'state' / 'monitor.db') as db:
        result['integrity_check'] = db.execute('PRAGMA integrity_check').fetchone()[0]
    assert result['integrity_check'] == 'ok'
    result['completed'] = True
finally:
    process.terminate()
    _, stderr = process.communicate(timeout=15)
    result['service_exit'] = process.returncode
    result['stderr_bytes'] = len(stderr)
    if filler.exists():
        filler.unlink()
    print(json.dumps(result, indent=2))
assert process.returncode == 0
