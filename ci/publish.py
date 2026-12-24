"""Upload only the verified archive to the existing song collection."""
import os, json, hashlib, http.client, time, urllib.request, zipfile
from pathlib import Path
item='elichika-sifac-songs'
name='sifac-charts.zip'
expected='2b7265028726a7931b78a46a45c024662b1d3e0498619efded6e5eb6c2d71d6d'
def check():
    file=Path(os.environ['RUNNER_TEMP'])/expected
    raw=file.read_bytes()
    assert len(raw)==348200 and hashlib.sha256(raw).hexdigest()==expected
    with zipfile.ZipFile(file) as z:
        m=json.loads(z.read('charts.json'))
        assert m['schema']==2 and len(m['songs'])==65 and m['format']=='elichika-sifac-charts'
        names={'charts.json'}
        for code, song in m['songs'].items():
            assert len(code)==4 and code.isdecimal() and set(song['charts'])=={'00','01','02'}
            for k, row in song['charts'].items():
                path=code+'/'+k+'.json'
                assert row['type']==10*(int(k)+1) and row['file']==path
                assert hashlib.sha256(z.read(path)).hexdigest()==row['sha256']
                names.add(path)
        assert len(z.namelist())==196 and set(z.namelist())==names
    print('Verified 65 songs, 195 charts, difficulties 10/20/30')
    return raw
def upload(raw):
    with urllib.request.urlopen('https://archive.org/metadata/'+item,timeout=40) as r:
        meta=json.load(r)
    info=meta['metadata']
    assert info['identifier']==item and info['mediatype']=='data'
    assert hashlib.sha256(info['uploader'].encode()).hexdigest()=='ccc4c3b680ceba7329f26a08001c084c83bf75fd75a645b9144e6ddad13491bc'
    assert meta['files'] and int(meta['files_count'])==len(meta['files'])
    if any(f['name']==name for f in meta['files']):
        print('Name already present, skipping PUT')
        return
    access=os.environ['IA_ACCESS_KEY_ID']
    secret=os.environ['IA_SECRET_ACCESS_KEY']
    if not (access and secret):
        raise SystemExit('Archive credentials unavailable')
    conn=http.client.HTTPSConnection('s3.us.archive.org',timeout=110)
    try:
        conn.request('PUT','/'+item+'/'+name,raw,{'Authorization':'LOW '+access+':'+secret,
            'Content-Type':'application/zip','Content-MD5':hashlib.md5(raw).hexdigest(),
            'x-archive-queue-derive':'0','If-None-Match':'*'})
        res=conn.getresponse()
        print('Archive PUT HTTP',res.status)
        if res.status not in (200,201,204):
            import re
            code=re.search(rb'<Code>([A-Za-z0-9]+)</Code>',res.read(2048))
            raise SystemExit(code[1].decode() if code else 'Archive upload failed')
    finally:
        conn.close()
def verify():
    for attempt in range(40):
        try:
            with urllib.request.urlopen('https://archive.org/download/'+item+'/'+name,timeout=25) as r:
                assert r.status==200 and hashlib.sha256(r.read(348201)).hexdigest()==expected
                print('Verified download',expected)
                return
        except OSError:
            time.sleep(10)
    raise SystemExit('Download not ready')
if __name__=='__main__':
    import sys
    if sys.argv[1]=='upload':
        upload(check())
    elif sys.argv[1]=='verify':
        verify()
