  // Same-member MV QA only: appended after the registered standalone observer in a disposable bundle.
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
