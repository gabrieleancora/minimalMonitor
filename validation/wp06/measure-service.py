"""Short 15-monitor exercise INSIDE isolated Debian systemd lab only.
The simulator/sampler are outside the measured Rust service cgroup. The test
uses an explicit mount-sandbox override; it is not full unit or soak evidence.
"""
import http.client,http.server,json,os,pathlib,pty,secrets,select,subprocess,sys,threading,time
assert pathlib.Path('/proc/1/comm').read_text().strip()=='systemd'
assert pathlib.Path('/etc/systemd/system/minimalmonitor.service.d/lab.conf').exists()
binary='/opt/minimalmonitor/current/minimalmonitor';config='/etc/minimalmonitor/config.toml'
def ctl(*args):return subprocess.check_output(['systemctl',*args],text=True).strip()
ctl('stop','minimalmonitor.service')
password=secrets.token_urlsafe(24)
pid,master=pty.fork()
if pid==0:
    os.setgroups([]);os.setgid(1100);os.setuid(1100);os.execl(binary,binary,sys.argv[1] if len(sys.argv)>1 else 'admin-bootstrap',config)
pending=b'';deadline=time.monotonic()+15
try:
    for prompt,answer in zip([b'Administrator username: ',b'New password: ',b'Confirm password: '],['fixture',password,password]):
        while prompt not in pending:
            assert time.monotonic()<deadline
            if select.select([master],[],[],.1)[0]:pending+=os.read(master,4096)
            assert len(pending)<16384
        pending=pending.split(prompt,1)[1];os.write(master,(answer+'\n').encode())
    _,status=os.waitpid(pid,0);assert os.waitstatus_to_exitcode(status)==0
finally:os.close(master)
class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):self.send_response(200);self.send_header('Content-Length','0');self.end_headers()
    def log_message(self,*args):pass
server=http.server.ThreadingHTTPServer(('127.0.0.1',0),Handler);threading.Thread(target=server.serve_forever,daemon=True).start();target_port=server.server_port
with open(config,'a') as f:
    f.write(f'\n[[destination_rules]]\ncidr="127.0.0.1/32"\nall_tcp_ports=true\nping=true\n\n[[destination_rules]]\ncidr="::1/128"\nping=true\n')
ctl('start','minimalmonitor.service')
pid=int(ctl('show','minimalmonitor.service','-p','MainPID','--value'));cg=pathlib.Path('/sys/fs/cgroup')/ctl('show','minimalmonitor.service','-p','ControlGroup','--value').lstrip('/')
assert (cg/'memory.max').read_text().strip()==str(128*1024*1024)
assert (cg/'memory.swap.max').read_text().strip()=='0'
stop=threading.Event();samples=[];started=time.monotonic()
def sample():
    while not stop.is_set():
        status=pathlib.Path(f'/proc/{pid}/status').read_text();fields={x.split(':')[0]:x.split()[1] for x in status.splitlines() if x.startswith(('VmRSS:','VmHWM:'))}
        samples.append({'seconds':round(time.monotonic()-started,3),'rss':int(fields['VmRSS'])*1024,'hwm':int(fields['VmHWM'])*1024,'cgroup_current':int((cg/'memory.current').read_text())});stop.wait(.02)
thread=threading.Thread(target=sample);thread.start()
def req(path,method='GET',data=None,headers=None):
    c=http.client.HTTPConnection('127.0.0.1',18080,timeout=6)
    try:
        c.request(method,path,None if data is None else json.dumps(data),{'Host':'monitor.gabry.win','Origin':'https://monitor.gabry.win','X-Real-IP':'127.0.0.1','Content-Type':'application/json',**(headers or {})})
        r=c.getresponse();body=r.read(262145);assert len(body)<=262144
        return r.status,r.getheaders(),body
    finally:c.close()
try:
    for _ in range(100):
        try:
            if req('/health/ready')[0]==200:break
        except OSError:pass
        time.sleep(.05)
    status,headers,_=req('/login');assert status==200
    cookie=next(v.split(';',1)[0] for k,v in headers if k.lower()=='set-cookie');csrf=cookie.split('=',1)[1]
    status,headers,body=req('/auth/login','POST',{'username':'fixture','password':password},{'Cookie':cookie,'X-CSRF-Token':csrf});assert status==200
    cookie=next(v.split(';',1)[0] for k,v in headers if k.lower()=='set-cookie' and v.startswith('__Host-mm-session='));csrf=json.loads(body)['csrf_token'];auth={'Cookie':cookie,'X-CSRF-Token':csrf}
    for i in range(15):
        kind=['http','tcp','ping'][i//5]
        target=f'http://127.0.0.1:{target_port}' if kind=='http' else ('::1' if kind=='ping' and i%2 else '127.0.0.1')
        data={'name':f'controlled-{i}','kind':kind,'target':target,'alerts':False}
        if kind=='tcp':data['port']=target_port
        assert req('/api/v1/monitors','POST',data,auth)[0]==201
    cpu0=int(dict(x.split() for x in (cg/'cpu.stat').read_text().splitlines())['usage_usec'])
    latencies=[];last_summary=None
    # Two sequential summary polls model two visible tabs' 15-second cadence.
    # The actual browser/HTTPS/Telegram/timeout phases belong to WP-07.
    for _ in range(6):
        for tab in range(2):
            t=time.monotonic();status,_,body=req('/api/v1/summary',headers=auth);latencies.append((time.monotonic()-t)*1000);assert status==200;last_summary=json.loads(body)
        if time.monotonic()-started<75:time.sleep(15)
    elapsed=time.monotonic()-started;cpu1=int(dict(x.split() for x in (cg/'cpu.stat').read_text().splitlines())['usage_usec'])
    status_text=pathlib.Path(f'/proc/{pid}/status').read_text()
    security=[x for x in status_text.splitlines() if x.startswith(('Uid:','Gid:','CapEff:','CapBnd:','NoNewPrivs:'))]
    events=dict((k,int(v)) for k,v in (x.split() for x in (cg/'memory.events').read_text().splitlines()))
    assert events.get('oom_kill',0)==0
    result={'scenario':'short Debian 15 monitors: five HTTP, five TCP, five v4/v6 ping, generated-account login, two summary streams; no Telegram/HTTPS probes/fault phases',
      'full_filesystem_sandbox':False,'seconds':round(elapsed,3),'sample_count':len(samples),'peak_rss_bytes':max(x['hwm'] for x in samples),
      'peak_cgroup_current_bytes':max(x['cgroup_current'] for x in samples),'kernel_cgroup_peak_bytes':int((cg/'memory.peak').read_text()),
      'steady_final_rss_bytes':samples[-1]['rss'],'cpu_one_core_percent':round((cpu1-cpu0)/(elapsed*1e6)*100,3),
      'api_sample_p95_ms':round(sorted(latencies)[int(.95*(len(latencies)-1))],3),'memory_events':events,'security':security,
      'state_bytes':sum(p.stat().st_size for p in pathlib.Path('/var/lib/minimalmonitor').iterdir() if p.is_file()),'summary_monitor_count':len(last_summary.get('monitors',[]))}
    pathlib.Path('/work/evidence/service-samples.json').write_text(json.dumps(samples))
    print(json.dumps(result,indent=2))
finally:
    stop.set();thread.join(timeout=3);server.shutdown();ctl('stop','minimalmonitor.service')
