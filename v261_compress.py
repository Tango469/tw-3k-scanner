from pathlib import Path
import gzip, shutil, hashlib
p=Path('docs/v256a_event_trends.csv'); q=p.with_suffix('.csv.gz'); tmp=q.with_suffix('.tmp')
def digest(f):
    h=hashlib.sha256()
    for b in iter(lambda:f.read(1024*1024),b''): h.update(b)
    return h.digest()
if p.exists():
    with p.open('rb') as a,gzip.open(tmp,'wb') as b: shutil.copyfileobj(a,b)
    with p.open('rb') as a,gzip.open(tmp,'rb') as b:
        if digest(a)!=digest(b): raise RuntimeError('compression verification failed')
    tmp.replace(q); p.unlink(); print('HF2 compressed:',q,q.stat().st_size)
