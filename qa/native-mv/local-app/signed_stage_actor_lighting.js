  // These functions run inside the existing original-engine observer closure.
  function locateActorLighting(ctx, member) {
    var root = member && resolvePath(ctx, member.root);
    if (!alive(root)) return null;
    var mesh = H.findClass("UnityEngine.SkinnedMeshRenderer", true);
    var renderers = componentsInChildren(ctx, root, mesh, 48);
    if (renderers.total > 48) return null;
    var source = {memberId: member.memberId, suitId: member.suitId, draws: []};
    var materialClass = "UnityEngine.Material", rendererClass = "UnityEngine.Renderer";
    for (var index = 0; index < renderers.length; index++) {
      var renderer = renderers[index];
      if (!alive(renderer)) continue;
      var slots = items(inv(ctx, rendererClass, "get_sharedMaterials", renderer), 16);
      if (slots.total > 16) continue;
      for (var slot = 0; slot < slots.length; slot++) {
        var material = slots[slot];
        if (!alive(material)) continue;
        var shader = refValue(inv(ctx, materialClass, "get_shader", material));
        if (alive(shader) && nameOf(ctx, shader) === "AS/Member") {
          var isBody = stripName(nameOf(ctx, renderer)) === "Body" || /_body$/.test(stripName(nameOf(ctx, material)));
          source.draws.push({renderer: renderer, material: material, slot: slot, isBody: isBody});
        }
      }
    }
    if (!source.draws.length) return null;
    source.draws.sort(function (a, b) { return Number(b.isBody) - Number(a.isBody); });
    var controllers = [["ambient", "LiveCoreMemberAmbient"], ["rim", "LiveCoreMemberRimlight"]];
    source.references = {};
    controllers.forEach(function (pair) {
      var klass = cls(ctx, pair[1]);
      if (!klass) return;
      var components = componentsInChildren(ctx, root, klass, 16);
      if (components.total > 16) return;
      source.references[pair[0]] = components.filter(alive).reduce(function (ids, component) {
        return ids.concat(materialIdsOf(fv(component, "materials")));
      }, []);
    });
    return source;
  }

  function readActorLighting(ctx, source) {
    var materialClass = "UnityEngine.Material", rendererClass = "UnityEngine.Renderer";
    var propertyBlock = "UnityEngine.Renderer::HasPropertyBlock";
    var canReadPropertyBlock = icallResolvable(propertyBlock);
    var properties = {
      _AmbientColor: "GetColor", _TintColor: "GetColor", _RimlightColor: "GetColor",
      _RimlightDirection: "GetVector", _RimglightIntensity: "GetFloat", _RimglightPower: "GetFloat",
    };
    var out = {memberId: source.memberId, suitId: source.suitId, visibleMaterials: []}, seen = {};
    for (var index = 0; index < source.draws.length && out.visibleMaterials.length < 2; index++) {
      var draw = source.draws[index];
      if (!alive(draw.renderer) || !activeGo(ctx, draw.renderer) ||
          inv(ctx, rendererClass, "get_enabled", draw.renderer) !== true ||
          inv(ctx, rendererClass, "get_isVisible", draw.renderer) !== true) continue;
      var shared = items(inv(ctx, rendererClass, "get_sharedMaterials", draw.renderer), 16);
      var material = shared[draw.slot];
      if (!alive(material) || !alive(draw.material) || iid(material) !== iid(draw.material) || seen[iid(material)]) continue;
      var id = iid(material), controllerMatches = {};
      seen[id] = true;
      Object.keys(source.references).forEach(function (role) {
        controllerMatches[role] = source.references[role].includes(id);
      });
      var row = {materialId: id, rendererId: iid(draw.renderer), materialSlot: draw.slot,
        shader: "AS/Member", body: draw.isBody, controllerMatches: controllerMatches,
        hasPropertyBlock: canReadPropertyBlock ? ic(ctx, propertyBlock, draw.renderer) : null, properties: {}};
      Object.keys(properties).forEach(function (name) {
        var property = propertyId(ctx, name), method = properties[name];
        if (!inv(ctx, materialClass, "HasProperty", material, [property])) return;
        var value = inv(ctx, materialClass, method, material, [property]);
        row.properties[name] = method === "GetFloat" ? num(ctx, value, "actorLighting." + name, 7) :
          raw(ctx, value, 4, "actorLighting." + name, 7);
      });
      out.visibleMaterials.push(row);
    }
    return out.visibleMaterials.length ? out : null;
  }
