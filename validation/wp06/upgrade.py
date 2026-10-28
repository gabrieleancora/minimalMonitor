"""Debian real previous/current schema-4 release-switch and restore rehearsal."""
import hashlib,http.client,json,os,pathlib,socket,sqlite3,subprocess,sys,tempfile,time
old,new=map(lambda p:pathlib.Path(p).resolve(),sys.argv[1:3]);root=pathlib.Path.cwd()
w=pathlib.Path(tempfile.mkdtemp(prefix='wp06-upgrade-',dir=root/'target'))
with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
config=w/'app.toml';config.write_text(f'mode="development"\nlisten="127.0.0.1:{port}"\nstate_dir="state"\npublic_origin="http://localhost:{port}"\n')
current=w/'current';current.symlink_to(old);children=[]
def switch(binary):
    stage=w/'next';stage.symlink_to(binary);os.replace(stage,current)
def launch():
    p=subprocess.Popen([str(current),'serve',str(config)],stdout=subprocess.PIPE,stderr=subprocess.PIPE);children.append(p)
    for _ in range(100):
        assert p.poll() is None
        try:
            c=http.client.HTTPConnection('127.0.0.1',port,timeout=1);c.request('GET','/health/ready');r=c.getresponse();r.read();c.close()
            if r.status==200:return p
        except OSError:pass
        time.sleep(.05)
    raise AssertionError('readiness')
def stop(p):p.terminate();p.communicate(timeout=15);assert p.returncode==0
started=time.monotonic()
try:
    p=launch();stop(p);inode=(w/'state/owner.lock').stat().st_ino
    with sqlite3.connect(w/'state/monitor.db') as db:db.execute('UPDATE settings SET revision=7')
    subprocess.run([str(new),'backup',str(config)],check=True,timeout=40)
    switch(new);p=launch();stop(p)
    with sqlite3.connect(w/'state/monitor.db') as db:db.execute('UPDATE settings SET revision=9')
    switch(old);p=launch();stop(p)
    with sqlite3.connect(w/'state/monitor.db') as db:
        assert db.execute('SELECT revision FROM settings').fetchone()[0]==9
        db.execute('PRAGMA user_version=999')
    failure=subprocess.run([str(current),'serve',str(config)],capture_output=True,timeout=10)
    assert failure.returncode==1 and failure.stderr.strip()==b'minimalmonitor: incompatible_schema'
    with socket.socket() as s:assert s.connect_ex(('127.0.0.1',port))!=0
    subprocess.run([str(new),'restore',str(config)],check=True,timeout=40)
    p=launch();stop(p)
    with sqlite3.connect(w/'state/monitor.db') as db:
        assert db.execute('SELECT revision FROM settings').fetchone()[0]==7
        assert db.execute('SELECT count(*) FROM sessions').fetchone()[0]==0
    assert (w/'state/owner.lock').stat().st_ino==inode
    print(json.dumps({'passed':True,'schema':4,'previous_sha256':hashlib.file_digest(old.open('rb'),'sha256').hexdigest(),
      'current_sha256':hashlib.file_digest(new.open('rb'),'sha256').hexdigest(),'seconds':round(time.monotonic()-started,3),
      'checks':['previous release startup','new release readiness','same-schema binary rollback preserves revision 9','unsupported schema refuses readiness/listen','matching snapshot restore with explicit revision 9 to 7 loss','previous binary readiness after restore; lock inode preserved'],
      'limit':'controlled small schema-4 fixture; no production switch or schema downgrade'},indent=2))
finally:
    for p in children:
        if p.poll() is None:p.kill();p.communicate(timeout=5)
