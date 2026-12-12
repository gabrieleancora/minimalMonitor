"""Disposable near-budget restore rehearsal; synthetic SQLite free pages, no secrets."""
import hashlib
import http.client
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time

binary = Path(sys.argv[1]).resolve(strict=True)
root = Path.cwd().resolve()
assert str(root).startswith('/home/gabriele/rust-develop/minimalMonitor/validation/wp07/run-')
work = Path(tempfile.mkdtemp(prefix='wp07-snapshot-boundary-', dir=root / 'target'))
results = []
sizes_mib = [int(arg) for arg in sys.argv[2:]] or [245, 265]
assert all(1 <= size <= 512 for size in sizes_mib)

def command(config, name):
    start = time.monotonic()
    p = subprocess.run([str(binary), name, str(config)], capture_output=True, timeout=180)
    return {'exit': p.returncode, 'stderr': p.stderr.decode().strip(),
            'seconds': round(time.monotonic() - start, 3)}

def initialize(config, port):
    p = subprocess.Popen([str(binary), 'serve', str(config)], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        end = time.monotonic() + 15
        while time.monotonic() < end:
            if p.poll() is not None:
                raise RuntimeError('fixture service did not start')
            try:
                conn = http.client.HTTPConnection('127.0.0.1', port, timeout=1)
                conn.request('GET', '/health/ready')
                response = conn.getresponse()
                response.read()
                conn.close()
                if response.status == 200:
                    return
            except OSError:
                pass
            time.sleep(.1)
        raise RuntimeError('fixture readiness timeout')
    finally:
        p.terminate()
        _, err = p.communicate(timeout=15)
        assert p.returncode == 0, err

def sizes(path):
    files = [p for p in path.rglob('*') if p.is_file()]
    return {'logical_bytes': sum(p.stat().st_size for p in files),
            'allocated_bytes': sum(p.stat().st_blocks * 512 for p in files)}

for mib in sizes_mib:
    case = work / str(mib)
    case.mkdir(mode=0o700)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    config = case / 'config.toml'
    config.write_text(f'mode="development"\nlisten="127.0.0.1:{port}"\n'
                      f'state_dir="state"\npublic_origin="http://localhost:{port}"\n')
    initialize(config, port)
    state = case / 'state'
    with sqlite3.connect(state / 'monitor.db') as db:
        db.execute('PRAGMA journal_mode=DELETE')
        db.execute('CREATE TABLE disposable_padding (value BLOB)')
        db.executemany('INSERT INTO disposable_padding VALUES(zeroblob(1048576))', [()] * mib)
        db.execute('DROP TABLE disposable_padding')
        db.commit()
        assert db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    shutil.copyfile(binary, case / 'current-binary')
    shutil.copyfile(binary, case / 'rollback-binary')
    result = {'padding_mib': mib, 'database_bytes': (state / 'monitor.db').stat().st_size,
              'initial_files': sizes(case)}
    result['backup'] = command(config, 'backup')
    result['after_backup'] = sizes(case)
    if result['backup']['exit'] == 0:
        result['snapshot_bytes'] = (state / 'recovery.db').stat().st_size
        result['restore'] = command(config, 'restore')
        result['after_restore'] = sizes(case)
        if result['restore']['exit'] == 0:
            initialize(config, port)
            result['ready_after_restore'] = True
            with sqlite3.connect(state / 'monitor.db') as db:
                result['integrity_check'] = db.execute('PRAGMA integrity_check').fetchone()[0]
    results.append(result)
    print(json.dumps(result), flush=True)

summary = {'binary_sha256': hashlib.file_digest(binary.open('rb'), 'sha256').hexdigest(),
           'work': str(work), 'cases': results,
           'limitation': 'Synthetic freed pages test file-size budgeting, not realistic retained data.'}
(root / 'evidence' / ('snapshot-boundary-' + '-'.join(map(str, sizes_mib)) + '.json')).write_text(
    json.dumps(summary, indent=2) + '\n')
