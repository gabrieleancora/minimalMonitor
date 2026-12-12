"""Controlled retained-history release exercise on the approved Linux dev host.

Targets and sampler stay outside the Rust-only transient user-service cgroup.
This deliberately labels API streams as surrogates for tabs. It cannot certify
the production sandbox, production headroom, all-protocol timeouts or Telegram.
No host configuration is installed, no production endpoint is contacted.
"""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import http.client
import http.server
import json
import math
import os
from pathlib import Path
import pty
import secrets
import select
import signal
import shutil
import socket
import sqlite3
import ssl
import subprocess
import threading
import time

ap = argparse.ArgumentParser()
ap.add_argument('binary', type=Path)
ap.add_argument('--seconds', type=int, default=600)
ap.add_argument('--login-burst', action='store_true', help='include a bounded concurrent failed-login burst')
ap.add_argument('--browser-bridge', action='store_true', help='send ephemeral fixture login over a private supervisor pipe')
args = ap.parse_args()
assert 120 <= args.seconds <= 86400
def interrupted(signum, frame):
    raise KeyboardInterrupt('controlled supervisor interruption')
signal.signal(signal.SIGTERM, interrupted)
signal.signal(signal.SIGINT, interrupted)
root = Path.cwd().resolve()
assert str(root).startswith('/home/gabriele/rust-develop/minimalMonitor/validation/wp07/run-')
binary = args.binary.resolve(strict=True)
stamp = time.strftime('%Y%m%d-%H%M%S', time.gmtime())
w = root / 'target' / ('wp07-measure-' + stamp)
w.mkdir(mode=0o700)
evidence = root / 'evidence' / ('measure-' + stamp)
evidence.mkdir()
unit = 'minimalmonitor-wp07-' + stamp
password = secrets.token_urlsafe(32)
phase = 'success'
children = []
servers = []
auth = {}
latencies = []
api_statuses = Counter()
checks = []
sample_stop = threading.Event()
samples = []
started = time.monotonic()
mainpid = 0
cg = None

def ctl(*parts):
    return subprocess.check_output(['systemctl', '--user', *parts], text=True).strip()

def req(path, method='GET', data=None, headers=None):
    c = http.client.HTTPConnection('127.0.0.1', port, timeout=7)
    try:
        c.request(method, path, None if data is None else json.dumps(data),
                  {'Host': f'localhost:{port}', 'Origin': f'http://localhost:{port}',
                   'Content-Type': 'application/json', **(headers or {})})
        r = c.getresponse()
        body = r.read(262145)
        assert len(body) <= 262144
        return r.status, r.getheaders(), body
    finally:
        c.close()

def record(name, value=True):
    assert value, name
    checks.append(name)

def start():
    subprocess.run(['systemd-run', '--user', '--quiet', '--unit=' + unit,
        '-p', 'Type=exec', '-p', 'MemoryHigh=96M', '-p', 'MemoryMax=128M',
        '-p', 'MemorySwapMax=0', '-p', 'NoNewPrivileges=yes', '-p', 'UMask=0077',
        '-p', 'StandardOutput=file:' + str(w / 'stdout.log'),
        '-p', 'StandardError=file:' + str(w / 'stderr.log'),
        str(binary), 'serve', str(config)], check=True, timeout=15)
    for _ in range(100):
        try:
            if req('/health/ready')[0] == 200:
                return
        except OSError:
            pass
        time.sleep(.1)
    raise AssertionError('readiness timeout')

def stop():
    ctl('stop', unit)
    assert ctl('show', unit, '-p', 'ExecMainStatus', '--value') == '0'

def login():
    code, headers, _ = req('/login')
    assert code == 200
    cookie = next(v.split(';', 1)[0] for k, v in headers if k.lower() == 'set-cookie')
    code, headers, body = req('/auth/login', 'POST', {'username': 'fixture', 'password': password},
                             {'Cookie': cookie, 'X-CSRF-Token': cookie.split('=', 1)[1]})
    assert code == 200
    session = next(v.split(';', 1)[0] for k, v in headers if k.lower() == 'set-cookie' and v.startswith('mm-dev-session='))
    return {'Cookie': session, 'X-CSRF-Token': json.loads(body)['csrf_token']}

def sample():
    with (evidence / 'samples.jsonl').open('w') as out:
        while not sample_stop.is_set():
            try:
                fields = {x.split(':')[0]: int(x.split()[1]) * 1024
                          for x in Path(f'/proc/{mainpid}/status').read_text().splitlines()
                          if x.startswith(('VmRSS:', 'VmHWM:'))}
                cpu = dict(x.split() for x in (cg / 'cpu.stat').read_text().splitlines())
                item = {'seconds': round(time.monotonic() - measured_start, 3), 'phase': phase,
                    'rss': fields['VmRSS'], 'hwm': fields['VmHWM'],
                    'cgroup_current': int((cg / 'memory.current').read_text()),
                    'cgroup_peak': int((cg / 'memory.peak').read_text()),
                    'cpu_usec': int(cpu['usage_usec']),
                    'state_bytes': sum(p.stat().st_size for p in state.iterdir() if p.is_file()),
                    'db_bytes': (state / 'monitor.db').stat().st_size,
                    'wal_bytes': (state / 'monitor.db-wal').stat().st_size if (state / 'monitor.db-wal').exists() else 0}
                samples.append(item)
                out.write(json.dumps(item) + '\n')
                out.flush()
            except (FileNotFoundError, ProcessLookupError):
                break
            sample_stop.wait(1)

class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if phase == 'http-timeout':
            time.sleep(6)
            return
        self.send_response(503 if phase == 'http-failure' else 200)
        if phase == 'oversized-probe-headers':
            self.send_header('X-Padding', 'x' * 33000)
        self.send_header('Content-Length', '0')
        self.end_headers()
    def log_message(self, *parts):
        pass

def target(tls=False):
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    if tls:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(w / 'cert.pem', w / 'key.pem')
        server.socket = context.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    servers.append(server)
    return server.server_port

def seed():
    now = int(time.time() * 1000)
    hour = now // 3600000 * 3600000
    with closing(sqlite3.connect(state / 'monitor.db')) as db, db:
        db.execute('PRAGMA foreign_keys=ON')
        ids = [x[0] for x in db.execute('SELECT id FROM monitors ORDER BY id')]
        for mid in ids:
            epoch = db.execute("INSERT INTO schedule_epochs(monitor_id,revision,anchor_at_ms,interval_seconds,enabled_start_ms,enabled_end_ms,discontinuity) VALUES(?,1,?,60,?,?,'configuration_changed')",
                (mid, now - 180*86400000, now - 180*86400000, now)).lastrowid
            db.executemany("INSERT INTO probe_results(monitor_id,revision,epoch_id,scheduled_slot_ms,observed_at_ms,outcome,elapsed_ms,destination_family) VALUES(?,1,?,?,?,'success',1,'ipv4')",
                ((mid, epoch, due, due + 1) for due in range(now - 7*86400000 + 60000, now + 1, 60000)))
            db.executemany('INSERT INTO hourly_stats VALUES(?,?,60,60,0,0,60,60,1) ON CONFLICT(monitor_id,hour_ms) DO UPDATE SET expected=60,successful=60,failed=0,unknown=0,latency_sum_ms=60,latency_count=60,latency_max_ms=1',
                ((mid, hour - h*3600000) for h in range(2160)))
        db.executemany("INSERT INTO incidents(monitor_id,revision,first_failure_at_ms,confirmed_at_ms,ended_at_ms,end_reason,last_evidence_at_ms) VALUES(?,1,?,?,?,'recovered',?)",
            ((ids[i % 15], now-179*86400000+i*60000, now-179*86400000+i*60000+75000,
              now-179*86400000+i*60000+135000, now-179*86400000+i*60000+135000) for i in range(10001)))
        record('retained fixture has >=151200 physical raw rows', db.execute('SELECT count(*) FROM probe_results').fetchone()[0] >= 151200)
        record('retained fixture has >=32400 physical hourly rows', db.execute('SELECT count(*) FROM hourly_stats').fetchone()[0] >= 32400)
        record('retained fixture has 10001 young closed incidents', db.execute('SELECT count(*) FROM incidents').fetchone()[0] == 10001)
    with closing(sqlite3.connect(state / 'monitor.db')) as db:
        db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        return {'raw': db.execute('SELECT count(*) FROM probe_results').fetchone()[0],
                'hourly': db.execute('SELECT count(*) FROM hourly_stats').fetchone()[0],
                'incidents': db.execute('SELECT count(*) FROM incidents').fetchone()[0]}

def percentile(values, fraction):
    return sorted(values)[max(0, math.ceil(fraction * len(values)) - 1)] if values else None

def inspect_db():
    with closing(sqlite3.connect('file:' + str(state / 'monitor.db') + '?mode=ro', uri=True, timeout=3)) as db:
        return {'raw': db.execute('SELECT count(*) FROM probe_results').fetchone()[0],
            'hourly': db.execute('SELECT count(*) FROM hourly_stats').fetchone()[0],
            'incidents': db.execute('SELECT count(*) FROM incidents').fetchone()[0],
            'pending_notifications': db.execute("SELECT count(*) FROM notification_outbox WHERE state IN ('pending','sending')").fetchone()[0],
            'measured_outcomes': dict(db.execute('SELECT outcome,count(*) FROM probe_results WHERE observed_at_ms>=? GROUP BY outcome', (measurement_wall,))),
            'measured_errors': dict(db.execute('SELECT error_category,count(*) FROM probe_results WHERE observed_at_ms>=? AND error_category IS NOT NULL GROUP BY error_category', (measurement_wall,))),
            'current_statuses': dict(db.execute('SELECT status,count(*) FROM monitor_state GROUP BY status')),
            'delay_estimates_ms': [x[0] for x in db.execute("SELECT max(0,observed_at_ms-scheduled_slot_ms-elapsed_ms) FROM probe_results WHERE observed_at_ms>=? AND elapsed_ms IS NOT NULL AND outcome!='unknown'", (measurement_wall,))]}

result = {'completed': False, 'release_qualified': False,
          'limitations': ['Fedora development kernel with Debian-built binary; not production kernel',
              'transient non-root user service; no production filesystem sandbox or capability bounding set',
              'two sequential authenticated API streams, not actual browser tabs',
              'no proxy in measured cgroup; separate isolated proxy test',
              'Telegram disabled; injected transport tests are separate',
              'host ping permission is pre-existing broad policy; narrow/denied tests separate',
              'HTTP timeout phase leaves TCP and ping successful; not all-target timeouts',
              'scheduler latency estimated from completion minus elapsed, not instrumented starts']}
try:
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '2',
        '-subj', '/CN=WP07 controlled CA', '-addext', 'basicConstraints=critical,CA:TRUE',
        '-keyout', str(w / 'ca-key.pem'), '-out', str(w / 'ca.pem')], check=True, capture_output=True)
    subprocess.run(['openssl', 'req', '-newkey', 'rsa:2048', '-nodes', '-subj', '/CN=localhost',
        '-keyout', str(w / 'key.pem'), '-out', str(w / 'leaf.csr')], check=True, capture_output=True)
    (w / 'leaf.ext').write_text('basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\nsubjectAltName=DNS:localhost,IP:127.0.0.1\n')
    subprocess.run(['openssl', 'x509', '-req', '-in', str(w / 'leaf.csr'), '-CA', str(w / 'ca.pem'),
        '-CAkey', str(w / 'ca-key.pem'), '-CAcreateserial', '-days', '2', '-extfile', str(w / 'leaf.ext'),
        '-out', str(w / 'cert.pem')], check=True, capture_output=True)
    subprocess.run(['openssl', 'x509', '-in', str(w / 'ca.pem'), '-outform', 'DER', '-out', str(w / 'cert.der')], check=True)
    http_port, tls_port = target(), target(True)
    config = w / 'config.toml'
    config.write_text(f'mode="development"\nlisten="127.0.0.1:{port}"\nstate_dir="state"\npublic_origin="http://localhost:{port}"\nextra_trust_roots=["cert.der"]\n[[destination_rules]]\ncidr="127.0.0.1/32"\nall_tcp_ports=true\nping=true\n[[destination_rules]]\ncidr="::1/128"\nping=true\n')
    state = w / 'state'
    # Interactive account bootstrap, credentials never written to evidence.
    pid, master = pty.fork()
    if pid == 0:
        os.execl(str(binary), str(binary), 'admin-bootstrap', str(config))
    deadline, pending = time.monotonic() + 20, b''
    try:
        for prompt, answer in zip([b'Administrator username: ', b'New password: ', b'Confirm password: '], ['fixture', password, password]):
            while prompt not in pending:
                assert time.monotonic() < deadline
                if select.select([master], [], [], .1)[0]:
                    pending += os.read(master, 4096)
                assert len(pending) < 16384
            pending = pending.split(prompt, 1)[1]
            os.write(master, (answer + '\n').encode())
        while True:
            child, status = os.waitpid(pid, os.WNOHANG)
            if child:
                assert os.waitstatus_to_exitcode(status) == 0
                break
            assert time.monotonic() < deadline
            time.sleep(.05)
    finally:
        os.close(master)
    start()
    auth = login()
    for i in range(15):
        kind = ['http', 'tcp', 'ping'][i // 5]
        config_data = {'name': f'controlled-{i}', 'kind': kind, 'alerts': False,
            'target': (f'https://127.0.0.1:{tls_port}/' if i % 2 else f'http://127.0.0.1:{http_port}/') if kind == 'http' else ('::1' if kind == 'ping' and i % 2 else '127.0.0.1')}
        if kind == 'tcp':
            config_data['port'] = http_port
        record(f'create controlled monitor {i}', req('/api/v1/monitors', 'POST', config_data, auth)[0] == 201)
    stop()
    result['fixture_rows'] = seed()
    result['starting_database_bytes'] = (state / 'monitor.db').stat().st_size
    start()
    mainpid = int(ctl('show', unit, '-p', 'MainPID', '--value'))
    cg = Path('/sys/fs/cgroup') / ctl('show', unit, '-p', 'ControlGroup', '--value').lstrip('/')
    record('128 MiB memory maximum', (cg / 'memory.max').read_text().strip() == str(128*1024*1024))
    record('swap disabled', (cg / 'memory.swap.max').read_text().strip() == '0')
    measurement_wall, measured_start = int(time.time()*1000), time.monotonic()
    thread = threading.Thread(target=sample)
    thread.start()
    auth = login()
    record('actual login hash under measured cgroup')
    if args.login_burst:
        def failed_login(_):
            code, headers, _ = req('/login')
            assert code == 200
            cookie = next(v.split(';', 1)[0] for k, v in headers if k.lower() == 'set-cookie')
            return req('/auth/login', 'POST', {'username': 'fixture', 'password': 'controlled-wrong-password'},
                       {'Cookie': cookie, 'X-CSRF-Token': cookie.split('=', 1)[1]})[0]
        with ThreadPoolExecutor(max_workers=8) as pool:
            attempts = list(pool.map(failed_login, range(12)))
        result['failed_login_statuses'] = dict(Counter(attempts))
        record('concurrent invalid logins reject without successful authentication',
               set(attempts) <= {401, 429, 503} and 429 in attempts)
    for path in ['/', '/monitors/new', '/settings', '/api/v1/summary', '/api/v1/account/session', '/api/v1/incidents', '/api/v1/notifications', '/api/v1/settings/telegram']:
        code = req(path)[0]
        record('anonymous route denied ' + path, code in (303, 401))
    record('spoofed forwarded headers do not authenticate', req('/api/v1/summary', headers={'X-Real-IP': '127.0.0.1', 'X-Forwarded-For': '127.0.0.1'})[0] == 401)
    record('CSRF missing denied over real HTTP', req('/api/v1/monitors', 'POST', {}, {'Cookie': auth['Cookie']})[0] == 403)
    record('hostile origin denied over real HTTP', req('/api/v1/monitors', 'POST', {}, {**auth, 'Origin': 'https://evil.invalid'})[0] == 403)
    record('oversized inbound headers rejected', req('/login', headers={'X-Padding': 'x'*20000})[0] == 431)
    status, _, body = req('/api/v1/summary', headers=auth)
    ids = [m['id'] for m in json.loads(body)['monitors']]
    if args.browser_bridge:
        # The paired supervisor consumes this single pipe message without logging it.
        print('WP07_BROWSER_BRIDGE ' + json.dumps({'port': port, 'cookie': auth['Cookie']}), flush=True)
    next_poll, next_summary = 0, 0
    while time.monotonic() - measured_start < args.seconds:
        elapsed = time.monotonic() - measured_start
        # An initial success window, controlled failure/timeout/header phases,
        # then sustained successful TLS/TCP/ping load for the remaining soak.
        next_phase = ('success' if elapsed < 120 or elapsed >= 540 else
                      'http-failure' if elapsed < 270 else
                      'http-timeout' if elapsed < 450 else 'oversized-probe-headers')
        if next_phase != phase:
            phase = next_phase
            with (evidence / 'transitions.jsonl').open('a') as out:
                out.write(json.dumps({'seconds': elapsed, 'phase': phase}) + '\n')
        if elapsed >= next_poll:
            if elapsed > 3500 and int(elapsed) % 3500 < 20:
                auth = login()  # real refresh within two-hour idle expiry
            for tab in range(2):
                before = time.monotonic()
                code, _, body = req('/api/v1/summary', headers=auth)
                latencies.append((time.monotonic()-before)*1000)
                api_statuses[code] += 1
                assert code == 200
                summary = json.loads(body)
                assert len(summary['monitors']) == 15
            code, _, body = req(f'/api/v1/monitors/{ids[0]}/history?range_ms={90*86400000}', headers=auth)
            record('bounded 90-day history read', code == 200 and len(json.loads(body)['points']) <= 300)
            next_poll += 15
        if elapsed >= next_summary:
            data = inspect_db()
            delays = data.pop('delay_estimates_ms')
            progress = {'seconds': round(elapsed, 3), 'phase': phase, **data,
                'api_samples': len(latencies), 'api_p95_ms': percentile(latencies, .95),
                'estimated_schedule_p99_ms': percentile(delays, .99),
                'last_memory': samples[-1] if samples else None}
            (evidence / 'progress.json').write_text(json.dumps(progress, indent=2) + '\n')
            with (evidence / 'minutes.jsonl').open('a') as out:
                out.write(json.dumps(progress) + '\n')
            next_summary += 60
        sample_stop.wait(.2)
    sample_stop.set()
    thread.join(5)
    events = dict((k, int(v)) for k, v in (line.split() for line in (cg / 'memory.events').read_text().splitlines()))
    swap = int((cg / 'memory.swap.current').read_text())
    end_db = inspect_db()
    delays = end_db.pop('delay_estimates_ms')
    result.update({'elapsed_seconds': round(time.monotonic()-measured_start, 3), 'samples': len(samples),
        'peak_rss_bytes': max(x['hwm'] for x in samples), 'steady_final_rss_bytes': samples[-1]['rss'],
        'peak_cgroup_current_bytes': max(x['cgroup_current'] for x in samples),
        'kernel_cgroup_peak_bytes': int((cg / 'memory.peak').read_text()),
        'memory_events': events, 'swap_bytes': swap,
        'cpu_one_core_percent': (samples[-1]['cpu_usec']-samples[0]['cpu_usec'])/((samples[-1]['seconds']-samples[0]['seconds'])*10000),
        'api_p95_ms': percentile(latencies, .95), 'api_samples': len(latencies), 'api_statuses': dict(api_statuses),
        'estimated_schedule_p99_ms': percentile(delays, .99), 'final_database': end_db,
        'peak_state_bytes': max(x['state_bytes'] for x in samples), 'peak_wal_bytes': max(x['wal_bytes'] for x in samples)})
    result['security'] = [line for line in Path(f'/proc/{mainpid}/status').read_text().splitlines()
                          if line.startswith(('Uid:', 'Gid:', 'CapEff:', 'NoNewPrivs:'))]
    result['disk_accounting'] = 'logical file lengths; allocated blocks and filesystem metadata must also be measured separately'
    result['phase_peaks'] = {name: {'rss_bytes': max(x['rss'] for x in samples if x['phase'] == name),
                                  'cgroup_bytes': max(x['cgroup_current'] for x in samples if x['phase'] == name)}
                             for name in sorted({x['phase'] for x in samples})}
    record('no cgroup OOM and no swap', events.get('oom', 0) == events.get('oom_kill', 0) == swap == 0)
    record('young incidents not truncated at 10000', end_db['incidents'] >= 10001)
    stop()
    # Full retained fixture snapshot + actual copy for staged binary upgrade.
    for name in ('current', 'rollback'):
        shutil.copyfile(binary, w / ('binary-' + name))
    for command in ('backup', 'restore'):
        before = time.monotonic()
        subprocess.run([str(binary), command, str(config)], check=True, timeout=120, capture_output=True)
        result[command + '_seconds'] = time.monotonic()-before
        result[command + '_incremental_files_bytes'] = sum(p.stat().st_size for p in w.rglob('*') if p.is_file())
    start()
    record('retained fixture restore readiness', req('/health/ready')[0] == 200)
    stop()
    record('retained snapshot and staged binary copies within 2 GiB', max(result['backup_incremental_files_bytes'], result['restore_incremental_files_bytes']) <= 2048*1024*1024)
    result['completed'] = True
except BaseException as error:
    result['failure'] = {'type': type(error).__name__, 'message': str(error)[:500]}
    raise
finally:
    sample_stop.set()
    if 'thread' in globals():
        thread.join(5)
    subprocess.run(['systemctl', '--user', 'stop', unit], capture_output=True, timeout=20)
    subprocess.run(['systemctl', '--user', 'reset-failed', unit], capture_output=True, timeout=20)
    for server in servers:
        server.shutdown()
        server.server_close()
    result.update({'checks': checks, 'runtime_seconds': time.monotonic()-started,
        'binary_sha256': hashlib.file_digest(binary.open('rb'), 'sha256').hexdigest(),
        'requested_seconds': args.seconds, 'evidence_directory': str(evidence),
        'working_directory': str(w)})
    (evidence / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))
