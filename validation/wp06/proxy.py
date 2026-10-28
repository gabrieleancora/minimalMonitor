"""Isolated Debian Nginx TLS/HTTP2/proxy limits; one controlled unrelated vhost.
Run inside test container only. No real certificates or network targets.
"""
import hashlib,http.client,json,os,pathlib,socket,ssl,subprocess,sys,tempfile,time
from contextlib import closing
from h2.config import H2Configuration
from h2.connection import H2Connection
from h2.events import ResponseReceived,StreamEnded
root=pathlib.Path.cwd(); binary=pathlib.Path(sys.argv[1]).resolve()
w=pathlib.Path(tempfile.mkdtemp(prefix='wp06-proxy-',dir=root/'target'));os.chmod(w,0o755)
(w/'cert').mkdir();(w/'nginx').mkdir();(w/'state').mkdir(mode=0o700)
subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=monitor.gabry.win','-addext','subjectAltName=DNS:monitor.gabry.win','-keyout',str(w/'cert/key.pem'),'-out',str(w/'cert/cert.pem')],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
# Fixed backend matches shipped templates; container has no other host listener.
config=w/'app.toml';config.write_text(f'mode="production"\nlisten="127.0.0.1:18080"\nstate_dir="{w}/state"\npublic_origin="https://monitor.gabry.win"\ntrusted_proxy="127.0.0.1"\n')
site=(root/'deploy/nginx/site.conf').read_text().replace('listen 80;','listen 127.0.0.1:18081;').replace('listen [::]:80;','').replace('listen 443 ssl http2;','listen 127.0.0.1:18443 ssl http2;').replace('listen [::]:443 ssl http2;','').replace('/etc/minimalmonitor/tls/fullchain.pem',str(w/'cert/cert.pem')).replace('/etc/minimalmonitor/tls/privkey.pem',str(w/'cert/key.pem')).replace('/etc/nginx/minimalmonitor/proxy.conf',str(root/'deploy/nginx/proxy.conf'))
(w/'nginx/site.conf').write_text(site)
# Safe canary simulates another already-running site. Baseline then add monitor.
canary='server { listen 127.0.0.1:18444; server_name existing.invalid; location / { return 200 "existing-site-ok"; } }'
base=f'worker_processes 1; pid {w}/nginx/pid; error_log /dev/null crit; events {{worker_connections 128;}} http {{ access_log off; client_body_temp_path {w}/nginx/body; proxy_temp_path {w}/nginx/proxy; fastcgi_temp_path {w}/nginx/fastcgi; uwsgi_temp_path {w}/nginx/uwsgi; scgi_temp_path {w}/nginx/scgi; {canary} '
nginx_config=w/'nginx/nginx.conf';nginx_config.write_text(base+'}')
children=[];checks=[]
def req(port,path='/',headers=None,tls=False):
    if tls:
        ctx=ssl.create_default_context(cafile=str(w/'cert/cert.pem'))
        # Keep real hostname verification with numeric connect and explicit SNI.
        raw=socket.create_connection(('127.0.0.1',port),timeout=6)
        sock=ctx.wrap_socket(raw,server_hostname='monitor.gabry.win')
        c=http.client.HTTPConnection('127.0.0.1',port,timeout=6);c.sock=sock
    else:c=http.client.HTTPConnection('127.0.0.1',port,timeout=6)
    try:
        c.request('GET',path,headers={'Host':'monitor.gabry.win',**(headers or {})});r=c.getresponse()
        return r.status,dict(r.getheaders()),r.read()
    finally:c.close()
def ready(port,path):
    for _ in range(100):
        try:
            if req(port,path)[0]==200:return
        except OSError:pass
        time.sleep(.05)
    raise AssertionError('readiness deadline')
def rss(p):
    return int(next(x.split()[1] for x in pathlib.Path(f'/proc/{p}/status').read_text().splitlines() if x.startswith('VmRSS:')))*1024
def proxy_rss(pid):
    child=pathlib.Path(f'/proc/{pid}/task/{pid}/children').read_text().split()
    return sum(rss(int(x)) for x in [str(pid)]+child)
try:
    app=subprocess.Popen([str(binary),'serve',str(config)],stdout=subprocess.PIPE,stderr=subprocess.PIPE);children.append(app)
    ready(18080,'/health/ready')
    subprocess.run(['nginx','-e','stderr','-t','-p',str(w/'nginx')+'/', '-c',str(nginx_config)],check=True,capture_output=True)
    nginx=subprocess.Popen(['nginx','-e','stderr','-p',str(w/'nginx')+'/', '-c',str(nginx_config),'-g','daemon off;'],stdout=subprocess.PIPE,stderr=subprocess.PIPE);children.append(nginx)
    ready(18444,'/');before=req(18444)[2];baseline=proxy_rss(nginx.pid)
    nginx_config.write_text(base+f'include {root}/deploy/nginx/http.conf; include {w}/nginx/site.conf; }}')
    subprocess.run(['nginx','-e','stderr','-t','-p',str(w/'nginx')+'/', '-c',str(nginx_config)],check=True,capture_output=True)
    subprocess.run(['nginx','-e','stderr','-s','reload','-p',str(w/'nginx')+'/', '-c',str(nginx_config)],check=True,capture_output=True);time.sleep(.4)
    assert req(18444)[2]==before==b'existing-site-ok';checks.append('existing canary survives configuration reload')
    assert req(18081)[0]==308
    assert req(18443,'/login',tls=True)[0]==200;checks.append('verified TLS, canonical proxy Host and required X-Real-IP')
    for path in ['/health','/health/live','/health/ready','/health/%72eady','/health/ready?x=1']:
        assert req(18443,path,tls=True)[0]==404
    checks.append('health routes excluded, including normalized and query paths')
    assert req(18443,'/api/v1/summary',{'X-Real-IP':'127.0.0.1','X-Forwarded-For':'127.0.0.1'},True)[0]==401
    checks.append('spoofed identity headers do not authenticate')
    # Nginx body admission is checked before backend credentials/CSRF.
    ctx=ssl.create_default_context(cafile=str(w/'cert/cert.pem'))
    raw=ctx.wrap_socket(socket.create_connection(('127.0.0.1',18443),timeout=6),server_hostname='monitor.gabry.win')
    raw.sendall(b'POST /auth/login HTTP/1.1\r\nHost: monitor.gabry.win\r\nContent-Length: 1025\r\nConnection: close\r\n\r\n')
    assert b' 413 ' in raw.recv(8192);raw.close();checks.append('login body over 1 KiB rejected at proxy')
    # Let request bucket refill before an HTTP/2 concurrent stream burst.
    time.sleep(3)
    ctx.set_alpn_protocols(['h2']);s=ctx.wrap_socket(socket.create_connection(('127.0.0.1',18443),timeout=6),server_hostname='monitor.gabry.win')
    assert s.selected_alpn_protocol()=='h2'
    h=H2Connection(config=H2Configuration(client_side=True));h.initiate_connection();s.sendall(h.data_to_send())
    streams=[]
    for _ in range(25):
        i=h.get_next_available_stream_id();streams.append(i);h.send_headers(i,[(':method','GET'),(':scheme','https'),(':authority','monitor.gabry.win'),(':path','/api/v1/summary')],end_stream=True)
    s.sendall(h.data_to_send());statuses=[];ended=set()
    while len(ended)<len(streams):
        data=s.recv(65535);assert data
        for event in h.receive_data(data):
            if isinstance(event,ResponseReceived):statuses.append(dict(event.headers)[b':status'].decode())
            if isinstance(event,StreamEnded):ended.add(event.stream_id)
        pending=h.data_to_send()
        if pending:s.sendall(pending)
    s.close();assert '429' in statuses and '401' in statuses
    checks.append('HTTP/2 stream burst limited with 429; allowed API requests remain authenticated')
    assert req(18444)[2]==before;checks.append('canary remains healthy during monitor rate limiting')
    after=proxy_rss(nginx.pid)
    print(json.dumps({'passed':True,'checks':checks,'nginx':subprocess.run(['nginx','-e','stderr','-v'],capture_output=True,text=True).stderr.strip(),
      'nginx_baseline_rss_sum_bytes':baseline,'nginx_monitor_rss_sum_bytes':after,'nginx_incremental_rss_sum_bytes':after-baseline,
      'shared_zone_reserved_bytes':4*1024*1024,'measurement':'one worker, short isolated canary; RSS sums double-count shared pages; not production overhead'},indent=2))
finally:
    for p in reversed(children):
        if p.poll() is None:p.terminate()
        try:p.communicate(timeout=15)
        except subprocess.TimeoutExpired:p.kill();p.communicate(timeout=5)
