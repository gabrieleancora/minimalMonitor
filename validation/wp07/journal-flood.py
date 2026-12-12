"""Flood a private disposable journald instance; no host sockets are visible."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import time

mounts = [line.split(' - ', 1) for line in Path('/proc/self/mountinfo').read_text().splitlines()]
for path in ('/run', '/var/log', '/tmp', '/var/tmp'):
    matches = [right.split()[0] for left, right in mounts if left.split()[4] == path]
    assert matches == ['tmpfs'], (path, matches)
assert os.geteuid() == 0
config = Path('/etc/systemd/journald@minimalmonitor.conf.d/limits.conf')
assert config.read_bytes() == Path('deploy/systemd/journald.conf').read_bytes()
machine = Path('/etc/machine-id').read_text().strip()
assert machine == '0123456789abcdef0123456789abcdef'
run = Path('/run/systemd/journal.minimalmonitor')
run.mkdir(parents=True)
logs = Path('/var/log/journal') / (machine + '.minimalmonitor')
logs.mkdir(parents=True)
stamp = time.strftime('%Y%m%d-%H%M%S', time.gmtime())
evidence = Path('evidence') / ('journal-flood-' + stamp)
evidence.mkdir()
result = {'completed': False, 'config_sha256': hashlib.file_digest(config.open('rb'), 'sha256').hexdigest(),
          'limitations': ['private Debian journald in tmpfs, no full systemd service unit',
                          'journal directory is tmpfs, not the production filesystem',
                          'per-service systemd rate limiting cannot be verified without a real service manager']}
process = subprocess.Popen(['/lib/systemd/systemd-journald', 'minimalmonitor'],
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
diagnostic = b''

def files():
    entries = [p for p in logs.rglob('*') if p.is_file()]
    return {'allocated_bytes': sum(p.stat().st_blocks * 512 for p in entries),
            'logical_bytes': sum(p.stat().st_size for p in entries),
            'max_file_bytes': max((p.stat().st_size for p in entries), default=0),
            'file_count': len(entries)}

try:
    deadline = time.monotonic() + 10
    while not (run / 'socket').exists():
        assert process.poll() is None, 'isolated journald exited'
        assert time.monotonic() < deadline, 'journal socket timeout'
        time.sleep(.05)
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    sock.settimeout(.05)
    sock.connect(str(run / 'socket'))
    sent = dropped = sent_bytes = 0
    peak = files()
    end = time.monotonic() + 30
    for i in range(20000):
        if time.monotonic() >= end:
            break
        # High-entropy synthetic data prevents compression from masking growth.
        payload = b'MESSAGE=wp07-' + str(i).encode() + b'-' + os.urandom(1536).hex().encode() + b'\nPRIORITY=6\nSYSLOG_IDENTIFIER=wp07-fixture\n'
        try:
            sock.send(payload)
            sent += 1
            sent_bytes += len(payload)
        except (socket.timeout, BlockingIOError):
            dropped += 1
        if i % 250 == 0:
            now = files()
            for key in ('allocated_bytes', 'logical_bytes', 'max_file_bytes', 'file_count'):
                peak[key] = max(peak[key], now[key])
            assert process.poll() is None, 'isolated journald exited under load'
    sock.close()
    time.sleep(2)
    final = files()
    for key in peak:
        peak[key] = max(peak[key], final[key])
    result.update({'sent_datagrams': sent, 'client_timeouts': dropped, 'sent_payload_bytes': sent_bytes,
                   'peak': peak, 'final': final})
    assert sent >= 100, 'fixture did not deliver enough messages'
    assert final['file_count'] > 0, 'persistent journal was not created'
    assert peak['allocated_bytes'] <= 16 * 1024 * 1024, 'configured aggregate journal limit exceeded'
    assert peak['max_file_bytes'] <= 4 * 1024 * 1024, 'configured single-file journal limit exceeded'
    process.terminate()
    _, diagnostic = process.communicate(timeout=10)
    result['journald_exit'] = process.returncode
    verify = subprocess.run(['/usr/bin/journalctl', '--directory=' + str(logs), '--verify'],
                            capture_output=True, text=True, timeout=30)
    result['journal_verify_exit'] = verify.returncode
    result['journal_verify_output'] = (verify.stdout + verify.stderr)[-1500:]
    assert verify.returncode == 0
    reader = subprocess.Popen(['/usr/bin/journalctl', '--directory=' + str(logs), '--no-pager',
                               '--quiet', '--output=json'], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              text=True)
    retained = []
    for line in reader.stdout:
        entry = json.loads(line)
        if entry.get('SYSLOG_IDENTIFIER') == 'wp07-fixture':
            message = entry.get('MESSAGE', '')
            if isinstance(message, str) and message.startswith('wp07-'):
                retained.append(int(message.split('-', 2)[1]))
    _, reader_error = reader.communicate(timeout=30)
    result['reader_exit'] = reader.returncode
    result['retained_fixture_entries'] = len(retained)
    result['retained_sequence_range'] = [min(retained), max(retained)] if retained else None
    assert reader.returncode == 0, reader_error[-300:]
    assert len(retained) >= 100 and min(retained) > 0, 'rotation did not retain a recent bounded subset'
    saved = evidence / 'journal-files'
    saved.mkdir()
    for entry in logs.glob('*.journal'):
        shutil.copyfile(entry, saved / entry.name)
    result['copied_synthetic_journal_files'] = len(list(saved.glob('*.journal')))
    assert result['copied_synthetic_journal_files'] == final['file_count']
    result['completed'] = True
except BaseException as exc:
    result['failure'] = {'type': type(exc).__name__, 'message': str(exc)[:300]}
    raise
finally:
    if process.poll() is None:
        process.terminate()
    if not diagnostic:
        _, diagnostic = process.communicate(timeout=10)
    result['journald_exit'] = process.returncode
    result['stderr'] = diagnostic.decode(errors='replace')[-2000:]
    (evidence / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2), flush=True)
