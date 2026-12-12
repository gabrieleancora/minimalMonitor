"""Controlled real-socket timeout and confirmation scenario inside a private netns."""
from collections import Counter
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
import socket
import sqlite3
import ssl
import subprocess
import sys
import threading
import time

binary, work = (Path(arg).resolve(strict=True) for arg in sys.argv[1:3])
mode = sys.argv[3]
assert mode in ('staggered', 'synchronized')
project = Path.cwd().resolve()
assert str(project).startswith('/home/gabriele/rust-develop/minimalMonitor/validation/wp07/run-')
assert work.is_relative_to(project / 'target') and binary == project / 'target/release/minimalmonitor'
assert os.getuid() == 1000 and os.getgid() == 1000
assert os.readlink('/proc/self/ns/net') != os.environ['WP07_PARENT_NETNS']
assert next(x for x in Path('/proc/self/status').read_text().splitlines() if x.startswith('CapEff:')).split()[1] == '0000000000000000'
stamp = time.strftime('%Y%m%d-%H%M%S', time.gmtime())
evidence = project / 'evidence' / ('netns-fault-' + stamp)
evidence.mkdir()
result = {'completed': False, 'mode': mode, 'binary_sha256': hashlib.file_digest(binary.open('rb'), 'sha256').hexdigest(),
          'limitations': ['Fedora development kernel, private network namespace, no production sandbox',
                          'schedule set directly in the test fixture',
                          'no browser, production Telegram sender, proxy or real endpoint',
                          'RSS measures service process, not all host or proxy overhead']}
servers = []
process = None
sample_stop = threading.Event()
samples, api_times, api_codes = [], [], []
password = secrets.token_urlsafe(32)
command_pipe = open(work / 'commands', 'w', buffering=1)

def network(command):
    command_pipe.write(command + '\n')
    with open(work / 'acks') as ack:
        assert ack.readline().strip() == 'ok', 'namespace firewall control failed'

class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header('Content-Length', '0')
        self.end_headers()
    def log_message(self, *_):
        pass

def target(tls=False):
    server = http.server.ThreadingHTTPServer(('127.0.0.2', 0), Handler)
    if tls:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(work / 'cert.pem', work / 'key.pem')
        server.socket = context.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    servers.append(server)
    return server.server_port

def request(path, method='GET', data=None, headers=None):
    client = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
    try:
        client.request(method, path, None if data is None else json.dumps(data),
                       {'Host': f'localhost:{port}', 'Origin': f'http://localhost:{port}',
                        'Content-Type': 'application/json', **(headers or {})})
        response = client.getresponse()
        body = response.read(262145)
        assert len(body) <= 262144
        return response.status, response.getheaders(), body
    finally:
        client.close()

def bootstrap():
    pid, master = pty.fork()
    if pid == 0:
        os.execl(str(binary), str(binary), 'admin-bootstrap', str(config))
    deadline, pending = time.monotonic() + 20, b''
    try:
        for prompt, answer in zip([b'Administrator username: ', b'New password: ', b'Confirm password: '],
                                  ['fixture', password, password]):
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
                return
            assert time.monotonic() < deadline
            time.sleep(.05)
    finally:
        os.close(master)

def sample():
    while not sample_stop.is_set():
        try:
            lines = Path(f'/proc/{process.pid}/status').read_text().splitlines()
            mem = {line.split(':')[0]: int(line.split()[1]) * 1024 for line in lines
                   if line.startswith(('VmRSS:', 'VmHWM:'))}
            stat = Path(f'/proc/{process.pid}/stat').read_text().rsplit(')', 1)[1].split()
            samples.append({'seconds': time.monotonic() - started, 'rss': mem['VmRSS'],
                            'hwm': mem['VmHWM'], 'cpu_ticks': int(stat[11]) + int(stat[12])})
            before = time.monotonic()
            code, _, _ = request('/api/v1/summary', headers=auth)
            api_times.append((time.monotonic() - before) * 1000)
            api_codes.append(code)
        except (OSError, KeyError, ValueError):
            break
        sample_stop.wait(2)

try:
    for args in [
        ['req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '2', '-subj', '/CN=controlled CA',
         '-addext', 'basicConstraints=critical,CA:TRUE', '-keyout', str(work / 'ca-key.pem'), '-out', str(work / 'ca.pem')],
        ['req', '-newkey', 'rsa:2048', '-nodes', '-subj', '/CN=controlled target',
         '-keyout', str(work / 'key.pem'), '-out', str(work / 'leaf.csr')],
    ]:
        subprocess.run(['openssl', *args], check=True, capture_output=True)
    (work / 'leaf.ext').write_text('basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\nsubjectAltName=IP:127.0.0.2\n')
    subprocess.run(['openssl', 'x509', '-req', '-in', str(work / 'leaf.csr'), '-CA', str(work / 'ca.pem'),
                    '-CAkey', str(work / 'ca-key.pem'), '-CAcreateserial', '-days', '2',
                    '-extfile', str(work / 'leaf.ext'), '-out', str(work / 'cert.pem')], check=True, capture_output=True)
    subprocess.run(['openssl', 'x509', '-in', str(work / 'ca.pem'), '-outform', 'DER',
                    '-out', str(work / 'cert.der')], check=True, capture_output=True)
    http_port, tls_port = target(), target(True)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    config = work / 'config.toml'
    config.write_text(f'mode="development"\nlisten="127.0.0.1:{port}"\nstate_dir="state"\n'
                      f'public_origin="http://localhost:{port}"\nextra_trust_roots=["cert.der"]\n'
                      '[[destination_rules]]\ncidr="127.0.0.2/32"\nall_tcp_ports=true\nping=true\n')
    state = work / 'state'
    bootstrap()
    with (work / 'service.log').open('wb') as log:
        process = subprocess.Popen([str(binary), 'serve', str(config)], stdout=log, stderr=log)
        end = time.monotonic() + 15
        while True:
            assert process.poll() is None, 'service exited during startup'
            try:
                if request('/health/ready')[0] == 200:
                    break
            except OSError:
                pass
            assert time.monotonic() < end
            time.sleep(.1)
        code, headers, _ = request('/login')
        assert code == 200
        cookie = next(v.split(';', 1)[0] for k, v in headers if k.lower() == 'set-cookie')
        code, headers, body = request('/auth/login', 'POST', {'username': 'fixture', 'password': password},
                                      {'Cookie': cookie, 'X-CSRF-Token': cookie.split('=', 1)[1]})
        assert code == 200
        session = next(v.split(';', 1)[0] for k, v in headers if k.lower() == 'set-cookie' and v.startswith('mm-dev-session='))
        auth = {'Cookie': session, 'X-CSRF-Token': json.loads(body)['csrf_token']}
        for i in range(15):
            kind = ['http', 'tcp', 'ping'][i // 5]
            item = {'name': f'controlled-{i}', 'kind': kind, 'enabled': False, 'alerts': False,
                    'target': (f'https://127.0.0.2:{tls_port}/' if i % 2 else f'http://127.0.0.2:{http_port}/')
                    if kind == 'http' else '127.0.0.2'}
            if kind == 'tcp':
                item['port'] = http_port
            assert request('/api/v1/monitors', 'POST', item, auth)[0] == 201
        started = time.monotonic()
        sampler = threading.Thread(target=sample)
        sampler.start()
        network('drop')
        with closing(sqlite3.connect(state / 'monitor.db', timeout=5)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            ids = [row[0] for row in db.execute('SELECT id FROM monitors ORDER BY id')]
            assert len(ids) == 15
            base = int(time.time() * 1000) + 4000
            due = {mid: base + (i // 4) * 7000 * (mode == 'staggered') for i, mid in enumerate(ids)}
            for mid in ids:
                db.execute('UPDATE monitors SET enabled=1 WHERE id=?', (mid,))
                db.execute("UPDATE monitor_state SET status='unknown',next_due_ms=?,cadence='normal' WHERE monitor_id=?", (due[mid], mid))
                db.execute('UPDATE schedule_epochs SET enabled_end_ms=NULL,anchor_at_ms=? WHERE id=(SELECT epoch_id FROM monitor_state WHERE monitor_id=?)', (due[mid], mid))
        result['due_group_offsets_ms'] = [0, 7000, 14000, 21000] if mode == 'staggered' else [0]
        deadline = time.monotonic() + 48
        while True:
            with closing(sqlite3.connect(state / 'monitor.db', timeout=3)) as db:
                rows = [db.execute('SELECT outcome,error_category,elapsed_ms,observed_at_ms FROM probe_results WHERE monitor_id=? AND scheduled_slot_ms=?',
                                   (mid, due[mid])).fetchone() for mid in ids]
                current = list(db.execute('SELECT monitor_id,status,next_due_ms FROM monitor_state ORDER BY monitor_id'))
            if all(row is not None for row in rows):
                break
            assert time.monotonic() < deadline, 'not all planned slots were recorded'
            time.sleep(.2)
        result['initial_outcomes'] = dict(Counter(f'{r[0]}:{r[1]}' for r in rows))
        result['elapsed_range_ms'] = [min(r[2] or 0 for r in rows), max(r[2] or 0 for r in rows)]
        result['pending_confirmation_count'] = sum(status == 'pending_failure' for _, status, _ in current)
        result['confirmation_delays_ms'] = sorted({next_due - rows[ids.index(mid)][3]
                                                    for mid, status, next_due in current if status == 'pending_failure'})
        timeouts = result['initial_outcomes'].get('failure:timeout', 0)
        unknown = result['initial_outcomes'].get('unknown:scheduler', 0)
        if mode == 'staggered':
            assert timeouts == 15 and unknown == 0
        else:
            assert 1 <= timeouts <= 4 and timeouts + unknown == 15
        assert result['pending_confirmation_count'] == timeouts
        assert result['confirmation_delays_ms'] == [30000]
        network('allow')
        allowed = time.monotonic()
        deadline = allowed + (45 if mode == 'staggered' else 70)
        while True:
            with closing(sqlite3.connect(state / 'monitor.db', timeout=3)) as db:
                statuses = dict(db.execute('SELECT status,count(*) FROM monitor_state GROUP BY status'))
            if statuses == {'up': 15}:
                break
            assert time.monotonic() < deadline, 'confirmation recovery did not finish'
            time.sleep(.2)
        result['all_up_after_seconds'] = round(time.monotonic() - allowed, 3)
        with closing(sqlite3.connect(state / 'monitor.db', timeout=3)) as db:
            result['coverage'] = dict(zip(['expected', 'successful', 'failed', 'unknown'],
                db.execute('SELECT sum(expected),sum(successful),sum(failed),sum(unknown) FROM hourly_stats').fetchone()))
            result['incident_count'] = db.execute('SELECT count(*) FROM incidents').fetchone()[0]
            result['outbox_count'] = db.execute('SELECT count(*) FROM notification_outbox').fetchone()[0]
        assert result['coverage'] == {'expected': 30, 'successful': 15, 'failed': timeouts, 'unknown': unknown}
        assert result['incident_count'] == result['outbox_count'] == 0
        sample_stop.set()
        sampler.join(5)
        assert samples and api_times and set(api_codes) == {200}
        result['peak_rss_bytes'] = max(s['hwm'] for s in samples)
        result['cpu_one_core_percent'] = (samples[-1]['cpu_ticks'] - samples[0]['cpu_ticks']) / os.sysconf('SC_CLK_TCK') / (samples[-1]['seconds'] - samples[0]['seconds']) * 100
        result['api_p95_ms'] = sorted(api_times)[math.ceil(.95 * len(api_times)) - 1]
        result['api_samples'] = len(api_times)
        result['api_statuses'] = dict(Counter(api_codes))
        result['completed'] = True
except BaseException as exc:
    result['failure'] = {'type': type(exc).__name__, 'message': str(exc)[:300]}
    raise
finally:
    sample_stop.set()
    if 'sampler' in globals():
        sampler.join(5)
    if process and process.poll() is None:
        process.send_signal(signal.SIGTERM)
        process.wait(timeout=15)
        result['service_exit'] = process.returncode
    command_pipe.close()
    for server in servers:
        server.shutdown()
        server.server_close()
    for name in ('key.pem', 'ca-key.pem'):
        (work / name).unlink(missing_ok=True)
    (evidence / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2), flush=True)
