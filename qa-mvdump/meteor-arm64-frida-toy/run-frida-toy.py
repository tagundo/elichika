"""Held owned toy launcher with finite readiness and result records."""

import json
import os
from pathlib import Path
from select import select
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent
SCOPE = 'owned ARM64 stack toy'
BOOLEAN_FIELDS = frozenset({
    'baselineExact', 'earlyObservedDifferentStackBytes', 'earlyChangedResult',
    'lateObservedOriginalRegister', 'lateKeptResultExact', 'detachedResultExact',
})
GUEST_STAGES = frozenset({
    'guest-runtime', 'guest-module', 'guest-cookie-export', 'guest-cookie-call',
    'guest-parent-export', 'guest-parent-callable', 'guest-early-export', 'guest-late-export',
    'guest-early-opcode', 'guest-late-opcode', 'guest-baseline', 'guest-detached-control',
    'guest-unclassified',
}) | frozenset(f'{phase}-{step}' for phase in ('early', 'late')
               for step in ('attach', 'flush', 'call', 'callback', 'detach', 'restore'))
HOST_STAGES = frozenset({
    'host-admission', 'frida-wheel', 'compile-fixture', 'start-fixture', 'fixture-ready',
    'attach-owned-fixture', 'create-script', 'load-script', 'invoke-script',
    'validate-receipt', 'unload-script', 'detach-session', 'close-fixture',
})
COUNTS = ('earlyCalls', 'lateCalls')


def unavailable(stage, outcome='runtime-unavailable'):
    assert stage in HOST_STAGES | GUEST_STAGES
    assert outcome in ('rejected', 'runtime-unavailable')
    return {'schema': 2, 'scope': SCOPE, 'stage': stage, 'outcome': outcome}


def checked_result(result):
    if not isinstance(result, dict) or type(result.get('schema')) is not int or result['schema'] != 2 or result.get('scope') != SCOPE:
        return unavailable('validate-receipt', 'rejected'), False
    keys = set(result)
    if keys == {'schema', 'scope', 'stage', 'outcome'}:
        stage, outcome = result['stage'], result['outcome']
        if type(stage) is str and stage in GUEST_STAGES and type(outcome) is str and outcome in ('rejected', 'runtime-unavailable'):
            return unavailable(stage, outcome), False
        return unavailable('validate-receipt', 'rejected'), False
    if keys != {'schema', 'scope', *BOOLEAN_FIELDS, *COUNTS} or not all(
        type(result[name]) is bool for name in BOOLEAN_FIELDS
    ) or not all(type(result[name]) is int and 0 <= result[name] <= 2 for name in COUNTS):
        return unavailable('validate-receipt', 'rejected'), False
    return ({'schema': 2, 'scope': SCOPE, **{name: result[name] for name in sorted(BOOLEAN_FIELDS)},
             **{name: result[name] for name in COUNTS}},
            all(result[name] for name in BOOLEAN_FIELDS) and all(result[name] == 2 for name in COUNTS))


def run():
    stage = 'host-admission'
    result = None
    child = session = script = None
    try:
        host = os.uname()
        if sys.argv[1:] or host.sysname != 'Linux' or host.machine != 'aarch64' or os.getenv('ELICHIKA_OWN_ARM64_FRIDA_TOY') != '1':
            return unavailable(stage, 'rejected'), False
        stage = 'frida-wheel'
        import frida
        if frida.__version__ != '16.6.6':
            return unavailable(stage, 'rejected'), False
        with TemporaryDirectory(prefix='owned-build-', dir=ROOT) as directory:
            toy = Path(directory) / 'meteor-owned-stack-toy'
            try:
                stage = 'compile-fixture'
                subprocess.run(['/usr/bin/cc', '-O0', '-fno-lto', '-rdynamic', str(ROOT / 'toy-main.c'),
                                str(ROOT / 'stack-toy.S'), '-o', toy], check=True, timeout=5,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                stage = 'start-fixture'
                child = subprocess.Popen([toy], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                stage = 'fixture-ready'
                if not select([child.stdout], [], [], 1)[0] or child.stdout.readline() != b'owned-meteor-toy-ready\n':
                    result = unavailable(stage, 'rejected'), False
                else:
                    stage = 'attach-owned-fixture'
                    session = frida.attach(child.pid)
                    stage = 'create-script'
                    script = session.create_script((ROOT / 'frida-toy.js').read_text())
                    script.on('message', lambda *_: None)
                    script.set_log_handler(lambda *_: None)
                    stage = 'load-script'
                    script.load()
                    stage = 'invoke-script'
                    result = checked_result(script.exports_sync.run())
            except Exception:
                result = unavailable(stage), False
            finally:
                for stage, cleanup in (
                    ('unload-script', None if script is None else script.unload),
                    ('detach-session', None if session is None else session.detach),
                ):
                    if cleanup is None:
                        continue
                    try:
                        cleanup()
                    except Exception:
                        if result is None or result[1]:
                            result = unavailable(stage), False
                try:
                    if child is not None:
                        if child.poll() is None:
                            try:
                                child.communicate(b'q', timeout=1)
                            except (OSError, subprocess.TimeoutExpired):
                                child.kill()
                                child.wait(timeout=1)
                        if child.returncode != 0 and (result is None or result[1]):
                            result = unavailable('close-fixture'), False
                except Exception:
                    if result is None or result[1]:
                        result = unavailable('close-fixture'), False
    except Exception:
        return unavailable(stage), False
    return result


if __name__ == '__main__':
    receipt, passed = run()
    print(json.dumps(receipt, indent=2))
    raise SystemExit(0 if passed else 1)
