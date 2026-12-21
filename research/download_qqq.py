import json,hashlib,subprocess,sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
root=Path(sys.argv[1]).resolve()
(root/'raw').mkdir(parents=True,exist_ok=True)
if not (root/'source_manifest.json').exists():
    (root/'source_manifest.json').write_text(Path(__file__).with_name('qqq_source_manifest.json').read_text())
pin='37f6c456fe1a4775c875673fb8ef907d5cd2fd66'
manifest=json.loads((root/'source_manifest.json').read_text())
def verify(p,f):
    if not p.exists() or p.stat().st_size!=f['size']:return False
    h=hashlib.sha1(f"blob {f['size']}\0".encode())
    with p.open('rb') as file:
        for block in iter(lambda:file.read(2**20),b''):h.update(block)
    return h.hexdigest()==f['sha']
def get(f):
    p=root/'raw'/f['name']
    if not verify(p,f):
        tmp=p.with_suffix('.part')
        subprocess.run(['curl','--silent','--show-error','-fL','--retry','3','--max-time','240',f'https://raw.githubusercontent.com/anahatsingh-ui/options-dataset-hist/{pin}/qqq/{f["name"]}','-o',str(tmp)],check=True)
        if not verify(tmp,f):raise RuntimeError(f'Git blob mismatch: {p}')
        tmp.replace(p)
    print(f"verified {f['name']} {f['size']/1e6:.1f} MB",flush=True)
with ThreadPoolExecutor(max_workers=8) as pool:list(pool.map(get,manifest))
