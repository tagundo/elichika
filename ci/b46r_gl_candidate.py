"""Build one GL application update from the verified baseline and reviewed private sources."""
import copy, hashlib, io, json, os, shutil, subprocess, sys, zipfile
from pathlib import Path

BASE='abe3b7714483b47a393273aff57a922ca7b1ccf5ae218b9e2266c967b96576e6'
SOURCE='a34bf3a092451f9e3deaebef6f3fee155e4caf9fb377322a2f580ae57946771f'
ARM='91c0dc578c9fd2eaa1854e43c6f90ddc09c1a9d90a4ff686958a8c4936fe6939'
DEX='9e88bedc6ce3e259ddc7e9feaf7ea7107bd3641f2cc16c6ae84e0275fc9ae238'
BANK='3f4aa2ffcfa1b40697e74461347f3a7ebde569cbb7ae161d77aa1f7d6f0c3109'
INDEX='68c3bf7861b4995133206edafec049df6578e81104656d2c477eb6b7c3ecabfb'
SIGNATURES={'META-INF/MANIFEST.MF','META-INF/ELICHIKA.SF','META-INF/ELICHIKA.RSA'}
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def inventory(p):
    out={}
    with zipfile.ZipFile(p) as z:
        for name in z.namelist():
            assert name not in out
            with z.open(name) as f:out[name]=hashlib.file_digest(f,'sha256').hexdigest()
    return out
def stamp(items):
    return hashlib.sha256(json.dumps(items,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def check(p, signed):
    assert __debug__
    hashes=inventory(p)
    if signed:
        for name in SIGNATURES:del hashes[name]
    assert not SIGNATURES.intersection(hashes) and len(hashes)==3728
    assert hashes['classes.dex']==DEX and hashes['assets/sifac-inputs.zip']==BANK
    assert hashes['lib/arm64-v8a/libfovmod.so']==ARM
    print(stamp(hashes))
def build():
    assert __debug__
    work=Path.cwd()
    sdk=Path(os.environ['ANDROID_SDK_ROOT'])
    src=work/'payload'
    assert sha(work/'base.apk')==BASE and sha(work/'sources.zip')==SOURCE
    with zipfile.ZipFile('sources.zip') as z:
        assert len(set(z.namelist()))==len(z.namelist())==93
        for k in z.namelist():
            assert not Path(k).is_absolute() and '..' not in Path(k).parts
        z.extractall(src)
    sys.path[:0]=[str(src),str(src/'metadata')]
    import build_android_mv as kit
    import client_metadata as m
    from client_build_version import BuildVersion
    kit.NATIVE_UNITS+=(('android/sifac_session.cpp','c++'),('android/sifac_cue_clock.cpp','c++'))
    kit.REQUIRED_SOURCES=kit.REQUIRED_SOURCES.union(str(f.relative_to(src)) for f in (src/'android').glob('*.h'))
    native=work/'native'
    native.mkdir()
    lib,proof=kit.compile_helper(sdk,native)
    assert sha(lib)==proof['sha256']==ARM and len(proof['jni_exports'])==15
    assert sha(src/'classes.dex')==DEX and sha(src/'sifac-inputs.zip')==BANK
    with zipfile.ZipFile(src/'sifac-inputs.zip') as controls:
        head=controls.read('index')
        assert hashlib.sha256(head).hexdigest()==INDEX
        names=[]
        for line in head.decode('ascii').splitlines():
            name,size,h=line.split()
            data=controls.read(name)
            assert len(data)==int(size) and hashlib.sha256(data).hexdigest()==h
            names.append(name)
        assert len(names)==226 and controls.namelist()==['index',*names]
        libmeta=json.loads(controls.read('inputs/library.json'))
        assert len(libmeta['songs'])==65 and len(libmeta['stages'])==30
    expected=inventory(work/'base.apk')
    for key in SIGNATURES:del expected[key]
    with zipfile.ZipFile('base.apk') as z,zipfile.ZipFile('raw.apk','w') as out:
        old=z.read('AndroidManifest.xml')
        assert m.android_manifest_versions(old)['versionCode']==2026120802
        manifest=m.update_android_manifest(old,BuildVersion.parse('2026.12.17.51'))
        assert m.android_manifest_versions(manifest)==dict(versionName='3.12.0-fovmod.2026.12.17.51',versionCode=2026121751)
        rep={'AndroidManifest.xml':manifest,'classes.dex':(src/'classes.dex').read_bytes(),'lib/arm64-v8a/libfovmod.so':lib.read_bytes()}
        assert rep.keys()<=expected.keys() and 'assets/sifac-inputs.zip' not in expected
        for entry in z.infolist():
            name=entry.filename
            if name in SIGNATURES:continue
            h=copy.copy(entry)
            h.extra=b''
            if name in rep:
                out.writestr(h,rep[name])
                expected[name]=hashlib.sha256(rep[name]).hexdigest()
            else:
                with z.open(entry) as a,out.open(h,'w') as b:shutil.copyfileobj(a,b,1<<20)
        out.writestr(zipfile.ZipInfo('assets/sifac-inputs.zip'),(src/'sifac-inputs.zip').read_bytes())
        expected['assets/sifac-inputs.zip']=BANK
    align=sdk/'build-tools/34.0.0/zipalign'
    subprocess.run([align,'-p','4','raw.apk','verified.apk'],check=True)
    subprocess.run([align,'-c','-p','4','verified.apk'],check=True)
    assert inventory(work/'verified.apk')==expected and len(expected)==3728
    print('Verified native library, 15 JNI exports, 226 controls, 3728 entries',stamp(expected))
    print('Candidate SHA256',sha(work/'verified.apk'))
if __name__=='__main__':
    if sys.argv[1]=='build':build()
    else:
        assert sys.argv[1] in ('signed','unsigned')
        check(Path(sys.argv[2]),sys.argv[1]=='signed')
