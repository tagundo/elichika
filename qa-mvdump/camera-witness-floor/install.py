"""Build and install the pinned observer in a disposable r8 QA checkout."""
import argparse
import ast
import hashlib
import json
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
    verify(bundle.encode(), pins['deployedBundleSHA256'], 'composed deployed observer')
    getter = source['managed-cells-getter.js'].decode()
    bundle = exact_anchor(bundle, 'function observeNativeMusicSelection(screen,rows) {\n', getter + '\n')
    field_read = 'var list=mvReadField(model,"managedCells");'
    if bundle.count(field_read) != 1:
        raise ValueError('original native music list anchor differs')
    bundle = bundle.replace(field_read, 'var list=readOwnedNativeMusicCells(model);', 1)
    verify(bundle.encode(), pins['deployedGetterBundleSHA256'], 'original-getter observer')
    # The native hit search uses the geometry of every managed slot. Only
    # the intended and first containing entry must have the matching CellVO.
    cell_guard = ('      if(activeInHierarchy && (!exists(cell)||!Number.isInteger(liveId)))'
                  'throw new Error("Active native cell VO binding unavailable");\n')
    if bundle.count(cell_guard) != 1:
        raise ValueError('original native music CellVO anchor differs')
    bundle = bundle.replace(cell_guard, '', 1)
    bounds = source['native-music-bounds.js'].decode()
    bundle = exact_anchor(bundle, 'function nativeMusicBounds(position,size,lossyScale,pivot) {\n', bounds + '\n')
    low = '  return {min:{x:Math.fround(x-Math.fround(width*px)),'
    high = 'y:Math.fround(y+Math.fround(height*Math.fround(1-py))),z:z}};'
    if bundle.count(low) != 1 or bundle.count(high) != 1:
        raise ValueError('original native music bounds anchors differ')
    bundle = bundle.replace(low, low.replace('return {', 'return originalMusicBounds({'), 1)
    bundle = bundle.replace(high, high[:-1] + ');', 1)
    verify(bundle.encode(), pins['deployedGeometryBundleSHA256'], 'geometry-preserving observer')
    # OnCompleteAdjust passes the selected entry's RectTransform GameObject.
    # LiveMusicSelectScroll.OnAdjustComplete retrieves the typed song cell from
    # that object. The managed entry's IScrollSelectCell is a different component.
    replacements = (
        ('    var seen={},cellRefs={};',
         '    var musicCellClass=findClass("LLAS.Scene.LiveMusicSelect.LiveMusicSelectScrollCell",true);\n'
         '    if(!musicCellClass)throw new Error("LiveMusicSelectScrollCell metadata unavailable");\n'
         '    var seen={},cellRefs={};'),
        ('var rect=mvBacking(entry,"RectTransform"),cell=mvReadField(entry,"scrollSelectCell");',
         'var rect=mvBacking(entry,"RectTransform");'),
        ('      var vo=exists(cell)?mvBacking(cell,"CellVO"):null,liveId=',
         '      var cell=component(go,musicCellClass);\n'
         '      var vo=exists(cell)?mvBacking(cell,"CellVO"):null,liveId='),
        ('Exact managed entry RectTransform and scrollSelectCell references; no same-GameObject assumption',
         'Original adjust callback GameObject and exact LiveMusicSelectScrollCell component'),
    )
    for old, new in replacements:
        if bundle.count(old) != 1:
            raise ValueError('original adjust callback binding anchor differs')
        bundle = bundle.replace(old, new, 1)
    return verify(bundle.encode(), pins['deployedTypedCellBundleSHA256'], 'typed adjust callback observer')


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


def install_caption_recovery(source):
    text = source.decode()
    anchor = "                if phase=='settings' and observed['state']=='blocked-settings-regular-light-identity':\n"
    fallback = """                if phase=='settings' and observed['state']=='blocked-settings-caption-context':
                    from floor_settings_captions import recover_caption_context
                    from native_ocr_control import pink_rectangles
                    png = (args.evidence/(label+'.png')).read_bytes()
                    fixed = recover_caption_context(png, metadata, ocr_words, pink_rectangles)
                    if fixed is not None:
                        observed = fixed
"""
    return exact_anchor(text, anchor, fallback).encode()


def install_route_counts(source):
    text = source.decode()
    text = exact_anchor(text, "class DiagnosticCleanupError(RuntimeError):\n",
                        "from floor_asset_routes import completion, extend_loopback_asset_pattern\n\n"
                        "_FLOOR_ASSET_GIN = extend_loopback_asset_pattern(_GIN)\n\n\n")
    old = "                event = asset_http_metadata(self._http_pending.decode('utf-8', 'replace'))\n"
    if text.count(old) != 1:
        raise ValueError('pinned network completion sampling anchor differs')
    return text.replace(old, "                event = completion(self._http_pending.decode('utf-8', 'replace'), _FLOOR_ASSET_GIN, HTTP_LINE)\n").encode()


def install(qa, evidence, case_key, live, window):
    pins = json.loads((HERE / 'pins.json').read_text())
    scripts = installed_inputs(pins)
    _, selected, _ = load_case(case_key, live, window, scripts[FIXTURE])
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
    if case_key == 'floor4774':
        download_path = qa / 'native_download_driver.py'
        download = verify(download_path.read_bytes(), pins['downloadDriverInputSHA256'], 'original download driver')
        fixed_download = install_caption_recovery(download)
        verify(fixed_download, pins['downloadDriverInstalledSHA256'], 'floor download driver')
        ast.parse(fixed_download)
        network_path = qa / 'native_network_diagnostics.py'
        network = verify(network_path.read_bytes(), pins['networkDiagnosticsInputSHA256'], 'original network diagnostics')
        fixed_network = install_route_counts(network)
        verify(fixed_network, pins['networkDiagnosticsInstalledSHA256'], 'floor network diagnostics')
        ast.parse(fixed_network)
    bundle = compose(base, scripts, pins)
    binding = qa / 'camera-early-binding'
    binding.mkdir()
    (qa / FOCUS).write_text(focus)
    ocr_path.write_text(ocr)
    if case_key == 'floor4774':
        download_path.write_bytes(fixed_download)
        network_path.write_bytes(fixed_network)
        for name in ('floor_settings_captions.py', 'floor_asset_routes.py'):
            (qa / name).write_bytes(scripts[name])
    (qa / COMPANION).write_bytes(bundle)
    for name in ('camera_early_host.py', FIXTURE):
        (qa / name).write_bytes(scripts[name])
    for name in (*BINDER_MODULES, 'bind-early-cli.cjs', 'bind-early-camera-roles.cjs', 'bind-floor-4774.cjs', 'verify-floor-packet.cjs'):
        (binding / name).write_bytes(scripts[name])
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
