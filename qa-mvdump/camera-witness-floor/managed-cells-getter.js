// The reflected read suppresses field resolution errors as well as real nulls.
// For the pinned Android model only, the original getter reads the same field.
function readOwnedNativeMusicCells(model) {
  const reflected = mvReadField(model, "managedCells");
  if (exists(reflected)) return reflected;
  try {
    if (Process.arch !== "arm64" ||
        fullType(model) !== "LLAS.Components.UI.ProductMusicScrollModel") return null;
    const vertical = model.class.parent;
    const base = vertical.parent;
    if (vertical.type.name !== "Jigbox.Components.ScrollSelectModelVertical" ||
        base.type.name !== "Jigbox.Components.ScrollSelectModelBase") return null;
    const getter = base.tryMethod("get_ManagedCells", 0);
    if (!getter || getter.name !== "get_ManagedCells" || getter.isStatic !== false ||
        getter.parameterCount !== 0 || !getter.class.handle.equals(base.handle)) return null;
    const returnType = getter.returnType.name;
    if (returnType !== "System.Collections.Generic.List<Jigbox.IndexedRectTransform>" &&
        returnType !== "System.Collections.Generic.List`1<Jigbox.IndexedRectTransform>") return null;
    const module = Il2Cpp.module;
    if (module.name !== "libil2cpp.so") return null;
    const address = module.base.add(0x2f13a54);
    const range = Process.findRangeByAddress(address);
    if (!range || !range.protection.includes("x") || !range.protection.includes("r") ||
        address.add(8).compare(module.base.add(module.size)) > 0 ||
        address.add(8).compare(range.base.add(range.size)) > 0 ||
        address.readU32() !== 0xf9402000 || address.add(4).readU32() !== 0xd65f03c0) return null;
    // This exact two-instruction getter uses only x0 and touches no other state.
    // The bridge's address accessor can initialize Reflection.Module lazily.
    const read = new NativeFunction(address, "pointer", ["pointer"]);
    const reference = read(model.handle);
    return reference.isNull() ? null : new Il2Cpp.Object(reference);
  } catch (_) {
    return null;
  }
}
