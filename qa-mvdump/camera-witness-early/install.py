"""Build and install the pinned observer in a disposable r8 QA checkout."""
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import tempfile

from camera_early_host import load_case

HERE = Path(__file__).resolve().parent
WITNESS = HERE.parent / "camera-witness"
SELF = HERE.parents[1]
MODULES = ('camera-order-raw.js', 'android-camera-order-frida.js', 'read-active-camera-clock.js',
           'same-camera-submission.js', 'capture-camera-witness.js', 'camera-witness-frida.js',
           'active-clock-pins.json', 'matrix-window-pins.json', 'role-schema.js')
BINDER_MODULES = tuple(name for name in MODULES if name != 'camera-witness-frida.js')
FOCUS = 'mv_export_focus.py'
COMPANION = 'unity_ui.camera-witness.bundle.js'
FIXTURE = 'camera1-floor-onset.json'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def verify(data, sha, label):
    if digest(data) != sha:
        raise ValueError(f'invalid early QA source hash for {label}')
    return data


def installed_inputs(pins):
    local = {name: verify((HERE / name).read_bytes(), sha, name) for name, sha in pins['sourceFiles'].items()}
    inherited = {name: verify((WITNESS / name).read_bytes(), sha, name) for name, sha in pins['inheritedFiles'].items()}
    return local | inherited


def exact_anchor(source, anchor, insertion):
    if source.count(anchor) != 1:
        raise ValueError('original companion anchor differs')
    return source.replace(anchor, insertion + anchor, 1)


def compose(base, source, pins):
    for name in MODULES:
        verify(source[name], pins['modules'][name], name)
    factories = []
    for name in MODULES:
        value = source[name].decode()
        if name.endswith('.json'):
            value = 'module.exports = ' + json.dumps(json.loads(value), separators=(',', ':')) + ';'
        factories.append(f'{json.dumps("./" + name)}:(module,exports,require)=>{{\n{value}\n}}')
    prefix = ''';(function () {
const factories = {
''' + ',\n'.join(factories) + '''
};
const cache=Object.create(null);
function require(key) {
  if (!Object.hasOwn(factories,key)) throw Error("Unknown exact QA module");
  if (!Object.hasOwn(cache,key)) {
    const module={exports:{}};
    cache[key]=module;
    factories[key](module,module.exports,require);
  }
  return cache[key].exports;
}
globalThis.AndroidPendingCameraQA={witness:require("./camera-witness-frida.js"),schema:require("./role-schema.js")};
}());\n'''
    retained = []
    original_helpers = source['display01-discovery.js'].decode()
    for name in ('display01Need', 'display01IID', 'display01Native', 'display01FullType', 'display01Child', 'display01Single'):
        matched, = re.findall(rf'^  function {name}\(.*?^  \}}\n', original_helpers, re.M | re.S)
        retained.append(matched)
    code = '\n'.join(retained) + '\n'.join(source[name].decode() for name in ('managed-owner.js', 'clone-ownership.js'))
    owner = {'fixture': json.loads(source[FIXTURE]), 'renderer': json.loads(source['renderer-slot-pins.json']),
             'clone': pins['nativeCloneCodeWindows']}
    code += '\n  const qaOwnerPins=' + json.dumps(owner, separators=(',', ':')) + ';\n'
    code += source['owner-rpc.js'].decode()
    bundle = prefix + exact_anchor(base.decode(), '  rpc.exports.mvruntimeprobe = function (options) {\n', code + '\n')
    verify(bundle.encode(), pins['managedBundleSHA256'], 'composed pre-deck managed observer')
    bundle = exact_anchor(bundle, '  rpc.exports.mvruntimeorderearlyarm=earlyCameraOwner.arm;\n', source['early-deck.js'].decode())
    return verify(bundle.encode(), pins['deployedBundleSHA256'], 'composed deployed observer')


def apply_focus(source, patch):
    with tempfile.TemporaryDirectory(prefix='camera-early-focus-') as folder:
        root = Path(folder)
        (root / 'qa').mkdir()
        file = root / 'qa' / FOCUS
        file.write_bytes(source)
        patch_file = root / 'focus-early.patch'
        patch_file.write_bytes(patch)
        subprocess.run(['git', 'apply', '--no-index', str(patch_file)], cwd=root, check=True)
        return file.read_text()


def apply_near_reference(bundle, focus, sources, pins):
    files = {
        COMPANION: bundle,
        FOCUS: focus.encode(),
        **{name: sources[name] for name in ('camera_early_host.py', 'capture-camera-witness.js',
                                          'bind-early-camera-roles.cjs')},
    }
    expected = pins['nearReferenceOutputs']
    if files.keys() != expected.keys():
        raise ValueError('invalid Display02 near-reference output inventory')
    with tempfile.TemporaryDirectory(prefix='camera-early-near-') as folder:
        root = Path(folder)
        qa = root / 'qa'
        qa.mkdir()
        for name, data in files.items():
            (qa / name).write_bytes(data)
        patch = root / 'near-reference.patch'
        patch.write_bytes(sources['near-reference.patch'])
        subprocess.run(['git', 'apply', '--no-index', str(patch)], cwd=root, check=True)
        outputs = {name: verify((qa / name).read_bytes(), expected[name], name) for name in files}
    ast.parse(outputs[FOCUS])
    ast.parse(outputs['camera_early_host.py'])
    return outputs


def install(qa, evidence, case_key, live, window):
    pins = json.loads((HERE / 'pins.json').read_text())
    scripts = installed_inputs(pins)
    _, selected, _ = load_case(case_key, live, window, scripts[FIXTURE])
    sampling = os.environ.get('MV_CAMERA_EARLY_SAMPLING', '')
    if sampling and (sampling, case_key, selected['id']) != ('near-reference', 'display02', 'display02-5182'):
        raise ValueError('unexpected early QA sampling policy')
    base = verify((qa / 'unity_ui.mvdump.bundle.js').read_bytes(), pins['baseAgentSHA256'], 'base companion')
    focus_source = verify((SELF / 'qa-mv' / FOCUS).read_bytes(), pins['focusInputSHA256'], FOCUS)
    ocr_path = qa / 'native_ocr_control.py'
    ocr_source = verify(ocr_path.read_bytes(), pins['ocrInputSHA256'], 'r8 OCR controller')
    hook_path = SELF / 'qa-mvdump' / 'apply_hooks.py'
    verify(hook_path.read_bytes(), pins['hooksSHA256'], 'existing hosted OCR hooks')
    hooks = runpy.run_path(str(hook_path))
    focus, focus_receipt = hooks['hook_focus'](apply_focus(focus_source, scripts['focus-early.patch']))
    ocr, ocr_receipt = hooks['hook_ocr'](ocr_source.decode())
    for name, value in ((FOCUS, focus), (ocr_path.name, ocr)):
        ast.parse(value)
        verify(value.encode(), pins['installedHosts'][name], name)
    if case_key == 'display02':
        caption_path = WITNESS / 'install-ci-observer.py'
        verify(caption_path.read_bytes(), pins['captionRecoverySHA256'], 'shared caption recovery installer')
        caption_recovery = runpy.run_path(str(caption_path))['caption_recovery']
        driver, patched_driver, helper_path, helper = caption_recovery(qa, WITNESS)
    bundle = compose(base, scripts, pins)
    if sampling:
        near = apply_near_reference(bundle, focus, scripts, pins)
        focus = near.pop(FOCUS).decode()
        bundle = near.pop(COMPANION)
        scripts.update(near)
    binding = qa / 'camera-early-binding'
    binding.mkdir()
    (qa / FOCUS).write_text(focus)
    ocr_path.write_text(ocr)
    if case_key == 'display02':
        driver.write_bytes(patched_driver)
        helper_path.write_bytes(helper)
    (qa / COMPANION).write_bytes(bundle)
    for name in ('camera_early_host.py', FIXTURE):
        (qa / name).write_bytes(scripts[name])
    for name in (*BINDER_MODULES, 'bind-early-cli.cjs', 'bind-early-camera-roles.cjs'):
        (binding / name).write_bytes(scripts[name])
    if sampling:
        (binding / 'near-reference.js').write_bytes(scripts['near-reference.js'])
    for name in ('mvdump_prefs.py', 'mvdump_sampler.py', 'rtdump_codec.py'):
        (qa / name).write_bytes((SELF / 'qa-mvdump' / name).read_bytes())
    evidence.mkdir(exist_ok=True)
    (evidence / 'camera1-early-install.json').write_text(json.dumps({
        'case': case_key, 'window': selected['id'], 'agentSHA256': digest(bundle),
        'focus': focus_receipt, 'ocr': ocr_receipt}, indent=2) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qa', type=Path, required=True)
    parser.add_argument('--evidence', type=Path, required=True)
    parser.add_argument('--case', required=True)
    parser.add_argument('--live', type=int, required=True)
    parser.add_argument('--window')
    args = parser.parse_args()
    install(args.qa, args.evidence, args.case, args.live, args.window)
