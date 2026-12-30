"""Create a local feed for review. No upload or signing-key export."""
import base64,hashlib,json,subprocess,sys,zipfile,zlib,shutil
from pathlib import Path
def publish(out,key,version,android,apple,minApp=2026122429,minGame=2026122426):
    out.mkdir(parents=True,exist_ok=True)
    d=json.loads(android.read_bytes())
    raw=zlib.decompress(base64.b64decode(d['catalog']))
    with zipfile.ZipFile(apple) as z:
        assert raw==z.read('sifac_bank_index.json')
        i=json.loads(z.read('kit.json'))
        assert set(i['stages'])==set(d['stages']) and set(i['timelines'])==set(json.loads(zlib.decompress(base64.b64decode(d['gaze']))))
    data=dict(channel='elichika-sifac-v1',version=int(version),songs=len(i['timelines']),stages=len(i['stages']),schema=1,minApp=minApp,minGame=minGame)
    for k,p,ext in [('android',android,'.json'),('apple',apple,'.zip')]:
        with p.open('rb') as f:h=hashlib.file_digest(f,'sha256').hexdigest()
        data[k]=dict(sha256=h,bytes=p.stat().st_size)
        target=out/('sifac-'+h+ext)
        if not target.exists():shutil.copyfile(p,target)
        with target.open('rb') as f:assert hashlib.file_digest(f,'sha256').hexdigest()==h
    b=json.dumps(data,sort_keys=True,separators=(',',':')).encode()
    sig=subprocess.check_output(['openssl','dgst','-sha256','-sign',key],input=b)
    env={'message':base64.b64encode(b).decode(),'signature':base64.b64encode(sig).decode()}
    (out/'sifac-updates-v1.json').write_text(json.dumps(env))
    return env
if __name__=='__main__':
    _,out,key,ver,android,apple=sys.argv
    publish(Path(out),Path(key),ver,Path(android),Path(apple))
