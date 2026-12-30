"""Repair Elichika's app-private SIFAC controls from the installed base APK."""
import hashlib, os, tempfile, threading, zipfile
from pathlib import Path

_lock = threading.Lock()

def verify(condition):
    if not condition:
        raise ValueError('Damaged runtime controls')

def installed_apk():
    from java import jclass
    platform = jclass("com.chaquo.python.Python").getPlatform()
    if not hasattr(platform, 'getApplication'):
        from java import cast
        platform = cast(jclass("com.chaquo.python.android.AndroidPlatform"), platform)
    app = platform.getApplication()
    return Path(str(app.getApplicationInfo().sourceDir))

def provision(root, *, full=False):
    data = package_data()
    source = installed_apk()
    return install(source, Path(root), data["controls"], data["count"], full=full)

def valid(path, size, digest):
    if not path.is_file() or path.stat().st_size != size:
        return False
    with path.open('rb') as fp:
        return hashlib.file_digest(fp, 'sha256').hexdigest() == digest

def install(source, root, bank, expected, *, full=False):
    # Android may present the same private files directory via /data/data or /data/user/0.
    # Canonicalize the trusted root only. Never follow a link under sifac-runtime.
    with _lock, zipfile.ZipFile(source) as z:
        home = Path(root).resolve(strict=True) / 'sifac-runtime'
        home.mkdir(mode=0o700, exist_ok=True)
        verify(home.resolve(strict=True) == home)
        index = z.read('assets/sifac-runtime/index')
        verify(hashlib.sha256(index).hexdigest() == bank)
        files = [row.split(' ') for row in index.decode('ascii').splitlines()]
        verify(files and files[-1][0] == 'client.idx' and len(files) == expected)
        ready = home / ('.bank-' + bank)
        verify(not ready.is_symlink())
        fast = not full and ready.is_file()
        pending = []
        for key, size, sha in files:
            path = home / key
            verify(path.resolve() == path and home in path.parents)
            size = int(size)
            if fast and key != 'client.idx' and path.is_file() and path.stat().st_size == size:
                continue
            if not valid(path, size, sha):
                pending.append((key, path, size, sha))
        if not pending and ready.is_file():
            return 0
        for stamp in home.glob('.bank-*'):
            if len(stamp.name) == 70:
                stamp.unlink(missing_ok=True)
        for key, path, size, sha in pending:
            path.parent.mkdir(parents=True, exist_ok=True)
            with z.open('assets/sifac-runtime/' + key) as stream:
                raw = stream.read(size + 1)
            verify(len(raw) == size and hashlib.sha256(raw).hexdigest() == sha)
            with tempfile.TemporaryDirectory(dir=home) as temp:
                p = Path(temp) / 'input'
                p.write_bytes(raw)
                os.replace(p, path)
        ready.touch()
        return len(pending)


def available():
    try:
        with zipfile.ZipFile(installed_apk()) as apk:
            return "assets/sifac-android.json" in apk.namelist()
    except (ImportError, AttributeError, OSError, zipfile.BadZipFile):
        return False


def package_data():
    import json
    with zipfile.ZipFile(installed_apk()) as apk:
        row = apk.getinfo("assets/sifac-android.json")
        verify(row.file_size == 7752542)
        raw = apk.read(row)
    verify(hashlib.sha256(raw).hexdigest() == "70fb612a7f05ace964c589fc07b985597d87944edd9e36accb8c97eeeaaf2ea6")
    return json.loads(raw)
