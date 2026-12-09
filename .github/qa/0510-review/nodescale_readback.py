"""Add a read-only LiveCoreMemberNodeScaling witness to the pinned signed Unity readback.

Nothing here writes to the game: the witness only reads fields and calls Transform getters and
Transform.Find. Every number comes from the device's own components, so the comparison needs no
fitted constant (see nodescale_compare.py).
"""

from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
import re

from editor_transport_qa import ensure
import signed_original_post_observer as observer
from camera_readback import ANCHOR as CAMERA_ANCHOR, MATRICES, OBSERVER_SHA256


RETURN_ANCHOR = 'return {clock:readClock(ctx,directors), directorDuration:'
HELPER_ANCHOR = '  rpc.exports.signedstagepost = function () {'
NODE_NAME = re.compile(r'[A-Za-z0-9_]{1,48}')
WITNESS = r'''
  function qaNodeVec(ctx, value, count, path) {
    try { return raw(ctx, value, count, path, 9); } catch (_) { return null; }
  }
  function qaNodeTransform(ctx, tr, path) {
    var T = "UnityEngine.Transform";
    function read(name, count) {
      return g(ctx, T, "get_" + name, tr, function (v) { return qaNodeVec(ctx, v, count, path + "." + name); });
    }
    return {localScale:read("localScale", 3), localPosition:read("localPosition", 3),
      localRotation:read("localRotation", 4), position:read("position", 3), lossyScale:read("lossyScale", 3)};
  }
  function qaNodeEntry(ctx, entry, path) {
    if (!isObj(entry)) return null;
    var target = fv(entry, "target"), tr = alive(target) ? trOf(ctx, target) : null;
    return {node:tr ? stripName(nameOf(ctx, tr)) : null, targetId:tr ? iid(tr) : null,
      origin:qaNodeVec(ctx, fv(entry, "originValue"), 3, path + ".origin"),
      scaled:qaNodeVec(ctx, fv(entry, "scaledValue"), 3, path + ".scaled"),
      now:tr ? qaNodeTransform(ctx, tr, path + ".now") : null};
  }
  function qaNodeScale() {
    var ctx = new Ctx("frame", {budget:{soft:700,hard:1500}}), T = "UnityEngine.Transform";
    var scalers = instances(ctx, cls(ctx, "LiveCoreMemberNodeScaling"), 32);
    return memberList(ctx).map(function (member) {
      var row = {slot:member.slot, memberId:member.memberId, suitId:member.suitId, components:[], pivots:{}};
      scalers.forEach(function (scaling) {
        var path = pathInfo(ctx, scaling).path;
        if (!path || (path !== member.root && path.indexOf(member.root + "/") !== 0)) return;
        var moveTr = null;
        function entryOf(entry, path) {
          var record = qaNodeEntry(ctx, entry, path);
          if (record && record.node === "Move" && moveTr === null) moveTr = trOf(ctx, fv(entry, "target"));
          return record;
        }
        var c = {active:activeGo(ctx, scaling),
          enabled:g(ctx, "UnityEngine.Behaviour", "get_enabled", scaling, bool),
          heightScale:num(ctx, fv(scaling, "heightScale"), "nodeScale.heightScale", 9)};
        ["moveScaleValue", "movePositionScaleValue", "moveRotationScaleValue"].forEach(function (name) {
          c[name] = entryOf(fv(scaling, name), "nodeScale." + name);
        });
        ["scaleValues", "positionValues", "rotationValues"].forEach(function (name) {
          c[name] = items(fv(scaling, name), 24).map(function (entry, index) {
            return entryOf(entry, "nodeScale." + name + "[" + index + "]");
          });
        });
        if (moveTr) {
          var hips = refValue(inv(ctx, T, "Find", moveTr, [Il2Cpp.string("Hips_Position")]));
          c.move = qaNodeTransform(ctx, moveTr, "nodeScale.move");
          c.hipsPosition = hips ? qaNodeTransform(ctx, hips, "nodeScale.hipsPosition") : null;
        }
        row.components.push(c);
      });
      try {
        var model = memberRoot(ctx, member);
        if (model && model.manager) ["Hips", "Head"].forEach(function (name) {
          var found = fieldAny(model.manager, backingNames(name.toLowerCase()));
          if (found && alive(found.value))
            row.pivots[name] = qaNodeTransform(ctx, trOf(ctx, found.value), "nodeScale.pivot" + name);
        });
      } catch (_) {}
      return row;
    });
  }
'''


def _numeric_tree_with_node_names(original):
    def numeric_tree(value):
        # Keep only bone names that look like Unity identifiers; every other string still goes through
        # the pinned numeric filter (which recurses through this wrapper).
        if isinstance(value, dict) and isinstance(value.get('node'), str) and NODE_NAME.fullmatch(value['node']):
            return {'node': value['node'], **original({k: v for k, v in value.items() if k != 'node'})}
        return original(value)
    return numeric_tree


@contextmanager
def observe(device, worker, apk, toolkit, executable):
    source = Path(observer.__file__).read_bytes()
    agent = observer.AGENT
    ensure(sha256(source).hexdigest() == OBSERVER_SHA256 and agent.count(CAMERA_ANCHOR) == 1
           and agent.count(RETURN_ANCHOR) == 1 and agent.count(HELPER_ANCHOR) == 1,
           'The exact existing signed read-only observer changed')
    patched = agent.replace(CAMERA_ANCHOR, MATRICES, 1)
    patched = patched.replace(HELPER_ANCHOR, WITNESS + HELPER_ANCHOR, 1)
    patched = patched.replace(RETURN_ANCHOR, 'return {nodeScale:qaNodeScale(), ' + RETURN_ANCHOR[len('return {'):], 1)
    original_tree = observer.numeric_tree
    observer.AGENT = patched
    observer.numeric_tree = _numeric_tree_with_node_names(original_tree)
    try:
        with observer.observe(device, worker, apk, toolkit, executable) as read:
            yield read
    finally:
        observer.AGENT = agent
        observer.numeric_tree = original_tree
