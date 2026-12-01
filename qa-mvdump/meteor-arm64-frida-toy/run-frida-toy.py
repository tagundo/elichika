"""Held launcher for the compiled owned stack-poison test. No arbitrary attach inputs."""

import json
import os
from pathlib import Path
from select import select
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent

def main():
    host = os.uname()
    if sys.argv[1:] or host.sysname != 'Linux' or host.machine != 'aarch64' or os.getenv('ELICHIKA_OWN_ARM64_FRIDA_TOY') != '1':
        raise ValueError('explicit owned ARM64 Frida opt-in is required')
    import frida
    if frida.__version__ != '16.6.6':
        raise ValueError('fixed Camera1 Frida version differs')
    with TemporaryDirectory(prefix='owned-build-', dir=ROOT) as directory:
        toy = Path(directory) / 'meteor-owned-stack-toy'
        subprocess.run(['/usr/bin/cc', '-O0', '-fno-lto', '-rdynamic', str(ROOT / 'toy-main.c'),
                        str(ROOT / 'stack-toy.S'), '-o', toy], check=True, timeout=5)
        child = subprocess.Popen([toy], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        session = script = None
        try:
            if not select([child.stdout], [], [], 1)[0] or child.stdout.readline() != b'owned-meteor-toy-ready\n':
                raise ValueError('fixture launch differs')
            session = frida.attach(child.pid)
            script = session.create_script((ROOT / 'frida-toy.js').read_text())
            script.load()
            result = script.exports_sync.run()
            print(json.dumps(result, indent=2))
            return 0 if all(result[key] is True for key in ('baselineExact', 'earlyObservedDifferentStackBytes',
                        'earlyChangedResult', 'lateObservedOriginalRegister', 'lateKeptResultExact',
                        'detachedResultExact')) and result['earlyCalls'] == result['lateCalls'] == 2 else 1
        finally:
            try:
                if script is not None:
                    script.unload()
                if session is not None:
                    session.detach()
            finally:
                if child.poll() is None:
                    try:
                        child.communicate(b'q', timeout=1)
                    except (OSError, subprocess.TimeoutExpired):
                        child.kill()
                        child.wait(timeout=1)

if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception as error:
        print(json.dumps({'schema': 1, 'scope': 'owned ARM64 stack toy',
                          'outcome': 'precondition-or-runtime-unavailable', 'errorClass': type(error).__name__}))
        raise SystemExit(1)
