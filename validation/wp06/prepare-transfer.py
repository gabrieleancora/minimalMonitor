"""Explicit input roots only; no owner config, credentials, prompts or build cache."""
import hashlib, io, json, pathlib, tarfile
root=pathlib.Path.cwd()
files=[pathlib.Path(p) for p in ['Cargo.toml','Cargo.lock','rust-toolchain.toml','README.md']]
for folder in ['src','tests','migrations','assets','deploy','validation/wp06']:
    files+=sorted(p.relative_to(root) for p in (root/folder).rglob('*') if p.is_file() and not any(x in p.parts for x in ['evidence','results','__pycache__']) and p.suffix!='.tar' and p.name!='transfer-manifest.json')
files.append(pathlib.Path('validation/wp05/fixture.rs'))
manifest={}
with tarfile.open('validation/wp06/source.tar','w') as tar:
    for p in files:
        data=(root/p).read_bytes().replace(b'\r\n',b'\n'); manifest[p.as_posix()]=hashlib.sha256(data).hexdigest()
        info=tarfile.TarInfo(p.as_posix()); info.size=len(data);info.mode=0o644
        tar.addfile(info,io.BytesIO(data))
pathlib.Path('validation/wp06/transfer-manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
print(f'Packed {len(files)} allowlisted files')
