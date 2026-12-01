"""Join the verified original diagnostic agent with the new scratch Camera1 observer."""
from argparse import ArgumentParser
from hashlib import sha256
from json import dumps, loads
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ORIGINAL_SHA = 'b3b904b8d29b5ed3e21b97e94571c6810a8927b2130c23e2924ddad6b1d821c1'
ROLE_PLAN_SHA = '00fe47550be2140001e3d158b045ff80ff16262cf21970773d76617a03d1eb69'
ENGINE_SHA = 'ed307e29ccb15b857749334da2b23e04021c6299849050d9f81d0cc7af6602e4'
MODULES = ('camera-order-raw.js', 'android-camera-order-frida.js', 'read-active-camera-clock.js',
           'same-camera-submission.js', 'capture-camera-witness.js', 'camera-witness-frida.js',
           'active-clock-pins.json', 'matrix-window-pins.json')
ANCHOR = b'  rpc.exports.mvruntimeprobe = function (options) {\n'


def exact(path, digest):
    data = path.read_bytes()
    if sha256(data).hexdigest() != digest:
        raise ValueError(f'original source hash differs for {path.name}')
    return data


def compose(base, plan_path, discovery_path, role_presence=None):
    source = exact(base, ORIGINAL_SHA)
    plan = loads(exact(plan_path, ROLE_PLAN_SHA))
    android = plan['platforms']['android']
    inputs = {'chartId': plan['chartId'], 'trackPath': plan['trackPath'], 'unitySha256': ENGINE_SHA,
              'timelineSHA256': android['timelineSHA256'], 'stageModelSHA256': android['stageModel']['sha256'],
              'stageEffectSHA256': android['stageEffect']['sha256'], 'cues': android['cueAnchors'],
              'roles': android['sourceRoles']}
    if role_presence is not None:
        from camera_witness_role_presence import load_plan
        pins = {key: inputs[key] for key in ('chartId', 'unitySha256', 'timelineSHA256', 'stageModelSHA256', 'stageEffectSHA256')}
        schedules = load_plan(role_presence, {'platform': 'android', **pins}, android['cueAnchors'])
        inputs['rolePresence'] = list(schedules.values())
    discovery = discovery_path.read_bytes()
    token = b'__DISPLAY01_PLAN__'
    if source.count(ANCHOR) != 1 or discovery.count(token) != 1:
        raise ValueError('discovery source anchor must be unique')
    declaration = dumps(inputs, separators=(',', ':')).encode('utf8')
    modules = []
    for name in MODULES:
        value = (ROOT / name).read_text()
        if name.endswith('.json'):
            value = 'module.exports = ' + dumps(loads(value), separators=(',', ':')) + ';'
        modules.append(f'{dumps("./" + name)}:(module,exports,require)=>{{\n{value}\n}}')
    prefix = ''';(function(){
const factories={
'''+',\n'.join(modules)+'''
};
const cache=Object.create(null);
function require(id) {
  if (!Object.prototype.hasOwnProperty.call(factories,id)) throw Error("unknown witness module "+id);
  if (!(id in cache)) {
    const module={exports:{}};
    cache[id]=module;
    factories[id](module,module.exports,require);
  }
  return cache[id].exports;
}
globalThis.AndroidCameraWitness=require("./camera-witness-frida.js");
}());
'''
    expanded = discovery.replace(token, declaration) + b'\n' + (ROOT / 'witness-rpc.js').read_bytes() + b'\n'
    return prefix.encode('utf8') + source.replace(ANCHOR, expanded + ANCHOR, 1), inputs


if __name__ == '__main__':
    cli = ArgumentParser(description=__doc__)
    for name in ('base', 'role-plan', 'discovery', 'out'):
        cli.add_argument('--' + name, required=True, type=Path)
    cli.add_argument('--role-presence', type=Path)
    args = cli.parse_args()
    agent, plan = compose(args.base, args.role_plan, args.discovery, args.role_presence)
    with args.out.open('xb') as output:
        output.write(agent)
    print(dumps({'agentSHA256': sha256(agent).hexdigest(), 'bytes': len(agent), 'engineSHA256': plan['unitySha256'],
                 'liveRuntimeTested': False}))
