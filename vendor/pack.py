"""Pack the source subset staged by experiments/silverhamu/run.ps1."""
import gzip, hashlib, io, sys, tarfile
from pathlib import Path

root = Path(sys.argv[1])
files = {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob('*')
         if p.is_file() and p.relative_to(root).parts[0] in ('Cargo.toml','Cargo.lock','src','dotnet','clients')}
manifest = ''.join(k+' '+hashlib.sha256(v).hexdigest()+'\n' for k,v in sorted(files.items()))
if hashlib.sha256(manifest.encode()).hexdigest() != '557432cf089d6d3d9f539cc19e0b0fa008478d12be6bad8bd677a244c27d9e6b':
    sys.exit("Source differs from the tested snapshot")
out = Path(__file__).with_name('silverhamu.tar.gz')
with gzip.GzipFile(filename='', fileobj=out.open('wb'), mode='wb', mtime=0) as stream:
    with tarfile.open(fileobj=stream, mode='w') as tar:
        for name, data in sorted(files.items()):
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            tar.addfile(entry, io.BytesIO(data))
print(hashlib.sha256(out.read_bytes()).hexdigest())
