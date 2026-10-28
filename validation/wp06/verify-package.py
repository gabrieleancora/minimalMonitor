"""Verify a review bundle without extraction, execution or network access."""
import hashlib,json,pathlib,sys,tarfile
archive=pathlib.Path(sys.argv[1]);actual=hashlib.file_digest(archive.open('rb'),'sha256').hexdigest()
if len(sys.argv)>2:assert actual==sys.argv[2],'archive checksum mismatch'
with tarfile.open(archive) as t:
    members=t.getmembers();prefix=members[0].name
    assert all(x.uid==0 and x.gid==0 and not x.mode&0o022 for x in members)
    for member in members:
        parts=pathlib.PurePosixPath(member.name).parts
        assert parts[0]==prefix and '..' not in parts and not member.name.startswith('/')
        assert not set(parts)&{'.ssh','prompts','.cargo','__pycache__'}
        assert member.isfile() or member.isdir()
    manifest=t.extractfile(prefix+'/SHA256SUMS').read().decode()
    for line in manifest.splitlines():
        expected,name=line.split('  ',1)
        assert hashlib.sha256(t.extractfile(prefix+'/'+name).read()).hexdigest()==expected,name
    source=json.load(t.extractfile(prefix+'/SOURCE.json'))
    for name,expected in source.items():
        data=pathlib.Path(name).read_bytes().replace(b'\r\n',b'\n')
        assert hashlib.sha256(data).hexdigest()==expected,name
    info=json.load(t.extractfile(prefix+'/BUILD.json'))
print(json.dumps({'passed':True,'archive_sha256':actual,'bytes':archive.stat().st_size,'entries':len(members),'verified_source_files':len(source),'maximum_required_glibc':info['maximum_required_glibc']},indent=2))
