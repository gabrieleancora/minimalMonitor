"""Check only the changed documentation and its local targets; no tree crawl."""
from pathlib import Path
import re
from urllib.parse import unquote

files = ['plan/README.md', 'plan/requirements.md', 'plan/decisions.md',
         'plan/agents/work-packages.md', 'plan/validation/acceptance.md',
         'plan/agents/reports/WP-07.md', 'validation/wp07/README.md',
         'tests/fixtures/tls-distrust/README.md']
count = 0
for name in files:
    p = Path(name)
    for url in re.findall(r'\[[^\]]*\]\(([^\s)]+)\)', p.read_text(encoding='utf-8')):
        if url.startswith(('http://', 'https://', '#')):
            continue
        target = unquote(url.split('#', 1)[0]).strip('<>')
        assert 'prompts' not in Path(target).parts
        assert not target or (p.parent / target).exists(), (name, url)
        count += 1
print(f'Checked {count} local links in {len(files)} changed documents')
