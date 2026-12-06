  // Optional read-only diagnostics inside the signed original-engine QA observer.
  function locateNativeSkirt(ctx, member, live) {
    if (!member || member.memberId !== 9 || !alive(member.object) || !alive(live)) return null;
    var group = refValue(H.call(live, "get_MemberManager"));
    var manager = refValue(H.call(member.object, "GetSwingBoneManager"));
    if (!alive(group) || !alive(manager)) return null;
    var memberObjects = items(H.call(group, "get_Members"), 2);
    if (memberObjects.total !== 1 || memberObjects.length !== 1 ||
        !alive(memberObjects[0]) || iid(memberObjects[0]) !== iid(member.object)) return null;

    var knees = items(H.call(manager, "get_KneeTrans"), 2);
    if (knees.total !== 2 || knees.length !== 2 || !knees.every(alive)) return null;
    var kneeNames = knees.map(function (knee) { return nameOf(ctx, knee); });
    if (kneeNames[0] !== "LeftUpLeg" || kneeNames[1] !== "RightUpLeg") return null;

    var root = resolvePath(ctx, member.root);
    var boneClass = cls(ctx, "SwingBone");
    if (!alive(root) || !boneClass) return null;
    var components = componentsInChildren(ctx, root, boneClass, 32);
    if (components.total > 32) return null;
    var expected = {SkirtA1_Dyna:7, SkirtE1_Dyna:3, LeftSkirtB1_Dyna:1, LeftSkirtC1_Dyna:1,
      LeftSkirtD1_Dyna:1, RightSkirtB1_Dyna:2, RightSkirtC1_Dyna:2, RightSkirtD1_Dyna:2};
    var skirt = {};
    components.forEach(function (component) {
      if (!alive(component)) return;
      var name = nameOf(ctx, component);
      if (!Object.prototype.hasOwnProperty.call(expected, name) || skirt[name]) return;
      var pivot = trOf(ctx, component), tip = refValue(fv(component, "child"));
      if (!alive(pivot) || !alive(tip)) return;
      var mask = Number(H.call(component, "get_SkirtData"));
      if (mask !== expected[name]) return;
      skirt[name] = {pivot:pivot, tip:tip, mask:mask};
    });
    if (Object.keys(skirt).length !== 8) return null;
    var hips = refValue(inv(ctx, "UnityEngine.Transform", "get_parent", knees[0]));
    if (!alive(hips) || nameOf(ctx, hips) !== "Hips") return null;
    return {
      memberId: member.memberId, suitId: member.suitId, group:group, manager: manager,
      knees:knees, kneeNames:kneeNames, hips:hips, skirt:skirt, sampleCount:0, lastSeconds:-100
    };
  }

  function readNativeSkirt(ctx, source, seconds) {
    // Keep the native sampling lightweight and detached from the primary opening proof.
    if (!source || source.sampleCount >= 14 || seconds < 80.4 || seconds > 82.0 ||
        seconds - source.lastSeconds < 0.10 || !alive(source.group) || !alive(source.manager)) return null;
    source.sampleCount++;
    source.lastSeconds = seconds;
    var transformClass = "UnityEngine.Transform";
    var position = function (tr, name) {
      return g(ctx, transformClass, "get_position", tr, function (value) { return raw(ctx,value,3,name,7); });
    };
    var rotation = function (tr, method, name) {
      return g(ctx, transformClass, method, tr, function (value) { return raw(ctx,value,4,name,7); });
    };
    var bones = {};
    Object.keys(source.skirt).sort().forEach(function (name) {
      var pair = source.skirt[name];
      if (!alive(pair.pivot) || !alive(pair.tip)) return;
      bones[name] = {mask:pair.mask, pivot:position(pair.pivot, name + ".pivot"),
        tip:position(pair.tip, name + ".tip"), localRotation:rotation(pair.pivot, "get_localRotation", name + ".rotation")};
    });
    if (Object.keys(bones).length !== 8 || !source.knees.every(alive) || !alive(source.hips)) return null;
    return {memberId:source.memberId, suitId:source.suitId,
      liveSafeSwingBone:H.call(source.group, "GetSkirtSafeMode") === true,
      costumeSkirtSafeDisabled:H.call(source.manager, "get_SkirtsafeDisable") === true,
      knees:source.knees.map(function (knee, index) {
        var name = source.kneeNames[index];
        return {name:name, position:position(knee,name), rotation:rotation(knee,"get_rotation",name)};
      }),
      hips:{position:position(source.hips,"Hips"), rotation:rotation(source.hips,"get_rotation","Hips")},
      bones:bones
    };
  }
