"""NAS-side bounded restricted-SSH pull; no server shell or database process.
Requires a trusted expected SHA256 obtained from the completed backup operation.
"""
import argparse,hashlib,os,pathlib,re,selectors,sqlite3,subprocess,tempfile,time,urllib.parse
p=argparse.ArgumentParser();p.add_argument('--host',required=True);p.add_argument('--identity',required=True);p.add_argument('--known-hosts',required=True);p.add_argument('--sha256',required=True);p.add_argument('destination',type=pathlib.Path);a=p.parse_args()
if not re.fullmatch(r'[a-zA-Z0-9_.@-]+',a.host) or a.host.startswith('-'):raise ValueError('invalid SSH alias')
if not re.fullmatch('[0-9a-f]{64}',a.sha256):raise ValueError('invalid checksum')
if a.destination.parent.is_symlink():raise ValueError('symlink destination directory')
parent=a.destination.parent.resolve(strict=True)
if parent.stat().st_mode & 0o077:raise ValueError('destination directory must be private')
if a.destination.exists() or a.destination.is_symlink():raise ValueError('destination already exists')
fd,name=tempfile.mkstemp(prefix='.minimalmonitor-pull-',dir=parent);stage=pathlib.Path(name);child=None
try:
    child=subprocess.Popen(['ssh','-T','-i',a.identity,'-o',f'UserKnownHostsFile={a.known_hosts}','-o','StrictHostKeyChecking=yes','-o','BatchMode=yes','-o','ConnectTimeout=10',a.host],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
    selector=selectors.DefaultSelector();selector.register(child.stdout,selectors.EVENT_READ)
    deadline=time.monotonic()+60;size=0;digest=hashlib.sha256()
    with os.fdopen(fd,'wb') as output:
        while True:
            if time.monotonic()>=deadline:raise TimeoutError('pull deadline')
            if not selector.select(min(1,max(0,deadline-time.monotonic()))):continue
            data=os.read(child.stdout.fileno(),65536)
            if not data:break
            size+=len(data)
            if size>512*1024*1024:raise ValueError('snapshot exceeds bound')
            digest.update(data);output.write(data)
        if child.wait(timeout=max(.01,deadline-time.monotonic()))!=0:raise ValueError('SSH transfer failed')
        output.flush();os.fsync(output.fileno())
    if digest.hexdigest()!=a.sha256:raise ValueError('checksum mismatch')
    db=sqlite3.connect(stage.as_uri()+'?mode=ro&immutable=1',uri=True)
    check_deadline=time.monotonic()+30;db.set_progress_handler(lambda: int(time.monotonic()>check_deadline),1000)
    try:
        if db.execute('PRAGMA quick_check(1)').fetchone()!=('ok',):raise ValueError('integrity')
        if db.execute('PRAGMA application_id').fetchone()!=(0x4d4d4f4e,):raise ValueError('application identity')
        if db.execute('PRAGMA user_version').fetchone()!=(4,):raise ValueError('schema')
        if db.execute('PRAGMA foreign_key_check').fetchone() is not None:raise ValueError('foreign keys')
    finally:db.close()
    # Atomic no-overwrite publication in the same NAS directory.
    os.link(stage,a.destination);stage.unlink()
    descriptor=os.open(parent,os.O_RDONLY)
    try:os.fsync(descriptor)
    finally:os.close(descriptor)
    print(f'Verified snapshot published: {size} bytes')
finally:
    if child is not None and child.poll() is None:child.kill();child.wait(timeout=5)
    if stage.exists():stage.unlink()
