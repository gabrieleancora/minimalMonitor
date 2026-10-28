"""Inspect only the stopped disposable systemd test fixture, with its owner lock."""
import fcntl,json,pathlib,sqlite3,subprocess,time
root=pathlib.Path('/var/lib/minimalmonitor')
assert subprocess.run(['systemctl','is-active','--quiet','minimalmonitor.service']).returncode!=0
with (root/'owner.lock').open('r+') as lock:
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    db=sqlite3.connect(root/'monitor.db')
    rows=db.execute('SELECT m.kind,s.status,count(*) FROM monitor_state s JOIN monitors m ON m.id=s.monitor_id GROUP BY m.kind,s.status').fetchall()
    assert sorted(rows)==[('http','up',5),('ping','up',5),('tcp','up',5)],rows
    outcomes=db.execute('SELECT outcome,count(*) FROM probe_results GROUP BY outcome').fetchall()
    assert sum(n for outcome,n in outcomes if outcome=='success')>=15
    db.close()
print(json.dumps({'final_monitor_groups':rows,'probe_outcomes':outcomes,'passed':True},indent=2))
# The backup wrapper is run against this container's installed lab service only.
subprocess.run(['systemctl','start','minimalmonitor.service'],check=True)
started=time.monotonic()
try:
    subprocess.run(['bash','/work/deploy/backup/backup.sh'],check=True,timeout=40)
    assert subprocess.run(['systemctl','is-active','--quiet','minimalmonitor.service']).returncode==0
    print(json.dumps({'backup_wrapper_restarted_active_service':True,'seconds':round(time.monotonic()-started,3)}))
finally:subprocess.run(['systemctl','stop','minimalmonitor.service'],check=True)
