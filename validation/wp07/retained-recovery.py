"""Large, bounded fifteen-monitor retained-history backup/restore rehearsal."""
from contextlib import closing
import hashlib
import http.client
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time

binary, source = (Path(arg).resolve(strict=True) for arg in sys.argv[1:3])
root = Path.cwd().resolve()
assert str(root).startswith('/home/gabriele/rust-develop/minimalMonitor/validation/wp07/run-')
assert binary == root / 'target/release/minimalmonitor'
assert source.is_relative_to(root / 'target') and source.name == 'monitor.db'
free = os.statvfs(root)
assert free.f_bavail * free.f_frsize >= 3 * 1024**3, 'insufficient isolated-workspace headroom'
work = Path(tempfile.mkdtemp(prefix='wp07-retained-recovery-', dir=root / 'target'))
os.chmod(work, 0o700)
state = work / 'state'
state.mkdir(mode=0o700)
shutil.copyfile(source, state / 'monitor.db')
os.chmod(state / 'monitor.db', 0o600)
with socket.socket() as sock:
    sock.bind(('127.0.0.1', 0))
    port = sock.getsockname()[1]
config = work / 'config.toml'
config.write_text(f'mode="development"\nlisten="127.0.0.1:{port}"\n'
                  f'state_dir="state"\npublic_origin="http://localhost:{port}"\n')
evidence = root / 'evidence' / ('retained-recovery-' + time.strftime('%Y%m%d-%H%M%S', time.gmtime()))
evidence.mkdir()
result = {'completed': False, 'binary_sha256': hashlib.file_digest(binary.open('rb'), 'sha256').hexdigest(),
          'limitations': ['synthetic worst-case retained-history rows, not observed uptime',
                          'Fedora development filesystem/kernel, not production',
                          'proxy, journal, filesystem metadata and package archive excluded',
                          'local backup/restore only, not real NAS or operational RTO']}
process = None

def sizes():
    files = [p for p in work.rglob('*') if p.is_file()]
    return {'logical_bytes': sum(p.stat().st_size for p in files),
            'allocated_bytes': sum(p.stat().st_blocks * 512 for p in files)}

def command(name):
    begin = time.monotonic()
    p = subprocess.run([str(binary), name, str(config)], capture_output=True, timeout=180)
    return {'exit': p.returncode, 'stderr': p.stderr.decode(errors='replace').strip()[:300],
            'seconds': round(time.monotonic() - begin, 3)}

try:
    begin = time.monotonic()
    with closing(sqlite3.connect(state / 'monitor.db', timeout=5)) as db:
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('PRAGMA journal_mode=OFF')  # Disposable fixture construction only.
        db.execute('PRAGMA synchronous=OFF')
        ids = [row[0] for row in db.execute('SELECT id FROM monitors ORDER BY id')]
        assert len(ids) == 15
        db.execute('DELETE FROM sessions')
        db.execute('DELETE FROM admin')
        db.execute('DELETE FROM notification_outbox')
        db.execute('UPDATE monitor_state SET active_incident_id=NULL')
        db.execute('DELETE FROM incidents')
        db.execute('UPDATE monitors SET enabled=0')  # Readiness cannot probe unrelated local ports.
        db.execute("UPDATE monitor_state SET status='paused'")
        now = int(time.time() * 1000)
        first = now - 179 * 86400000
        count = 1_275_000
        db.executemany("INSERT INTO incidents(monitor_id,revision,first_failure_at_ms,confirmed_at_ms,ended_at_ms,end_reason,last_evidence_at_ms) VALUES(?,1,?,?,?,'recovered',?)",
                       ((ids[i % 15], t, t + 60000, t + 120000, t + 120000)
                        for i in range(count) for t in [first + (i // 15) * 180000]))
        db.commit()
        result['fixture_seed_seconds'] = round(time.monotonic() - begin, 3)
        result['rows_before'] = {name: db.execute(f'SELECT count(*) FROM {name}').fetchone()[0]
                                 for name in ('monitors', 'probe_results', 'hourly_stats', 'incidents')}
        assert result['rows_before']['incidents'] == count
        assert db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    result['database_bytes'] = (state / 'monitor.db').stat().st_size
    assert result['database_bytes'] < 512 * 1024**2
    for name in ('current-binary', 'rollback-binary'):
        shutil.copyfile(binary, work / name)
    result['before_backup'] = sizes()
    result['backup'] = command('backup')
    result['after_backup'] = sizes()
    assert result['backup']['exit'] == 0
    result['snapshot_bytes'] = (state / 'recovery.db').stat().st_size
    result['restore'] = command('restore')
    result['after_restore'] = sizes()
    assert result['restore']['exit'] == 0
    assert result['after_restore']['logical_bytes'] <= 2 * 1024**3
    with closing(sqlite3.connect(state / 'monitor.db')) as db:
        result['integrity_check'] = db.execute('PRAGMA integrity_check').fetchone()[0]
        result['rows_after'] = {name: db.execute(f'SELECT count(*) FROM {name}').fetchone()[0]
                                for name in ('monitors', 'probe_results', 'hourly_stats', 'incidents')}
    assert result['integrity_check'] == 'ok' and result['rows_after'] == result['rows_before']
    process = subprocess.Popen([str(binary), 'serve', str(config)], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    end = time.monotonic() + 30
    while True:
        assert process.poll() is None, 'service exited before readiness'
        try:
            client = http.client.HTTPConnection('127.0.0.1', port, timeout=2)
            client.request('GET', '/health/ready')
            response = client.getresponse()
            response.read()
            client.close()
            if response.status == 200:
                break
        except OSError:
            pass
        assert time.monotonic() < end, 'readiness deadline'
        time.sleep(.1)
    result['ready_after_restore'] = True
    result['completed'] = True
except BaseException as exc:
    result['failure'] = {'type': type(exc).__name__, 'message': str(exc)[:300]}
    raise
finally:
    if process and process.poll() is None:
        process.send_signal(signal.SIGTERM)
        _, stderr = process.communicate(timeout=15)
        result['service_exit'] = process.returncode
        result['service_stderr_bytes'] = len(stderr)
    (evidence / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2), flush=True)
