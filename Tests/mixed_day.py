"""Rehearse switching, offline delay, restart, loss and restore with synthetic files."""
from pathlib import Path
import os, tempfile, sys, shutil, hashlib
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_worker import DAY,T,L,PNG

with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)
    phone=root/'Phone'
    local=root/'Local'
    late=root/'Delayed'
    phone.mkdir()
    late.mkdir()
    def create(folder,name,content):
        p=folder/name
        p.write_bytes(content)
        os.utime(p,(T/1000,)*2)
    def stamp(t):return L.local(t).strftime(L.FORMAT)[:-3]
    for n in range(21):
        for kind,t in [('open',T+1000*n),('close',T+1000*(n+1))]:
            name=kind+'_'+stamp(t)+'.txt'
            body=f"应用{n%2}|{L.TITLE[kind]}|"+L.string_at(t)[:23].replace('T',' ')
            create(late if n%2 else phone,name,body.encode())
    for i in range(5):create(phone,'IMG_'+str(i)+'.png',PNG)
    for i in range(3):
        create(late,'voice_'+stamp(T+i)+'.m4a',(Path(__file__).resolve().parents[1]/'examples/Phone-synthetic-tone.m4a').read_bytes())
        create(late,'share_'+stamp(T+i)+'.txt',('https://example.org/'+str(i)).encode())
    with L.database(local) as db:
        assert L.ingest(db,local,phone)['added']==27
    for path in late.iterdir():path.rename(phone/path.name)
    def fingerprints():
        return {p.name:L.file_digest(p) for p in phone.iterdir()}
    original=fingerprints()
    for _ in range(5):
        with L.database(local) as db:
            L.ingest(db,local,phone,limit=6,automatic=True)
    with L.database(local) as db:
        assert L.ingest(db,local,phone,recheck=True)['added']==0
        report=L.report(db,local,DAY)
        assert report['counts']==dict(open=21,close=21,image=5,voice=3,share=3)
        assert report['unpaired']==0 and report['coverage']==21000
        assert len(L.receipts(db))==53
        image=next((local/'Objects').rglob('*.png'))
        image.unlink()
        assert L.audit(db,local,100)['faults']==1
        assert L.ingest(db,local,phone,recheck=True)['added']==0
        assert L.audit(db,local,100)['faults']==0
        snap=L.backup(db,local)
    fresh=root/'Recovered'
    assert L.restore(Path(snap['output']),fresh)['items']==53
    with L.database(fresh) as db:
        assert L.ingest(db,fresh,phone)['added']==0
        assert L.export_day(db,fresh,DAY)['missing']==0
        assert L.report(db,fresh,DAY)['counts']==report['counts']
    assert original==fingerprints()
    print('PASS · 20 switches / 5 images / 3 synthetic M4A files / 3 URLs / 53 receipts / 0 duplicate events / 1 repaired object / restore')
