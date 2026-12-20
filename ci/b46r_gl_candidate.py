"""Build one GL application update from the verified baseline and reviewed private sources."""
import copy, hashlib, io, json, os, shutil, subprocess, sys, zipfile
from pathlib import Path

BASE='abe3b7714483b47a393273aff57a922ca7b1ccf5ae218b9e2266c967b96576e6'
SOURCE='cd7f9246cd517c89f0c4da07c26503d649614aeb63311860dc7b682c0778b9f9'
ARM='3968542f11350ddb1e16169b120badd252a3f165b2f30e979778def81e1a5a08'
DEX='73a5f30c3f8a1a0a22ceb75da709ab86bfc57c1acc725c9a05862d13d5bd5803'
BANK='5e82cdc43a871a4479bd6c2454fe7876727a86046290ecc788246a6bd2393d98'
INDEX='fed3f5014eafd406e7cc5d3a681f86bbfedcd90407556e9850d2adcb61a2e030'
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
        assert len(set(z.namelist()))==len(z.namelist())==104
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
        assert len(names)==247 and controls.namelist()==['index',*names]
        libmeta=json.loads(controls.read('inputs/library.json'))
        assert len(libmeta['songs'])==65 and len(libmeta['stages'])==30
    expected=inventory(work/'base.apk')
    for key in SIGNATURES:del expected[key]
    with zipfile.ZipFile('base.apk') as z,zipfile.ZipFile('raw.apk','w') as out:
        old=z.read('AndroidManifest.xml')
        assert m.android_manifest_versions(old)['versionCode']==2026120802
        manifest=m.update_android_manifest(old,BuildVersion.parse('2026.12.17.72'))
        assert m.android_manifest_versions(manifest)==dict(versionName='3.12.0-fovmod.2026.12.17.72',versionCode=2026121772)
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
    print('Verified native library, 15 JNI exports, 247 controls, 3728 entries',stamp(expected))
    print('Candidate SHA256',sha(work/'verified.apk'))
if __name__=='__main__':
    if sys.argv[1]=='build':build()
    else:
        assert sys.argv[1] in ('signed','unsigned')
        check(Path(sys.argv[2]),sys.argv[1]=='signed')
