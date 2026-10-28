"""Check affected local links only; never traverse excluded owner folders."""
from pathlib import Path
import re,urllib.parse
files=['README.md','deploy/README.md','validation/wp06/README.md','plan/README.md','plan/decisions.md','plan/agents/work-packages.md','plan/agents/reports/WP-06.md','plan/operations/deployment.md','plan/operations/security.md','plan/operations/production-environment.md','plan/validation/acceptance.md']
links=0
for name in files:
    path=Path(name)
    for target in re.findall(r'\[[^\]]*\]\(([^\s)]+)\)',path.read_text(encoding='utf-8')):
        if target.startswith(('https://','http://','#')):continue
        part=urllib.parse.unquote(target.split('#',1)[0]).strip('<>')
        assert 'prompts' not in Path(part).parts
        if part:assert (path.parent/part).exists(),f'{name}: {target}'
        links+=1
print(f'Validated {links} local links in {len(files)} affected documents.')
