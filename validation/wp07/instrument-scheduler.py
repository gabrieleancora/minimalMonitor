"""Instrument only a disposable source copy for direct scheduler-start timing."""
import hashlib
import json
from pathlib import Path

root = Path.cwd().resolve()
assert str(root).startswith('/home/gabriele/rust-develop/minimalMonitor/validation/wp07/run-instrumented-')
scheduler = root / 'src/scheduler.rs'
measure = root / 'validation/wp07/measure-linux.py'
source = scheduler.read_text()
old = '                        let result=runner.run(&monitor.config,permit).await;'
new = ('                        let started=clock.read().map(|(wall,_)|wall).unwrap_or(slot);\n'
       '                        eprintln!("WP07_SCHED_START,{id},{slot},{started}");\n' + old)
assert source.count(old) == 1
metadata = {'original_scheduler_sha256': hashlib.sha256(source.encode()).hexdigest()}
scheduler.write_text(source.replace(old, new))
metadata['instrumented_scheduler_sha256'] = hashlib.sha256(scheduler.read_bytes()).hexdigest()
script = measure.read_text()
anchor = "    record('young incidents not truncated at 10000', end_db['incidents'] >= 10001)\n    stop()\n"
assert script.count(anchor) == 1
script = script.replace(anchor, anchor + "    shutil.copyfile(w / 'stderr.log', evidence / 'scheduler-starts.log')\n")
cleanup = "        server.server_close()\n    result.update("
assert script.count(cleanup) == 1
script = script.replace(cleanup, "        server.server_close()\n    for name in ('key.pem', 'ca-key.pem'):\n        (w / name).unlink(missing_ok=True)\n    result.update(")
measure.write_text(script)
metadata['scope'] = 'test-only start timestamp at scheduler task entry; not a deployable artifact'
(root / 'evidence').mkdir(exist_ok=True)
(root / 'evidence/instrumentation.json').write_text(json.dumps(metadata, indent=2) + '\n')
print(json.dumps(metadata, indent=2))
