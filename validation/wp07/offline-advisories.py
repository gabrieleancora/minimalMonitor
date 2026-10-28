"""Compare local Cargo.lock against a public ecosystem dump, entirely offline.

No networking. Unsupported affected-range shapes make the result incomplete.
OSV SEMVER intervals use inclusive introduced, exclusive fixed/limit and
inclusive last_affected. Build metadata does not affect precedence.
"""
import argparse
import datetime
import hashlib
import json
from pathlib import Path
import re
import sys
import tomllib
import unittest
import zipfile

def version(value):
    match = re.fullmatch(r'(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?', value)
    if not match:
        raise ValueError('unsupported semantic version: ' + value)
    prerelease = match[4]
    return tuple(int(match[i]) for i in (1, 2, 3)), prerelease

def compare(left, right):
    a, ap = version(left)
    b, bp = version(right)
    if a != b:
        return (a > b)-(a < b)
    if ap is None or bp is None:
        return (ap is None)-(bp is None)
    for x, y in zip(ap.split('.'), bp.split('.')):
        if x == y:
            continue
        if x.isdigit() and y.isdigit():
            return (int(x) > int(y))-(int(x) < int(y))
        if x.isdigit() != y.isdigit():
            return -1 if x.isdigit() else 1
        return (x > y)-(x < y)
    return (len(ap.split('.')) > len(bp.split('.')))-(len(ap.split('.')) < len(bp.split('.')))

def affected(value, events):
    lower = None
    any_interval = False
    for event in events:
        if len(event) != 1:
            raise ValueError('invalid event shape')
        key, bound = next(iter(event.items()))
        if key == 'introduced':
            if lower is not None:
                raise ValueError('unclosed interval')
            lower = bound
        elif key in ('fixed', 'limit', 'last_affected'):
            if lower is None:
                raise ValueError('missing introduced')
            lower_ok = lower == '0' or compare(value, lower) >= 0
            upper = compare(value, bound)
            any_interval |= lower_ok and (upper <= 0 if key == 'last_affected' else upper < 0)
            lower = None
        else:
            raise ValueError('unsupported event kind: ' + key)
    return any_interval or (lower is not None and (lower == '0' or compare(value, lower) >= 0))

class SemverTests(unittest.TestCase):
    def test_intervals_and_boundaries(self):
        events = [{'introduced': '0'}, {'fixed': '1.2.3'}, {'introduced': '2.0.0'}, {'last_affected': '2.1.0'}]
        for v, expected in [('0.0.0', True), ('1.2.2', True), ('1.2.3', False), ('1.9.9', False),
                            ('2.0.0', True), ('2.1.0', True), ('2.1.1', False)]:
            self.assertEqual(affected(v, events), expected)
        self.assertTrue(affected('9.0.0', [{'introduced': '2.0.0'}]))
        self.assertFalse(affected('1.0.0', [{'introduced': '0'}, {'limit': '1.0.0'}]))
    def test_prerelease_and_build(self):
        ordered = ['1.0.0-alpha', '1.0.0-alpha.1', '1.0.0-alpha.beta', '1.0.0-beta',
                   '1.0.0-beta.2', '1.0.0-beta.11', '1.0.0-rc.1', '1.0.0', '1.0.1']
        for a, b in zip(ordered, ordered[1:]):
            self.assertLess(compare(a, b), 0)
        self.assertEqual(compare('1.0.0+build.1', '1.0.0+build.2'), 0)
        self.assertEqual(compare('1.0.0', '1.0.0'), 0)
    def test_fail_closed(self):
        with self.assertRaises(ValueError):
            affected('1.0.0', [{'fixed': '2.0.0'}])
        with self.assertRaises(ValueError):
            compare('not-semver', '1.0.0')

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('archive', type=Path)
    parser.add_argument('--output', type=Path, default=Path('validation/wp07/evidence/dependencies'))
    args = parser.parse_args()
    archive, out = args.archive, args.output
    out.mkdir(parents=True, exist_ok=True)
    packages = [p for p in tomllib.loads(Path('Cargo.lock').read_text())['package']
                if p.get('source', '').startswith('registry+')]
    by_name = {}
    for package in packages:
        version(package['version'])
        by_name.setdefault(package['name'], set()).add(package['version'])
    findings, unresolved = [], []
    related = records = 0
    with zipfile.ZipFile(archive) as data:
        assert len(data.infolist()) <= 50000
        assert sum(i.file_size for i in data.infolist()) <= 128*1024*1024
        for item in data.infolist():
            assert item.file_size <= 1024*1024
            record = json.loads(data.read(item))
            records += 1
            if record.get('withdrawn'):
                continue
            for entry in record.get('affected', []):
                package = entry.get('package', {})
                if package.get('ecosystem') != 'crates.io' or package.get('name') not in by_name:
                    continue
                related += 1
                for locked in by_name[package['name']]:
                    hit = locked in entry.get('versions', [])
                    try:
                        if not entry.get('ranges') and not entry.get('versions'):
                            raise ValueError('no affected versions or ranges')
                        for interval in entry.get('ranges', []):
                            if interval['type'] != 'SEMVER':
                                raise ValueError('unsupported range type')
                            hit |= affected(locked, interval['events'])
                    except (ValueError, KeyError) as error:
                        unresolved.append({'id': record['id'], 'name': package['name'], 'version': locked, 'reason': str(error)})
                    if hit:
                        findings.append({'id': record['id'], 'name': package['name'], 'version': locked,
                            'summary': record.get('summary'), 'aliases': record.get('aliases', []),
                            'references': record.get('references', []), 'database_specific': record.get('database_specific')})
    summary = {'checked_at_utc': datetime.datetime.now(datetime.UTC).isoformat(),
        'method': 'complete public crates.io dump, local lockfile comparison; no repository metadata sent',
        'archive_sha256': hashlib.file_digest(archive.open('rb'), 'sha256').hexdigest(),
        'archive_bytes': archive.stat().st_size, 'records': records, 'packages': len(packages),
        'related_active_package_records': related, 'completed': not unresolved,
        'findings': findings, 'unresolved': unresolved,
        'limits': 'known Cargo version advisories in this snapshot only; not unknown bugs, native distribution CVEs or a full independent audit'}
    (out / 'offline-summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(json.dumps(summary, indent=2))
    return int(bool(findings or unresolved))

if __name__ == '__main__':
    if '--test' in sys.argv:
        unittest.main(argv=[sys.argv[0]])
    else:
        raise SystemExit(main())
