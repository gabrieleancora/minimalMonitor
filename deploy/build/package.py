"""Create an explicit allowlist release bundle; run inside Debian 12 builder."""
import hashlib, json, os, pathlib, platform, re, shutil, subprocess, sys, tarfile, tomllib
root = pathlib.Path.cwd()
binary = pathlib.Path(sys.argv[1]).resolve()
assert platform.system() == "Linux" and platform.machine() == "x86_64"
assert 'VERSION_ID="12"' in pathlib.Path('/etc/os-release').read_text()
assert subprocess.check_output(['getconf','GNU_LIBC_VERSION'], text=True).strip() == 'glibc 2.36'
version = tomllib.loads((root/'Cargo.toml').read_text())['package']['version']
out = root/os.environ.get('WP06_PACKAGE_ROOT','target/wp06-package')/f'minimalmonitor-{version}'
out.mkdir(parents=True, exist_ok=False)
shutil.copy2(binary, out/'minimalmonitor')
files = [pathlib.Path('README.md'), pathlib.Path('Cargo.lock')]
files += sorted(p for p in pathlib.Path('deploy').rglob('*') if p.is_file() and '__pycache__' not in p.parts)
for path in files:
    dest = out/path
    dest.parent.mkdir(parents=True,exist_ok=True)
    shutil.copy2(path, dest)
metadata = json.loads(subprocess.check_output(['cargo','metadata','--locked','--format-version','1'],text=True))
(out/'DEPENDENCIES.json').write_text(json.dumps([{'name':p['name'],'version':p['version'],'license':p['license'],'source':p['source']} for p in metadata['packages']],indent=2)+'\n')
info = {'version':version, 'rustc':subprocess.check_output(['rustc','-Vv'],text=True),
        'runtime':subprocess.check_output([str(binary),'--version'],text=True).strip(),
        'source_revision':os.environ.get('WP06_SOURCE_REVISION','UNRECORDED'), 'glibc':'2.36', 'target':'x86_64-unknown-linux-gnu', 'builder_image':os.environ.get('WP06_BUILDER_IMAGE','UNRECORDED'),
        'lockfile_sha256':hashlib.sha256((root/'Cargo.lock').read_bytes()).hexdigest(),
        'dynamic_requirements':subprocess.check_output(['readelf','--version-info',str(binary)],text=True)}
glibc_versions=[tuple(map(int,v.split('.'))) for v in re.findall(r'Name: GLIBC_(\d+\.\d+(?:\.\d+)?)',info['dynamic_requirements'])]
assert glibc_versions and max(glibc_versions)<=(2,36)
info['maximum_required_glibc']='.'.join(map(str,max(glibc_versions)))
source_manifest={}
for folder in ['src','migrations','assets','deploy']:
    for path in sorted((root/folder).rglob('*')):
        if path.is_file() and '__pycache__' not in path.parts:source_manifest[path.relative_to(root).as_posix()]=hashlib.file_digest(path.open('rb'),'sha256').hexdigest()
for name in ['Cargo.toml','Cargo.lock','rust-toolchain.toml']:
    source_manifest[name]=hashlib.file_digest((root/name).open('rb'),'sha256').hexdigest()
(out/'SOURCE.json').write_text(json.dumps(source_manifest,indent=2)+'\n')
missing=[]
for package in metadata['packages']:
    if package['source'] is None:continue
    parent=pathlib.Path(package['manifest_path']).parent
    notices=[p for p in parent.iterdir() if p.is_file() and p.name.upper().startswith(('LICENSE','COPYING','NOTICE'))]
    if not notices:missing.append(package['name']+' '+package['version'])
    for path in notices:
        dest=out/'licenses'/(package['name']+'-'+package['version'])/path.name
        dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(path,dest)
info['dependencies_without_root_notice_files']=missing
(out/'BUILD.json').write_text(json.dumps(info,indent=2)+'\n')
lines=[]
for path in sorted(out.rglob('*')):
    if path.is_file():
        lines.append(hashlib.file_digest(path.open('rb'),'sha256').hexdigest()+'  '+path.relative_to(out).as_posix())
(out/'SHA256SUMS').write_text('\n'.join(lines)+'\n')
archive = out.parent/(out.name+'.tar.gz')
def root_owned(info):
    info.uid=info.gid=0;info.uname=info.gname='root'
    info.mode &= ~0o022
    return info
with tarfile.open(archive,'w:gz') as tar:
    tar.add(out,arcname=out.name,filter=root_owned)
print(json.dumps({'archive':str(archive),'bytes':archive.stat().st_size,'sha256':hashlib.file_digest(archive.open('rb'),'sha256').hexdigest()}))
