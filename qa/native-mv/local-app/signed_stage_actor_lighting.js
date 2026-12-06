  // These functions run inside the existing original-engine observer closure.
  function locateActorLighting(ctx, member, exactShaders) {
    var root = member && resolvePath(ctx, member.root);
    if (!alive(root)) return null;
    var mesh = H.findClass("UnityEngine.SkinnedMeshRenderer", true);
    var renderers = componentsInChildren(ctx, root, mesh, 48);
    if (renderers.total > 48) return null;
    var source = {memberId: member.memberId, suitId: member.suitId, draws: []};
    var expected = exactShaders || ["AS/Member"];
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
        var shaderName = alive(shader) ? nameOf(ctx, shader) : null;
        if (expected.includes(shaderName)) {
          var rendererName = stripName(nameOf(ctx, renderer)), materialName = stripName(nameOf(ctx, material));
          var part = /^body$/i.test(rendererName) || /_body$/i.test(materialName) ? "Body" :
            /^head$/i.test(rendererName) || /_head$/i.test(materialName) ? "Head" : null;
          source.draws.push({renderer: renderer, material: material, slot: slot, part: part, shader: shader});
        }
      }
    }
    if (!source.draws.length) return null;
    source.draws.sort(function (a, b) { return Number(b.part !== null) - Number(a.part !== null); });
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
    var properties = {
      _AmbientColor: "GetColor", _TintColor: "GetColor", _RimlightColor: "GetColor",
      _RimlightDirection: "GetVector", _RimglightIntensity: "GetFloat", _RimglightPower: "GetFloat",
      _CHEEK: "GetFloat", _CheekIntensity: "GetFloat", _CheekTexArrayIndex: "GetFloat",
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
      var shader = refValue(inv(ctx, materialClass, "get_shader", material));
      if (!alive(shader) || !alive(draw.shader) || iid(shader) !== iid(draw.shader)) continue;
      var id = iid(material), controllerMatches = {};
      seen[id] = true;
      Object.keys(source.references).forEach(function (role) {
        controllerMatches[role] = source.references[role].includes(id);
      });
      var keywords = g(ctx, materialClass, "get_shaderKeywords", material, function (value) {
        return items(value, 32).map(str);
      });
      if (!draw.passes) {
        var passes = {mainPassIndex: null, passCount: null, namedMainPass: null};
        try { passes.mainPassIndex = num(ctx, H.call(material, "FindPass", [Il2Cpp.string("MAIN")]), "mainPassIndex"); } catch (_) {}
        try { passes.passCount = num(ctx, H.call(material, "get_passCount"), "passCount"); } catch (_) {}
        if (passes.passCount > 0 && passes.passCount <= 16) {
          try {
            passes.namedMainPass = Array.from({length: passes.passCount}, function (_, pass) {
              return str(H.call(material, "GetPassName", [pass]));
            }).includes("MAIN");
          } catch (_) {}
        }
        draw.passes = passes;
      }
      var row = {materialId: id, rendererId: iid(draw.renderer), materialSlot: draw.slot,
        shader: nameOf(ctx, shader), shaderSupported: H.call(shader, "get_isSupported") === true,
        part: draw.part, controllerMatches: controllerMatches, properties: {}, textures: {},
        passes: draw.passes, usesCheek: keywords && (keywords.includes("_CHEEK") || keywords.includes("_CHEEK_ON"))};
      if (!draw.mesh) {
        var mesh = refValue(g(ctx, "UnityEngine.SkinnedMeshRenderer", "get_sharedMesh", draw.renderer));
        draw.mesh = {meshAsset: null, vertexCount: null};
        if (alive(mesh)) {
          draw.mesh.meshAsset = stripName(nameOf(ctx, mesh));
          try { draw.mesh.vertexCount = num(ctx, H.call(mesh, "get_vertexCount"), "actorMeshVertexCount"); } catch (_) {}
        }
      }
      row.mesh = draw.mesh;
      row.materialAsset = stripName(nameOf(ctx, material));
      Object.keys(properties).forEach(function (name) {
        var property = propertyId(ctx, name), method = properties[name];
        if (!inv(ctx, materialClass, "HasProperty", material, [property])) return;
        var value = inv(ctx, materialClass, method, material, [property]);
        row.properties[name] = method === "GetFloat" ? num(ctx, value, "actorLighting." + name, 7) :
          raw(ctx, value, 4, "actorLighting." + name, 7);
      });
      ["_MainTex", "_CheekTex"].forEach(function (name) {
        var property = propertyId(ctx, name);
        if (!inv(ctx, materialClass, "HasProperty", material, [property])) return;
        var texture = refValue(inv(ctx, materialClass, "GetTexture", material, [property]));
        if (alive(texture)) row.textures[name] = {name: nameOf(ctx, texture),
          width: inv(ctx, "UnityEngine.Texture", "get_width", texture), height: inv(ctx, "UnityEngine.Texture", "get_height", texture)};
      });
      out.visibleMaterials.push(row);
    }
    return out.visibleMaterials.length ? out : null;
  }

  function readDirectionalCamera(ctx, camera) {
    var cameraClass = "UnityEngine.Camera";
    return {projection: g(ctx, cameraClass, "get_projectionMatrix", camera, function (value) {
      return raw(ctx, value, 16, "directional.projection", 9);
    }), worldToCamera: g(ctx, cameraClass, "get_worldToCameraMatrix", camera, function (value) {
      return raw(ctx, value, 16, "directional.worldToCamera", 9);
    })};
  }
