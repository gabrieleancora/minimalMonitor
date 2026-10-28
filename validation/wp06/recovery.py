from contextlib import closing
"""Real CLI recovery rehearsal. Controlled fixtures; never external targets/secrets."""
import hashlib, http.client, json, os, pathlib, socket, sqlite3, subprocess, sys, tempfile, time
binary=pathlib.Path(sys.argv[1]).resolve()
root=pathlib.Path.cwd(); (root/'target').mkdir(exist_ok=True)
work=pathlib.Path(tempfile.mkdtemp(prefix='wp06-recovery-',dir=root/'target'))
with socket.socket() as s:
    s.bind(('127.0.0.1',0)); port=s.getsockname()[1]
config=work/'config.toml'
config.write_text(f'mode="development"\nlisten="127.0.0.1:{port}"\nstate_dir="state"\npublic_origin="http://localhost:{port}"\n')
state=work/'state'; children=[]; passed=[]
def command(name, ok=True):
    p=subprocess.run([str(binary),name,str(config)],capture_output=True,timeout=40)
    assert (p.returncode==0)==ok,(name,p.returncode,p.stderr)
    return p

def launch():
    p=subprocess.Popen([str(binary),'serve',str(config)],stdout=subprocess.PIPE,stderr=subprocess.PIPE); children.append(p)
    end=time.monotonic()+10
    while time.monotonic()<end:
        assert p.poll() is None,p.communicate()
        try:
            c=http.client.HTTPConnection('127.0.0.1',port,timeout=1); c.request('GET','/health/ready')
            r=c.getresponse(); r.read(); c.close()
            if r.status==200:return p
        except OSError: pass
        time.sleep(.05)
    raise AssertionError('readiness timeout')
def stop(p):
    if os.name=='nt':p.kill()
    else:p.terminate()
    p.communicate(timeout=15)
    if os.name!='nt':assert p.returncode==0

def digest(path):return hashlib.file_digest(path.open('rb'),'sha256').hexdigest()
started=time.monotonic()
try:
    p=launch(); inode=(state/'owner.lock').stat().st_ino
    for op in ['backup','restore']:
        assert command(op,False).stderr.strip()==b'minimalmonitor: state_already_owned'
    passed.append('both commands refuse active scheduler ownership')
    stop(p)
    with closing(sqlite3.connect(state/'monitor.db')) as db, db:
        db.execute("INSERT INTO admin VALUES(1,'fixture','hash-is-never-used',1,0,0)")
        db.execute("INSERT INTO sessions VALUES(?,1,?,0,0,9999999999999)",(bytes(32),bytes(32)))
        db.execute('UPDATE settings SET revision=7')
        db.execute('UPDATE telegram_state SET cooldown_until_ms=9999999999999')
    # Leave committed pages in WAL, without a clean close of this writer.
    code='import sqlite3,os,sys; c=sqlite3.connect(sys.argv[1]); c.execute("PRAGMA journal_mode=WAL"); c.execute("UPDATE settings SET revision=8"); c.commit(); os._exit(0)'
    subprocess.run([sys.executable,'-c',code,str(state/'monitor.db')],check=True,timeout=5)
    command('backup'); snapshot=state/'recovery.db'; saved=digest(snapshot)
    with closing(sqlite3.connect(snapshot)) as db, db:
        assert db.execute('SELECT revision FROM settings').fetchone()[0]==8
        assert db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
    passed.append('incremental SQLite backup includes committed crash WAL')
    command('backup',False); assert digest(snapshot)==saved
    passed.append('completed snapshot cannot be overwritten')
    with closing(sqlite3.connect(state/'monitor.db')) as db, db:db.execute('UPDATE settings SET revision=9')
    # Corrupt active main database. Restore must not need it to be readable.
    (state/'monitor.db').write_bytes(b'damaged database fixture')
    command('restore')
    assert (state/'owner.lock').stat().st_ino==inode
    assert (state/'damaged.db').read_bytes()==b'damaged database fixture'
    assert digest(snapshot)==saved
    with closing(sqlite3.connect(state/'monitor.db')) as db, db:
        assert db.execute('SELECT revision FROM settings').fetchone()[0]==8
        assert db.execute('SELECT count(*) FROM sessions').fetchone()[0]==0
        assert db.execute('SELECT cooldown_until_ms FROM telegram_state').fetchone()[0]==9999999999999
    passed.append('restore damaged main, preserve original/lock/snapshot/cooldown, revoke sessions')
    p=launch(); stop(p); command('restore',False)
    passed.append('recovered service readiness and graceful Linux shutdown; refuse damaged-file overwrite')
    (state/'restore-in-progress').write_bytes(b''); os.chmod(state/'restore-in-progress',0o600)
    assert command('serve',False).stderr.strip()==b'minimalmonitor: conflict'
    (state/'restore-in-progress').unlink()
    passed.append('interrupted restore marker blocks normal startup')
    # Validate foreign/newer snapshot rejection before changing active DB.
    (state/'damaged.db').unlink()
    with closing(sqlite3.connect(snapshot)) as db, db:db.execute('PRAGMA user_version=999')
    before=digest(state/'monitor.db'); command('restore',False)
    assert digest(state/'monitor.db')==before
    assert not (state/'restore-in-progress').exists()
    passed.append('incompatible snapshot fails before modifying current database')
    if os.name!='nt':
        snapshot.unlink(); snapshot.symlink_to(state/'monitor.db'); command('restore',False)
        assert digest(state/'monitor.db')==before
        passed.append('symlink snapshot rejected')
    print(json.dumps({'platform':sys.platform,'checks':passed,'passed':True,'seconds':round(time.monotonic()-started,3)},indent=2))
finally:
    for p in children:
        if p.poll() is None:p.kill();p.communicate(timeout=5)
