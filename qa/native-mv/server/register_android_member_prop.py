"""Register a prepared original hand accessory in a disposable GL Android fixture."""

import argparse
from contextlib import closing, contextmanager
import json
import math
from pathlib import Path
from tempfile import NamedTemporaryFile

import UnityPy

import database_maintenance
from member_prop_hierarchy import _children, _prefab, _tree
from member_prop_registration import _checked, _prop_key, _shader_packs
import mv_studio_manage as manage
import mv_studio_native_assets as native
from original_before_mod_fixture import digest, require
from prepare_member_prop import _COVERAGE, _MAX_STOCK_BYTES, _digest, _json_bytes, _profile, _read
from webtools.core import mv_native_cache, mv_studio_game


_SCHEMA = "elichika.android-native-member-prop-verification/1"
_CATALOG = "asset_a_en"
_RENDERERS = {"MeshRenderer", "SkinnedMeshRenderer"}


def _material(material):
    tree = _tree(material)
    diffuse = dict(tree["m_SavedProperties"]["m_TexEnvs"])["_MainTex"]["m_Texture"]
    require(diffuse["m_FileID"] == 0, "The prepared hand accessory needs a local diffuse texture.")
    image = material.assets_file.objects[diffuse["m_PathID"]].read().image.convert("RGBA")
    return {"name": tree["m_Name"], "diffuseSha256": _digest(image.tobytes()), "size": list(image.size)}


def _draw(node, path, kind, obj, root):
    render = obj.read()
    if kind == "SkinnedMeshRenderer":
        mesh = render.m_Mesh.deref()
        transforms = [bone.deref() for bone in render.m_Bones]
        require(render.m_RootBone.m_FileID == 0 and render.m_RootBone.m_PathID == root.path_id
                and all(transform.assets_file is obj.assets_file and transform.type.name == "Transform"
                        for transform in transforms),
                "A prepared hand accessory has an unresolved native skin joint.")
    else:
        mesh = node["MeshFilter"].read().m_Mesh.deref()
        transforms = []
    native_mesh = _tree(mesh)
    vertices = native_mesh["m_VertexData"]
    require(render.m_Enabled and mesh.assets_file is obj.assets_file and vertices["m_VertexCount"] > 0
            and len(render.m_Materials) == len(native_mesh["m_SubMeshes"])
            and all(slot["topology"] == 0 and slot["indexCount"] % 3 == 0 for slot in native_mesh["m_SubMeshes"])
            and len(native_mesh["m_BindPose"]) == len(transforms) and (bool(transforms) == (kind == "SkinnedMeshRenderer")),
            "The prepared hand accessory has an inconsistent render binding.")
    return {"path": path, "renderer": kind, "rendererPathId": obj.path_id, "meshPathId": mesh.path_id,
            "vertices": vertices["m_VertexCount"], "triangles": sum(slot["indexCount"] // 3 for slot in native_mesh["m_SubMeshes"]),
            "vertexSha256": _digest(bytes(vertices["m_DataSize"])), "triangleSha256": _digest(bytes(native_mesh["m_IndexBuffer"])),
            "skinBones": [transform.read().m_GameObject.read().m_Name for transform in transforms],
            "skinBonePathIds": [transform.path_id for transform in transforms],
            "inverseBindSha256": _digest(_json_bytes(native_mesh["m_BindPose"])),
            "materials": [_material(ref.deref()) for ref in render.m_Materials]}


def _accessory(raw, settings):
    env = UnityPy.load(raw)
    _, _, _, _, model = _prefab(env, settings["member"])
    for name in settings["socket"].split("/"):
        model = _children(model)[name]
    root = _children(model)["ElichikaHandProp"]
    tree = _tree(root)
    for key, field, axes in (("translation", "m_LocalPosition", "xyz"), ("rotation", "m_LocalRotation", "xyzw"),
                             ("scale", "m_LocalScale", "xyz")):
        require(all(math.isclose(tree[field][axis], wanted, rel_tol=0., abs_tol=1e-6)
                    for axis, wanted in zip(axes, settings["grip"][key])),
                "The prepared hand accessory differs from its calibrated grip.")
    pending = [(root, "")]
    draws, visited = [], set()
    while pending:
        transform, prefix = pending.pop()
        require(transform.path_id not in visited and len(visited) < 513, "The prepared prop hierarchy is invalid.")
        visited.add(transform.path_id)
        for name, child in _children(transform).items():
            path = prefix + name
            game = child.read().m_GameObject.read()
            components = {component.type.name: component for row in game.m_Component if (component := row.component.deref())}
            renderers = _RENDERERS & components.keys()
            require(len(renderers) <= 1, "A prepared hand accessory draw has multiple native renderers.")
            for kind in renderers:
                require(game.m_IsActive, "A prepared hand accessory draw is disabled.")
                draws.append(_draw(components, path, kind, components[kind], root))
            pending.append((child, path + "/"))
    require(all(set(draw["skinBonePathIds"]) <= visited for draw in draws), "A prepared prop skin references an outside transform.")
    return sorted(draws, key=lambda draw: draw["path"])


def _prepared(root, profile):
    raw = native.timeline_bytes(_read(root / "member-prop.unity3d", _MAX_STOCK_BYTES))
    coverage = json.loads(_read(root / "coverage.json", 1 << 20))
    names = ("sourceSha256", "textureSha256", "dynamicsSha256", "stockPropSha256", "stockMemberSha256", "socketRestSha256", "avatar", "grip")
    require(isinstance(coverage, dict) and coverage.get("schema") == _COVERAGE
            and coverage.get("nativeBundleSha256") == _digest(raw)
            and all(setting in coverage and coverage[setting] == profile[setting] for setting in names),
            "The prepared hand accessory and the pinned source profile differ.")
    raw, prefab, deps = _checked(raw, "android", profile["member"], profile["socket"])
    draws = _accessory(raw, profile)
    counts = {"draws": len(draws), "skinnedDraws": sum(draw["renderer"] == "SkinnedMeshRenderer" for draw in draws),
              "vertices": sum(draw["vertices"] for draw in draws), "triangles": sum(draw["triangles"] for draw in draws)}
    expected = coverage["binding"]
    require(counts["skinnedDraws"] > 0 and all(expected[name] == count for name, count in counts.items())
            and expected["prefab"] == prefab and expected["member"] == profile["member"] and expected["bone"] == profile["socket"],
            "The prepared accessory geometry differs from its native skin coverage.")
    return raw, prefab, deps, coverage, draws


@contextmanager
def _catalog_transaction(master, android):
    with closing(manage._connect(master, "rw")) as db:
        db.execute(f"ATTACH DATABASE ? AS {_CATALOG}", (android.as_uri() + "?mode=rw",))
        for schema in ("main", _CATALOG):
            require(db.execute(f"PRAGMA {schema}.journal_mode").fetchone()[0] in {"delete", "persist", "truncate"},
                    "Close the private catalog writer before registering the accessory.")
            db.execute(f"PRAGMA {schema}.synchronous=FULL")
        with db:
            db.execute("BEGIN IMMEDIATE")
            yield db


def _check_live(root, fixture, member_key):
    result = mv_studio_game.resolve(root, region="gl", platform="android", language="en",
                                    live_id=fixture["liveId"], asset_id=fixture["assetId"], picker_stage_id=fixture["pickerStageId"],
                                    deck={"deckType": 1}, catalog_path=root / "assets/db/gl")
    model = [(row["memberId"], row["costumeId"], row["model"]["asset"]) for row in result["performers"] if row["model"]]
    require(result["registered"] and result["assetCatalog"] == _CATALOG + ".db"
            and result["timelineKey"] == fixture["timelineKey"] and result["stage"]["id"] == fixture["sceneStageId"]
            and model == [(fixture["memberId"], fixture["suitId"], member_key)] and not result["missing"],
            "The private Android fixture no longer resolves the calibrated member model and original deck.")
    return result


def _stock_package(db, package):
    header = db.execute(f"SELECT * FROM {_CATALOG}.m_asset_package WHERE package_key=?", (package,)).fetchone()
    rows = db.execute(f"SELECT * FROM {_CATALOG}.m_asset_package_mapping WHERE package_key=? ORDER BY pack_name",
                      (package,)).fetchall()
    require(header is not None and header["pack_num"] == len(rows), "The original Android prop live package is incomplete.")
    return dict(header), [dict(row) for row in rows]


def _write_receipt(path, receipt):
    data = _json_bytes(receipt) + b"\n"
    if path.is_file():
        require(_read(path, 1 << 20) == data, "The existing private accessory receipt differs.")
        return
    with NamedTemporaryFile(dir=path.parent) as output:
        output.write(data)
        output.flush()
        path.hardlink_to(output.name)


def register(root, prepared, profile, stock_prop_asset, stock_member_key):
    """Install one native prop in the private fixture's English Android catalog."""
    root = root.resolve(strict=True)
    gl = root / "assets/db/gl"
    master, android = gl / "masterdata.db", gl / (_CATALOG + ".db")
    require((root / "registration.json").is_file() and all(path.is_file() and path.resolve() == path
                                                         and path.stat().st_nlink == 1 for path in (master, android)),
            "Choose the private registered MV fixture with its own Android catalog copies.")
    fixture = json.loads(_read(root / "registration.json", 1 << 20))
    require(isinstance(fixture, dict) and {"liveId", "assetId", "sceneStageId", "pickerStageId", "timelineKey",
                                           "memberId", "suitId", "sourceCatalogSha256"} <= fixture.keys(),
            "Choose an already staged private native MV fixture.")
    raw, prefab, deps, coverage, draws = _prepared(prepared, profile)
    untouched = {path: digest(path) for path in gl.glob("*.db") if path not in {master, android}}
    live_package = f"live:{fixture['assetId']}"
    stock_package = f"live:{stock_prop_asset}"
    with database_maintenance.guard(root):
        current = _check_live(root, fixture, stock_member_key)
        mounted = current["stage"]["props"]
        if mounted is not None:
            require(mv_studio_game.load_asset(root, mounted) == raw,
                    "The private Android fixture already has a different native prop.")
        before = mv_native_cache._catalogue_packs(root, fixture["liveId"], fixture["assetId"], fixture["pickerStageId"],
                                                 master, android, deck_type=1)
        with native.pack_publication(root) as publish, _catalog_transaction(master, android) as db:
            song = manage._load_song(db, fixture["liveId"])
            require(song["asset_id"] == fixture["assetId"] and fixture["assetId"] != stock_prop_asset,
                    "The selected MV is outside the registered private fixture.")
            targets = dict(db.execute("SELECT id,live_prop_skeleton_asset_path FROM m_live_3d_asset WHERE id IN (?,?)",
                                      (fixture["assetId"], stock_prop_asset)))
            require(fixture["assetId"] in targets and targets.get(stock_prop_asset),
                    "The private fixture or original native prop donor is missing.")
            donor = targets[stock_prop_asset]
            rows = db.execute(f"SELECT * FROM {_CATALOG}.live_prop_skeleton WHERE asset_path=?", (donor,)).fetchall()
            require(len(rows) == 1, "The original Android prop donor is missing or ambiguous.")
            template = rows[0]
            category = manage._category(db, _CATALOG, stock_package, template["pack_name"])
            require(category is not None, "The original Android prop is absent from its stock live package.")
            stock_package_before = _stock_package(db, stock_package)
            keys, shader_packs = _shader_packs(db, _CATALOG, donor)
            if mounted is None:
                require(not targets[fixture["assetId"]], "The private MV prop changed during registration.")
                key = _prop_key(db, (_CATALOG,))
                name, size = publish(native.encrypt_bytes(raw))
                manage._insert(db, f"{_CATALOG}.live_prop_skeleton", template, asset_path=key,
                               pack_name=name, head=0, size=size, key1=0, key2=0)
                db.executemany(f"INSERT INTO {_CATALOG}.live_prop_skeleton_dependency (asset_path,dependency) VALUES (?,?)",
                               [(key, shader) for shader in keys])
                manage._rebuild_package(db, _CATALOG, live_package, live_package, set(), [(name, size, category)])
                manage._sync_pack_rows(db, "gl", {name}, schemas=(_CATALOG,))
                db.execute("UPDATE m_live_3d_asset SET live_prop_skeleton_asset_path=? WHERE id=?", (key, fixture["assetId"]))
            else:
                key, name = mounted["asset"], mounted["pack_name"]
                require(targets[fixture["assetId"]] == key and key != donor and name != template["pack_name"]
                        and _shader_packs(db, _CATALOG, key) == (keys, shader_packs)
                        and manage._category(db, _CATALOG, live_package, name) == category,
                        "The existing private accessory binding differs from the prepared native fixture.")
            check = db.execute(f"SELECT * FROM {_CATALOG}.live_prop_skeleton WHERE asset_path=?", (donor,)).fetchone()
            require(dict(check) == dict(template) and _shader_packs(db, _CATALOG, donor) == (keys, shader_packs)
                    and _stock_package(db, stock_package) == stock_package_before,
                    "The private registration changed the original prop or its shader dependencies.")

        selected = _check_live(root, fixture, stock_member_key)
        descriptor = selected["stage"]["props"]
        require(descriptor is not None and descriptor["asset"] == key and descriptor["pack_name"] == name
                and mv_studio_game.load_asset(root, descriptor) == raw,
                "The staged Android MV did not resolve the exact decorated accessory bytes.")
        plan = mv_native_cache._catalogue_packs(root, fixture["liveId"], fixture["assetId"], fixture["pickerStageId"],
                                               master, android, deck_type=1)
        require(name in plan and set(shader_packs) <= plan.keys() and before.keys() <= plan.keys(),
                "The staged Android native startup misses the accessory or a shader dependency.")
        require(untouched == {path: digest(path) for path in untouched}, "The private registration changed another catalog.")
        receipt = {"schema": _SCHEMA, "platform": "android", "locale": "en", "liveId": fixture["liveId"],
                   "assetId": fixture["assetId"], "memberId": fixture["memberId"], "suitId": fixture["suitId"],
                   "stockMemberKey": stock_member_key, "stockPropAssetId": stock_prop_asset, "stockPropKey": donor,
                   "propKey": key, "propPack": name, "propPackSha256": digest(root / "static" / name), "prefab": prefab,
                   "nativeShaderBundles": sorted(deps), "shaderDependencies": keys, "shaderPacks": shader_packs,
                   "donorUnchanged": True, "otherCatalogsUnchanged": True, "nativePackVerified": True,
                   "coverage": coverage, "draws": draws}
        _write_receipt(root / "android-member-prop-verification.json", receipt)
        return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("root", "prepared", "profile"):
        parser.add_argument("--" + option, type=Path, required=True)
    parser.add_argument("--stock-prop-asset-id", type=int, required=True)
    parser.add_argument("--stock-member-key", required=True)
    args = parser.parse_args()
    receipt = register(args.root, args.prepared, _profile(args.profile), args.stock_prop_asset_id, args.stock_member_key)
    print(json.dumps(receipt, indent=2))


if __name__ == "__main__":
    main()
