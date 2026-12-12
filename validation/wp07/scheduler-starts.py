"""Match disposable scheduler instrumentation to persisted observation slots."""
from collections import Counter
import json
import math
from pathlib import Path
import sqlite3
import sys

evidence = Path(sys.argv[1]).resolve(strict=True)
result = json.loads((evidence / 'result.json').read_text())
assert result['completed'] and not result['release_qualified']
state = Path(result['working_directory']) / 'state/monitor.db'
starts = []
for line in (evidence / 'scheduler-starts.log').read_text().splitlines():
    if line.startswith('WP07_SCHED_START,'):
        _, ident, due, started = line.split(',')
        starts.append((int(ident), int(due), int(started)))
assert starts and len(starts) <= 10000
with sqlite3.connect(f'file:{state}?mode=ro', uri=True) as db:
    matched = []
    outcomes = Counter()
    for ident, due, started in starts:
        row = db.execute('SELECT outcome FROM probe_results WHERE monitor_id=? AND scheduled_slot_ms=?',
                         (ident, due)).fetchone()
        if row:
            assert started >= due - 2000, 'clock readings diverged beyond scheduler jump tolerance'
            matched.append(max(0, started - due))
            outcomes[row[0]] += 1
assert len(matched) == len(starts), 'every instrumented start must have a persisted matching slot'
assert len(matched) >= 15
values = sorted(matched)
summary = {'samples': len(values), 'p99_start_delay_ms': values[math.ceil(.99 * len(values)) - 1],
           'max_start_delay_ms': max(values), 'min_start_delay_ms': min(values),
           'outcomes': dict(outcomes), 'instrumented_binary_sha256': result['binary_sha256'],
           'method': 'timestamp at scheduler task entry before probe run; joined to persisted scheduled slots',
           'limitations': ['test-only instrumented binary; logging may perturb timing',
                           'empirical short baseline sample, not a sustained production percentile']}
(evidence / 'scheduler-start-summary.json').write_text(json.dumps(summary, indent=2) + '\n')
print(json.dumps(summary, indent=2))
