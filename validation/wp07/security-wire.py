"""Bounded adversarial requests to a disposable real release on loopback only."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import http.client
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time

binary = Path(sys.argv[1]).resolve(strict=True)
w = Path(tempfile.mkdtemp(prefix='wp07-security-', dir='target')).resolve()
with socket.socket() as s:
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
config = w / 'config.toml'
config.write_text(f'mode="development"\nlisten="127.0.0.1:{port}"\nstate_dir="state"\npublic_origin="http://localhost:{port}"\n')
checks = []
started = time.monotonic()

def req(path, method='GET', data=None, headers=None):
    c = http.client.HTTPConnection('127.0.0.1', port, timeout=7)
    try:
        c.request(method, path, data, {'Host': f'localhost:{port}',
            'Origin': f'http://localhost:{port}', 'Content-Type': 'application/json', **(headers or {})})
        r = c.getresponse()
        body = r.read(262145)
        assert len(body) <= 262144
        return r.status, r.getheaders(), body
    finally:
        c.close()

def ready():
    for _ in range(100):
        assert app.poll() is None
        try:
            if req('/health/ready')[0] == 200:
                return
        except OSError:
            pass
        time.sleep(.1)
    raise AssertionError('readiness deadline')

def preauth():
    status, headers, _ = req('/login')
    assert status == 200
    cookie = next(v.split(';', 1)[0] for k, v in headers if k.lower() == 'set-cookie')
    return {'Cookie': cookie, 'X-CSRF-Token': cookie.split('=', 1)[1]}

app = subprocess.Popen([str(binary), 'serve', str(config)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
try:
    ready()
    for path in ['/', '/settings', '/monitors/new', '/monitors/1', '/api/v1/summary',
                 '/api/v1/incidents', '/api/v1/notifications', '/api/v1/settings/telegram',
                 '/api/v1/monitors/1/history?range_ms=60000', '/api/v1/account/session']:
        assert req(path)[0] in (303, 401), path
    checks.append('ten private HTML/API routes deny anonymous wire requests')
    assert req('/api/v1/summary', headers={'Host': 'evil.invalid'})[0] == 403
    assert req('/api/v1/summary', headers={'X-Real-IP': '127.0.0.1', 'X-Forwarded-For': '127.0.0.1'})[0] == 401
    checks.append('spoofed Host and forwarding headers do not grant authority')
    assert req('/auth/login', 'POST', '{}')[0] == 403
    assert req('/auth/login', 'POST', '{}', {**preauth(), 'Origin': 'https://evil.invalid'})[0] == 403
    assert req('/auth/login', 'POST', json.dumps({'username': 'x', 'password': 'x'*1100}), preauth())[0] == 413
    checks.append('login CSRF/origin and credential body limits enforced on real listener')
    assert req('/login', headers={'X-Padding': 'x'*20000})[0] == 431
    checks.append('oversized inbound header rejected by HTTP parser')
    def failed_login(index):
        return req('/auth/login', 'POST', json.dumps({'username': "' OR 1=1 --" + str(index),
            'password': 'controlled wrong password'}), preauth())[0]
    with ThreadPoolExecutor(max_workers=8) as pool:
        attempts = list(pool.map(failed_login, range(12)))
    assert set(attempts) <= {401, 429, 503} and 429 in attempts
    checks.append('twelve invalid login attempts, eight clients, bounded rejection; no success')
    # The service owns this fixture; hold only a bounded controlled writer lock.
    with closing(sqlite3.connect(w / 'state/monitor.db', timeout=3)) as db:
        db.execute('BEGIN IMMEDIATE')
        contention_start = time.monotonic()
        while req('/health/ready')[0] != 503:
            assert time.monotonic()-contention_start < 8, 'contention not surfaced'
            time.sleep(.2)
        contention_detection_seconds = time.monotonic()-contention_start
        assert req('/health/live')[0] == 200
        db.rollback()
    ready()
    checks.append('database contention degrades readiness, preserves liveness, recovers without restart')
    slow = []
    try:
        for _ in range(24):
            s = socket.create_connection(('127.0.0.1', port), timeout=2)
            s.settimeout(1)
            try:
                s.sendall(b'GET /login HTTP/1.1\r\nHost: ')
                slow.append(s)
            except OSError:
                s.close()
        time.sleep(6)
        for s in slow:
            try:
                data = s.recv(4096)
                assert not data or b' 408 ' in data
            except (ConnectionResetError, ConnectionAbortedError):
                pass
    finally:
        for s in slow:
            s.close()
    ready()
    checks.append('twenty-four slow header clients close within deadline; listener recovers')
    with closing(sqlite3.connect(w / 'state/monitor.db')) as db:
        assert db.execute('SELECT count(*) FROM incidents').fetchone()[0] == 0
        assert db.execute('SELECT count(*) FROM sessions').fetchone()[0] == 0
    app.kill() if os.name == 'nt' else app.terminate()
    out, err = app.communicate(timeout=15)
    assert not out and not err
    if os.name != 'nt':
        assert app.returncode == 0
    checks.append('no stdout/stderr for tested hostile inputs; no incident/session created')
    print(json.dumps({'passed': True, 'platform': sys.platform, 'checks': checks,
        'invalid_login_statuses': dict(Counter(attempts)), 'seconds': time.monotonic()-started,
        'contention_detection_seconds': contention_detection_seconds,
        'limits': 'small bounded loopback exercise; no distributed flood, filesystem ENOSPC or sustained resource claim'}, indent=2))
finally:
    if app.poll() is None:
        app.kill()
        app.communicate(timeout=5)
