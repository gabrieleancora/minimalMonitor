"""Exercise actual age retention on an existing disposable large-history fixture."""
from contextlib import closing
import hashlib
import http.client
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import time

binary, work = (Path(arg).resolve(strict=True) for arg in sys.argv[1:3])
root = Path.cwd().resolve()
assert str(root).startswith('/home/gabriele/rust-develop/minimalMonitor/validation/wp07/run-')
assert binary == root / 'target/release/minimalmonitor'
assert work.is_relative_to(root / 'target') and work.name.startswith('wp07-retained-recovery-')
state, config = work / 'state', work / 'config.toml'
assert (state / 'recovery.db').is_file() and (state / 'damaged.db').is_file()
text = config.read_text()
port = int(text.split('listen="127.0.0.1:', 1)[1].split('"', 1)[0])
now = int(time.time() * 1000)
cutoff = now - 180 * 86400000
old = now - 181 * 86400000
evidence = root / 'evidence' / ('retention-' + time.strftime('%Y%m%d-%H%M%S', time.gmtime()))
evidence.mkdir()
result = {'completed': False, 'binary_sha256': hashlib.file_digest(binary.open('rb'), 'sha256').hexdigest(),
          'limitations': ['generated retained data and controlled old incidents, not observed uptime',
                          'Fedora development filesystem/kernel, not production']}
process = None
try:
    with closing(sqlite3.connect(state / 'monitor.db', timeout=5)) as db, db:
        assert db.execute('SELECT count(*) FROM monitors WHERE enabled!=0').fetchone()[0] == 0
        mid = db.execute('SELECT id FROM monitors ORDER BY id LIMIT 1').fetchone()[0]
        result['recent_before'] = db.execute('SELECT count(*) FROM incidents WHERE ended_at_ms>=?', (cutoff,)).fetchone()[0]
        assert result['recent_before'] == 1_275_000
        db.executemany("INSERT INTO incidents(monitor_id,revision,first_failure_at_ms,confirmed_at_ms,ended_at_ms,end_reason,last_evidence_at_ms) VALUES(?,1,?,?,?,'recovered',?)",
                       ((mid, old + i, old + i + 1, old + i + 2, old + i + 2) for i in range(1201)))
        assert db.execute('SELECT count(*) FROM incidents WHERE ended_at_ms<?', (cutoff,)).fetchone()[0] == 1201
    begin = time.monotonic()
    process = subprocess.Popen([str(binary), 'serve', str(config)], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    deadline = begin + 30
    while True:
        assert process.poll() is None, 'service exited'
        try:
            conn = http.client.HTTPConnection('127.0.0.1', port, timeout=1)
            conn.request('GET', '/health/ready')
            response = conn.getresponse()
            response.read()
            conn.close()
            if response.status == 200:
                result['ready_seconds'] = round(time.monotonic() - begin, 3)
                break
        except OSError:
            pass
        assert time.monotonic() < deadline, 'readiness deadline'
        time.sleep(.1)
    observed = []
    while True:
        with closing(sqlite3.connect(state / 'monitor.db', timeout=5)) as db:
            left = db.execute('SELECT count(*) FROM incidents WHERE ended_at_ms<?', (cutoff,)).fetchone()[0]
            recent = db.execute('SELECT count(*) FROM incidents WHERE ended_at_ms>=?', (cutoff,)).fetchone()[0]
        observed.append(left)
        assert recent == result['recent_before']
        if left == 0:
            break
        assert time.monotonic() < deadline, 'retention did not finish'
        time.sleep(.2)
    result.update({'expired_seeded': 1201, 'expired_remaining_samples': observed,
                   'cleanup_seconds_after_start': round(time.monotonic() - begin, 3),
                   'recent_after': recent})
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
