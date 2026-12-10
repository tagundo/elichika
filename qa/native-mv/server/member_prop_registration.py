"""Register an authored native prop in a disposable MV Studio song fixture."""

from pathlib import Path

import UnityPy

import database_maintenance
import mv_studio_manage as manage
import mv_studio_native_assets as native
from member_prop_hierarchy import _ROOT, _children, _prefab, _tree
from original_before_mod_fixture import require


_PLATFORMS = {"android": 13, "ios": 9}


def _checked(raw, platform, member, socket):
    asset = native.timeline_bytes(raw)
    env = UnityPy.load(asset)
    bundle, tree, identity, _, model = _prefab(env, member)
    require(int(bundle.assets_file.target_platform) == _PLATFORMS[platform],
            f"The prop prefab is not a native {platform} bundle.")
    for segment in socket.split("/"):
        model = _children(model).get(segment)
        require(model is not None, "The prop prefab does not contain the verified member socket.")
    prop = _children(model).get(_ROOT)
    require(prop is not None and _tree(prop)["m_Children"], "The prefab has no authored prop beneath the verified socket.")
    dependencies = frozenset(tree["m_Dependencies"])
    require("asmemberprop.shader.unity3d" in dependencies,
            "The prop prefab does not retain its native member prop shader dependency.")
    return asset, identity, dependencies


def _shader_packs(db, schema, prop):
    rows = db.execute(
        f"SELECT d.dependency,s.pack_name FROM {schema}.live_prop_skeleton_dependency d"
        f" LEFT JOIN {schema}.shader s ON s.asset_path=d.dependency WHERE d.asset_path=? ORDER BY d.dependency",
        (prop,),
    ).fetchall()
    require(rows and all(row["pack_name"] for row in rows), "A stock member prop shader dependency is missing.")
    packs = sorted({row["pack_name"] for row in rows})
    require(all(manage._category(db, schema, "main", pack) is not None for pack in packs),
            "A stock member prop shader pack is absent from the platform's main package.")
    return [row["dependency"] for row in rows], packs


def _prop_key(db, schemas):
    while True:
        key = native.unique_key(db, schemas)
        if not any(db.execute(f"SELECT 1 FROM {schema}.live_prop_skeleton WHERE asset_path=?", (key,)).fetchone()
                   for schema in schemas):
            return key


def add_registered_prop(root, live_id, stock_asset_id, props, *, member, socket):
    """Add tested platform-specific props to an already cloned, unused song fixture.

    The caller owns the disposable copy. This function requires a registration
    receipt at its root, refuses to replace an existing prop, and keeps the
    original stock rows unchanged. Prop data is supplied per platform.
    """
    root = Path(root).resolve(strict=True)
    require((root / "registration.json").is_file(), "Choose a completed disposable MV fixture.")
    require(isinstance(props, dict) and set(props) == set(_PLATFORMS),
            "Choose authored native prop bundles for both Android and iOS catalogs.")
    require(type(member) is int and 1 <= member <= 12 and isinstance(socket, str) and socket,
            "Choose an exact original member and socket.")
    checked = {platform: _checked(raw, platform, member, socket) for platform, raw in props.items()}
    require(len({(identity, dependencies) for _, identity, dependencies in checked.values()}) == 1,
            "The Android and iOS props do not share the same source prefab identity and dependencies.")
    region = "gl"
    with database_maintenance.guard(root), native.pack_publication(root) as publish, manage._write_master(root, region, catalogs=True) as db:
        asset = manage._load_song(db, live_id)["asset_id"]
        rows = dict(db.execute("SELECT id,live_prop_skeleton_asset_path FROM m_live_3d_asset WHERE id IN (?,?)",
                               (asset, stock_asset_id)))
        require(asset != stock_asset_id and asset in rows and not rows[asset] and rows.get(stock_asset_id),
                "The selected disposable MV already has a prop or the stock prop template is missing.")
        stock = rows[stock_asset_id]
        schemas = manage._asset_schemas(region)
        key = _prop_key(db, schemas)
        packs = {platform: publish(native.encrypt_bytes(raw)) for platform, (raw, _, _) in checked.items()}
        shader_receipts = {}
        for schema in schemas:
            template = db.execute(f"SELECT * FROM {schema}.live_prop_skeleton WHERE asset_path=?", (stock,)).fetchone()
            require(template is not None, "The stock prop is missing from one of the platform catalogs.")
            prop_package = f"live:{stock_asset_id}"
            category = manage._category(db, schema, prop_package, template["pack_name"])
            require(category is not None, "The stock member prop is absent from its native live package.")
            dep_keys, dep_packs = _shader_packs(db, schema, stock)
            platform = manage._platform(schema)
            name, size = packs[platform]
            manage._insert(db, f"{schema}.live_prop_skeleton", template, asset_path=key,
                           pack_name=name, head=0, size=size, key1=0, key2=0)
            db.executemany(f"INSERT INTO {schema}.live_prop_skeleton_dependency (asset_path,dependency) VALUES (?,?)",
                           [(key, dependency) for dependency in dep_keys])
            manage._rebuild_package(db, schema, f"live:{asset}", f"live:{asset}", set(), [(name, size, category)])
            manage._sync_pack_rows(db, region, {name}, schemas=(schema,))
            shader_receipts[schema] = {"keys": dep_keys, "packs": dep_packs}
        db.execute("UPDATE m_live_3d_asset SET live_prop_skeleton_asset_path=? WHERE id=?", (key, asset))
    return {"liveId": live_id, "assetId": asset, "propKey": key, "member": member, "socket": socket,
            "prefab": checked["android"][1], "packs": {platform: pair[0] for platform, pair in packs.items()},
            "shaderDependencies": shader_receipts}
