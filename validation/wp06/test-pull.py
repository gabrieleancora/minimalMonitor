"""Linux-only bounded NAS collector tests; a fake SSH emits controlled bytes."""
import hashlib,http.client,json,os,pathlib,shutil,socket,subprocess,sys,tempfile,time
binary=pathlib.Path(sys.argv[1]).resolve();root=pathlib.Path.cwd()
w=pathlib.Path(tempfile.mkdtemp(prefix='wp06-pull-',dir=root/'target'));os.chmod(w,0o700)
with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
config=w/'app.toml';config.write_text(f'mode="development"\nlisten="127.0.0.1:{port}"\nstate_dir="state"\npublic_origin="http://localhost:{port}"\n')
p=subprocess.Popen([str(binary),'serve',str(config)],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
try:
    for _ in range(100):
        try:
            c=http.client.HTTPConnection('127.0.0.1',port,timeout=1);c.request('GET','/health/ready');r=c.getresponse();r.read();c.close()
            if r.status==200:break
        except OSError:pass
        time.sleep(.05)
    p.terminate();p.communicate(timeout=15);assert p.returncode==0
finally:
    if p.poll() is None:p.kill();p.communicate(timeout=5)
subprocess.run([str(binary),'backup',str(config)],check=True,timeout=40)
source=w/'state/recovery.db';sha=hashlib.file_digest(source.open('rb'),'sha256').hexdigest()
fake=w/'bin';fake.mkdir();ssh=fake/'ssh'
ssh.write_text('#!/usr/bin/env python3\nimport os,shutil,sys\nwith open(os.environ["WP06_FIXTURE_FILE"],"rb") as f:shutil.copyfileobj(f,sys.stdout.buffer)\n');ssh.chmod(0o700)
nas=w/'nas';nas.mkdir(mode=0o700);env={**os.environ,'PATH':str(fake)+os.pathsep+os.environ['PATH'],'WP06_FIXTURE_FILE':str(source)}
def pull(dest,hash_value,ok):
    p=subprocess.run([sys.executable,'deploy/backup/pull.py','--host','controlled-alias','--identity','unused-fixture','--known-hosts','unused-fixture','--sha256',hash_value,str(dest)],env=env,capture_output=True,timeout=10)
    assert (p.returncode==0)==ok
pull(nas/'saved.db',sha,True);assert hashlib.file_digest((nas/'saved.db').open('rb'),'sha256').hexdigest()==sha
pull(nas/'saved.db',sha,False);pull(nas/'bad.db','0'*64,False);assert not (nas/'bad.db').exists()
source=w/'foreign';source.write_bytes(b'not sqlite');env['WP06_FIXTURE_FILE']=str(source)
pull(nas/'foreign.db',hashlib.sha256(source.read_bytes()).hexdigest(),False);assert not (nas/'foreign.db').exists()
assert not list(nas.glob('.minimalmonitor-pull-*'))
print(json.dumps({'passed':True,'checks':['atomic verified snapshot publication','existing good backup never overwritten','checksum mismatch rejected','foreign snapshot rejected','failed staging removed'],'transport':'controlled fake SSH, no real NAS contacted'},indent=2))
