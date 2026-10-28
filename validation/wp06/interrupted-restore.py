"""WP06-R1 real CLI resume rehearsal of the documented three artifact layouts.
Native Rust unit tests separately interrupt the actual restore at each durable
boundary. These fixtures model their on-disk output, including legacy markers.
"""
from contextlib import closing
import hashlib,http.client,json,os,pathlib,shutil,socket,sqlite3,subprocess,sys,tempfile,time
binary=pathlib.Path(sys.argv[1]).resolve();root=pathlib.Path.cwd()
work=pathlib.Path(tempfile.mkdtemp(prefix='wp06-r1-',dir=root/'target'));results=[]
suffixes=['','-wal','-shm','-journal']
def digest(p):return hashlib.file_digest(p.open('rb'),'sha256').digest()
def run(config,op,ok=True):
    p=subprocess.run([str(binary),op,str(config)],capture_output=True,timeout=45)
    assert (p.returncode==0)==ok,(op,p.returncode,p.stderr)
    return p

def launch(config,port):
    p=subprocess.Popen([str(binary),'serve',str(config)],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    try:
        for _ in range(100):
            assert p.poll() is None
            try:
                c=http.client.HTTPConnection('127.0.0.1',port,timeout=1);c.request('GET','/health/ready');r=c.getresponse();r.read();c.close()
                if r.status==200:return p
            except OSError:pass
            time.sleep(.05)
        raise AssertionError('readiness deadline')
    except BaseException:p.kill();p.communicate(timeout=5);raise

def stop(p):
    p.kill() if os.name=='nt' else p.terminate();p.communicate(timeout=15)
    if os.name!='nt':assert p.returncode==0

base=work/'base';base.mkdir()
with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
config=base/'config.toml';config.write_text(f'mode="development"\nlisten="127.0.0.1:{port}"\nstate_dir="state"\npublic_origin="http://localhost:{port}"\n')
p=launch(config,port)
assert run(config,'restore-resume',False).stderr.strip()==b'minimalmonitor: state_already_owned'
stop(p)
state=base/'state';now=int(time.time()*1000)
with closing(sqlite3.connect(state/'monitor.db')) as db,db:
    db.execute("INSERT INTO admin VALUES(1,'fixture','unused-fixture-hash',1,0,0)")
    db.execute('INSERT INTO sessions VALUES(?,1,?,0,0,9999999999999)',(bytes(32),bytes(32)))
    db.execute('UPDATE settings SET revision=8')
    db.execute('UPDATE telegram_state SET cooldown_until_ms=9999999999999')
    db.execute("INSERT INTO notification_outbox(event_identity,kind,destination_revision,payload,state,attempts,next_attempt_at_ms,created_at_ms,expires_at_ms,message_id,terminal_at_ms) VALUES('retained-receipt','test',1,'{}','delivered',1,?,?,?,?,?)",(now,now,now+3600000,42,now))
run(config,'backup');snapshot_hash=digest(state/'recovery.db')
# Use a separately revoked standalone candidate, matching native preparation.
stage=base/'ready.db';shutil.copyfile(state/'recovery.db',stage);os.chmod(stage,0o600)
with closing(sqlite3.connect(stage)) as db,db:db.execute('DELETE FROM sessions')
ready_hash=digest(stage)

def fixture(name,phase,legacy=False):
    case=work/name;case.mkdir();(case/'state').mkdir(mode=0o700)
    conf=case/'config.toml';shutil.copyfile(config,conf);current=case/'state'
    shutil.copyfile(state/'recovery.db',current/'recovery.db');os.chmod(current/'recovery.db',0o600)
    (current/'owner.lock').write_bytes(b'');os.chmod(current/'owner.lock',0o600)
    shutil.copyfile(stage,current/'restore.tmp');os.chmod(current/'restore.tmp',0o600)
    for suffix in suffixes:
        f=current/('monitor.db'+suffix);f.write_bytes(('original'+suffix).encode());os.chmod(f,0o600)
    (current/'restore-in-progress').write_bytes(b'' if legacy else ready_hash);os.chmod(current/'restore-in-progress',0o600)
    for suffix in suffixes[:phase]:os.rename(current/('monitor.db'+suffix),current/('damaged.db'+suffix))
    if phase==4:os.rename(current/'restore.tmp',current/'monitor.db')
    return conf,current

started=time.monotonic()
for phase,label in [(0,'before-original-renames'),(2,'after-main-and-WAL-renames'),(4,'new-main-installed')]:
    for legacy in [False,True]:
        conf,current=fixture(label+('-legacy' if legacy else ''),phase,legacy)
        inode=(current/'owner.lock').stat().st_ino
        assert run(conf,'serve',False).stderr.strip()==b'minimalmonitor: conflict'
        assert run(conf,'restore',False).stderr.strip()==b'minimalmonitor: conflict'
        run(conf,'restore-resume')
        assert not (current/'restore-in-progress').exists() and not (current/'restore.tmp').exists()
        assert (current/'owner.lock').stat().st_ino==inode
        assert digest(current/'recovery.db')==snapshot_hash
        for suffix in suffixes:assert (current/('damaged.db'+suffix)).read_bytes()==('original'+suffix).encode()
        with closing(sqlite3.connect(current/'monitor.db')) as db:
            assert db.execute('PRAGMA integrity_check').fetchone()==('ok',)
            assert db.execute('SELECT count(*) FROM sessions').fetchone()==(0,)
            assert db.execute('SELECT cooldown_until_ms FROM telegram_state').fetchone()==(9999999999999,)
            assert db.execute("SELECT message_id FROM notification_outbox WHERE event_identity='retained-receipt'").fetchone()==(42,)
        run(conf,'restore-resume',False) # no marker: no implicit new restore
        p=launch(conf,port);stop(p)
        assert sum(f.stat().st_size for f in current.iterdir() if f.is_file())<2048*1024*1024
        results.append(label+(' (legacy empty marker)' if legacy else ' (fingerprinted marker)'))
# Admission/ambiguity failures must preserve the marker and all original bytes.
for failure in ['sessions','fingerprint','duplicate-original','disk-budget']:
    conf,current=fixture('refuse-'+failure,0)
    if failure=='sessions':shutil.copyfile(state/'recovery.db',current/'restore.tmp')
    elif failure=='fingerprint':(current/'restore-in-progress').write_bytes(b'x'*32)
    elif failure=='duplicate-original':(current/'damaged.db').write_bytes(b'preserved other main');os.chmod(current/'damaged.db',0o600)
    else:
        # Conservative apparent-byte accounting crosses the reserve bound without
        # allocating 2 GiB. 601 links to one 1 MiB fixture stay below entry limits.
        padding=current/'padding';padding.write_bytes(bytes(1024*1024))
        for i in range(600):os.link(padding,current/f'padding-{i}')
    before={f.name:digest(f) for f in current.iterdir() if f.is_file() and not f.name.startswith('padding')}
    response=run(conf,'restore-resume',False)
    if failure=='disk-budget':assert response.stderr.strip()==b'minimalmonitor: disk_pressure'
    assert all(digest(current/name)==value for name,value in before.items())
    assert run(conf,'serve',False).stderr.strip()==b'minimalmonitor: conflict'
    results.append('refused '+failure+' without retiring marker or changing originals')
print(json.dumps({'passed':True,'platform':sys.platform,'seconds':round(time.monotonic()-started,3),'checks':results,'scope':'controlled small files; disk bound simulated by conservative hardlink accounting, no production/NAS access'},indent=2))
