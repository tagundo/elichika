  // Member-lighting MV QA only (derived from .github/qa/same-member/same_member_observer.js): appended after the
  // registered standalone observer in a disposable bundle.
  // samemembermaterials reads, per performer, the material instance IDs its renderers hold.
  // samememberarm counts managed exception constructors (type, message, libil2cpp offsets); it changes nothing.
  var sameMemberWatch = null, sameMemberListeners = [];

  function sameMemberRoot(ctx, member) {
    var tr = trOf(ctx, member.object), wanted = "Member" + member.slot, guard = 0, cursor = tr;
    while (isObj(cursor) && guard++ < 16) {
      if (nameOf(ctx, cursor) === wanted) return cursor;
      cursor = refValue(inv(ctx, "UnityEngine.Transform", "get_parent", cursor, []));
    }
    return tr;
  }

  rpc.exports.samemembermaterials = function () {
    requireReady();
    return H.onMain(function () {
      var ctx = new Ctx("full", {}), out = {scene: H.metadata().scene, members: []};
      if (out.scene !== "LiveMv" && out.scene !== "LiveMvCore") return out;
      var R = H.findClass("UnityEngine.Renderer", true);
      memberList(ctx).forEach(function (member) {
        var row = {slot: member.slot, formationPosition: member.formationPosition, memberId: member.memberId,
                   suitId: member.suitId, path: member.info && member.info.path, renderers: 0, materials: [], names: []};
        try {
          var root = sameMemberRoot(ctx, member);
          row.rootPath = pathInfo(ctx, root).path;
          row.rootId = goIid(ctx, root);
          var renderers = componentsInChildren(ctx, root, R, 160);
          row.renderers = renderers.length;
          row.renderersTotal = renderers.total;
          renderers.forEach(function (renderer) {
            items(inv(ctx, "UnityEngine.Renderer", "get_sharedMaterials", renderer, []), 8).forEach(function (material) {
              if (!alive(material)) return;
              var id = iid(material);
              if (row.materials.indexOf(id) >= 0) return;
              row.materials.push(id);
              if (row.names.length < 32) row.names.push(nameOf(ctx, material));
            });
          });
        } catch (error) { row.error = String(error && error.message || error).slice(0, 160); }
        out.members.push(row);
      });
      out.cost = ctx.cost();
      return out;
    });
  };

  rpc.exports.samememberarm = function () {
    requireReady();
    if (sameMemberWatch) return {armed: sameMemberListeners.length, again: true};
    sameMemberWatch = {armedAt: Date.now(), hooks: 0, total: 0, byType: {}, events: [], hookErrors: []};
    var binary = Process.findModuleByName("libil2cpp.so"), unity = Process.findModuleByName("libunity.so");
    var klass = H.findClass("System.Exception", true);
    if (!binary || !klass) return {armed: 0, reason: !binary ? "no libil2cpp" : "no System.Exception"};
    sameMemberWatch.il2cppBase = binary.base.toString();
    function frame(pc) {
      if (pc.compare(binary.base) >= 0 && pc.compare(binary.base.add(binary.size)) < 0)
        return "il2cpp+0x" + pc.sub(binary.base).toString(16);
      if (unity && pc.compare(unity.base) >= 0 && pc.compare(unity.base.add(unity.size)) < 0)
        return "unity+0x" + pc.sub(unity.base).toString(16);
      return "other";
    }
    klass.methods.filter(function (method) {
      return method.name === ".ctor" && !method.virtualAddress.isNull();
    }).forEach(function (method) {
      var takesMessage = method.parameterCount >= 1 && method.parameters[0].type.name === "System.String";
      try {
        sameMemberListeners.push(Interceptor.attach(method.virtualAddress, {onEnter: function (args) {
          var watch = sameMemberWatch;
          if (!watch || watch.total >= 100000) return;
          watch.total++;
          var type = "?";
          try { type = klassName(new Il2Cpp.Object(args[0]).class); } catch (_) {}
          watch.byType[type] = (watch.byType[type] || 0) + 1;
          if (watch.events.length >= 60 || watch.byType[type] > 8) return;
          var event = {t: Date.now(), type: type, thread: Process.getCurrentThreadId(), ctor: method.parameterCount};
          if (takesMessage && !args[1].isNull()) {
            try { event.message = String(new Il2Cpp.String(args[1]).content).slice(0, 400); } catch (_) {}
          }
          try {
            event.frames = Thread.backtrace(this.context, Backtracer.ACCURATE).slice(0, 28).map(frame);
          } catch (_) {
            try { event.fuzzyFrames = Thread.backtrace(this.context, Backtracer.FUZZY).slice(0, 28).map(frame); } catch (_) {}
          }
          watch.events.push(event);
        }}));
        sameMemberWatch.hooks++;
      } catch (error) {
        sameMemberWatch.hookErrors.push(String(error && error.message || error).slice(0, 120));
      }
    });
    return {armed: sameMemberWatch.hooks, il2cppBase: sameMemberWatch.il2cppBase};
  };

  rpc.exports.samememberexceptions = function () {
    sameMemberListeners.forEach(function (listener) { try { listener.detach(); } catch (_) {} });
    sameMemberListeners = [];
    if (sameMemberWatch) sameMemberWatch.readAt = Date.now();
    return sameMemberWatch;
  };

  // Member-lighting QA only. The helper functions are local (hidden) symbols of libfovmod.so; the watcher
  // passes their offsets and code bytes from the build receipt, and nothing is called unless the bytes match.
  // lightingstatus copies the MV adapter's status (amv_game_get_status, read-only).
  // lightingarm runs amv_game_try_bind_loaded, the data-only bind that the in-game "Export MP4" panel runs first.
  // lightingmaterials reads, per performer, each material's shader name, render queue and keywords.
  function lightingFunction(pin, returns, args) {
    var module = Process.findModuleByName("libfovmod.so");
    if (!module) throw new Error("libfovmod.so is not loaded");
    var address = module.base.add(ptr(pin.offset)), want = String(pin.bytes);
    var bytes = new Uint8Array(address.readByteArray(want.length / 2)), seen = "";
    for (var i = 0; i < bytes.length; i++) seen += ("0" + bytes[i].toString(16)).slice(-2);
    if (seen !== want) throw new Error("code bytes differ at " + pin.offset + ": " + seen);
    return {fn: new NativeFunction(address, returns, args), module: module};
  }

  rpc.exports.lightingstatus = function (pin) {
    var found = lightingFunction(pin, "void", ["pointer"]), status = Memory.alloc(16384);
    found.fn(status);
    return {installed: status.readU32(), ready: status.add(4).readU32(), active: status.add(8).readU32(),
            region: status.add(12).readU32(), phase: status.add(560).readCString(80),
            failure: status.add(640).readCString(256), modulePath: found.module.path, moduleSize: found.module.size};
  };

  rpc.exports.lightingarm = function (pin) {
    return {result: lightingFunction(pin, "int", []).fn(), at: Date.now()};
  };

  rpc.exports.lightingmaterials = function () {
    requireReady();
    return H.onMain(function () {
      var ctx = new Ctx("full", {}), out = {scene: H.metadata().scene, members: [], at: Date.now()};
      if (out.scene !== "LiveMv" && out.scene !== "LiveMvCore") return out;
      var R = H.findClass("UnityEngine.Renderer", true);
      memberList(ctx).forEach(function (member) {
        var row = {slot: member.slot, formationPosition: member.formationPosition, memberId: member.memberId,
                   suitId: member.suitId, renderers: 0, materials: [], shaders: {}};
        try {
          var root = sameMemberRoot(ctx, member), seen = {};
          row.rootPath = pathInfo(ctx, root).path;
          var renderers = componentsInChildren(ctx, root, R, 200);
          row.renderers = renderers.length;
          row.renderersTotal = renderers.total;
          renderers.forEach(function (renderer) {
            var rendererPath = pathInfo(ctx, renderer).path;
            items(inv(ctx, "UnityEngine.Renderer", "get_sharedMaterials", renderer, []), 16).forEach(function (material) {
              if (!alive(material)) return;
              var summary = materialSummary(ctx, material);
              if (seen[summary.instanceId]) return;
              seen[summary.instanceId] = true;
              row.shaders[summary.shader] = (row.shaders[summary.shader] || 0) + 1;
              if (row.materials.length < 48)
                row.materials.push({id: summary.instanceId, name: summary.name, shader: summary.shader,
                                    queue: summary.renderQueue, keywords: summary.keywords, renderer: rendererPath});
            });
          });
        } catch (error) { row.error = String(error && error.message || error).slice(0, 200); }
        out.members.push(row);
      });
      out.cost = ctx.cost();
      return out;
    });
  };
