"""Stock GL Android inputs for the generic SIFAC base port: template choice, default suits, verified stock packs.

Everything here is read from the unchanged GL catalogs (masterdata.db and asset_a_en.db) of a stock data root and from
the stock packs those catalogs name (local caches first, then the game's own resolver). Nothing is per song.

Rules (each is source- or catalog-derived, never a constant tuned for one song):
- template_for(members, sifas_group): a stock 3D live (m_live.is_2d_live = 0 with an m_live_3d_asset) whose
  m_live_member_mapping has exactly `members` positions. Preference order: a live a device has already validated for
  that member count (VALIDATED), then the same SIFAS member group, then any group; ties go to the lowest live id.
  A group song (more than one slot) also needs the structural rule A-2 (sifac_port_template_pick.pick_template).
  No GL 3D live has 5, 6, 7, 8 or 11 performers: those songs (0280, 0330, 1380) are refused here (gap G3, D19 (나)).
- debug lives (DEBUG_LIVES, decision D12 (가)) are never a template and never a SIFAS match: template_candidates and
  template_for skip them, sifac_port_config.sifas_match_live drops a match that only names them.
- default_suit(member): the member's m_suit row with the highest display_order. For mu's members this is the
  1000MM1001 costume (100011001 Honoka ... 100091001 Nico); Susume R18 played 100041001/100011001/100031001 on device.
- roster_member(chara): the SIFAS member of a SIFAC slot chara id (sifac_port_source.sifas_member), or its stand-in
  (STAND_INS: Saint Snow c21/c22 have no SIFAS member; user decision D18, 2026-12-11, by look) with the stand-in row
  P2 records and P12 ledgers.
- member_skeleton(model bytes): the retarget skeleton JSON of the Avatar bound to the suit model's body Animator (the
  0540 write_nico_skeleton procedure, for any member).
"""

from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

# Templates a device has already played with a SIFAC port, by member count (0540/0550 on 12035, Susume on 10015).
VALIDATED = {1: (12035,), 3: (10015,)}
SIFAS_GROUP = {"mu's": 1, "Aqours": 2, "Nijigasaki": 3}
# Decision D12 (가): the SIFAS debug/tutorial live is never a port target. In the GL (and JP) catalog m_live 9999 is
# music 9999 under music 1's title key k.song_name_so0001, borrows live 10001's member mapping, has display order 9999
# and one difficulty (9999: 0 LP, never a count target), and plays timeline asset 1000101 (10001's easy asset). It has
# no server chart 9999301.json and no /StageEffect/Expert/Control/ track.
DEBUG_LIVES = (9999,)
# Stand-ins for SIFAC members SIFAS does not have (user decision D18, 2026-12-11: Nijigasaki members chosen by look, not
# by personality; the user may change them). SIFAS member ids from the stock GL masterdata m_member (dictionary
# m_dic_member_name_204 'Karin Asaka', _207 'Setsuna Yuki'). Recorded in the P2 roster receipt (standIns) and ledgered
# by P12 as stand-ins, never as source values. The member's own palette (controller palette, colour codes) stays the
# SIFAC chara's.
STAND_IN_RULE = ("Saint Snow stand-in (user decision D18, 2026-12-11): SIFAC c21 Kazuno Sarah and c22 Kazuno Leah have "
                 "no SIFAS member; Nijigasaki members chosen by look play their slots (Sarah -> Asaka Karin, Leah -> "
                 "Yuki Setsuna). The source motion, lips and palette stay the SIFAC member's")
STAND_INS = {21: {"member": 204, "source": "Kazuno Sarah (SIFAC c21)", "standIn": "Asaka Karin (SIFAS 204)"},
             22: {"member": 207, "source": "Kazuno Leah (SIFAC c22)", "standIn": "Yuki Setsuna (SIFAS 207)"}}


class StockError(ValueError):
    pass


def check(condition, message):
    if not condition:
        raise StockError(message)


def roster_member(chara):
    """(SIFAS member id, stand-in row or None) of a SIFAC slot chara id: sifac_port_source.sifas_member, else the
    STAND_INS member (STAND_IN_RULE). A chara with neither is refused."""
    from sifac_port_source import sifas_member

    member = sifas_member(chara)
    if member is not None:
        return member, None
    check(chara in STAND_INS, f"SIFAC chara {chara} has no SIFAS member and no stand-in.")
    return STAND_INS[chara]["member"], {"chara": chara, **STAND_INS[chara], "rule": STAND_IN_RULE}


def _connect(path):
    return closing(sqlite3.connect(Path(path).resolve(strict=True).as_uri() + "?mode=ro", uri=True))


def gl_root(stock):
    root = Path(stock).resolve(strict=True) / "assets/db/gl"
    check((root / "masterdata.db").is_file() and (root / "asset_a_en.db").is_file(),
          "The stock root has no GL masterdata or Android asset catalog.")
    return root


def template_candidates(master_db):
    """Every stock 3D live with its member count and group: [(live_id, members, group, asset_id, timeline_key)]."""
    with _connect(master_db) as db:
        rows = db.execute(
            "SELECT l.live_id, COUNT(mm.position), l.member_group, a.id, a.timeline "
            "FROM m_live l JOIN m_live_member_mapping mm ON mm.mapping_id = l.live_member_mapping_id "
            "JOIN m_live_mv mv ON mv.live_id = l.live_id "
            "JOIN m_live_3d_asset a ON a.id = mv.live_3d_asset_master_id "
            "WHERE l.is_2d_live = 0 AND mv.position = (SELECT MAX(position) FROM m_live_mv WHERE live_id = l.live_id) "
            "AND l.live_id < 90000 GROUP BY l.live_id ORDER BY l.live_id").fetchall()
    return [tuple(row) for row in rows if row[0] not in DEBUG_LIVES]


def template_for(candidates, members, sifas_group):
    """Pick the timeline template for a song with `members` performers (see the module rule)."""
    same = [row for row in candidates if row[1] == members and row[0] not in DEBUG_LIVES]
    check(same, f"No stock 3D live has {members} performers (gap G3; decision D19 (나): not ported, ledgered). A "
                f"larger stock template with empty slots was tried once (0280, 0330, 1380) and the existing gates "
                f"refuse it: P2 needs one template body per slot, P7 finds template member tracks with no source "
                f"slot, P9 link_parts needs one body per template dependency and slot, and the template's member "
                f"mapping places one performer per position; no 10- or 12-member live has one stage slot (rule A-2).")
    for live in VALIDATED.get(members, ()):
        for row in same:
            if row[0] == live:
                return {"liveId": row[0], "members": row[1], "group": row[2], "assetId": row[3], "timeline": row[4],
                        "rule": "validated"}
    grouped = [row for row in same if row[2] == sifas_group]
    row = (grouped or same)[0]
    return {"liveId": row[0], "members": row[1], "group": row[2], "assetId": row[3], "timeline": row[4],
            "rule": "same-group-lowest-id" if grouped else "any-group-lowest-id"}


def default_suit(master_db, member):
    with _connect(master_db) as db:
        row = db.execute("SELECT id, model_asset_path FROM m_suit WHERE member_m_id=? AND model_asset_path IS NOT NULL "
                         "AND model_asset_path <> '' ORDER BY display_order DESC, id LIMIT 1", (member,)).fetchone()
    check(row is not None, f"SIFAS member {member} has no 3D suit.")
    return {"suit": row[0], "model": row[1]}


def template_body(master_db, catalog_db, template):
    """The template timeline's per-position body dependencies, in m_live_member_mapping position order."""
    with _connect(catalog_db) as db:
        deps = [row[0] for row in db.execute(
            "SELECT d.dependency FROM live_timeline_dependency d JOIN live_timeline t ON t.asset_path = d.dependency "
            "WHERE d.asset_path=? ORDER BY d.rowid", (template["timeline"],))]
    check(deps, "The template timeline has no body dependency.")
    return deps


def fetch(stock, table, asset, role, *, expected=None, pack_roots=(), catalog="asset_a_en.db"):
    """Read one stock Unity asset by catalog identity (local pack caches first, then the game's resolver).

    catalog: the GL asset catalog that names the pack, asset_a_en.db (Android, the default) or asset_i_en.db (iOS)."""
    from webtools.core import mv_studio_game as game

    check(catalog in ("asset_a_en.db", "asset_i_en.db"), f"Choose a GL English asset catalog, not {catalog!r}.")
    catalogs = game._gl_android_catalog_path(Path(stock) / "assets/db/gl")
    with _connect(catalogs / catalog) as db:
        descriptor = game._resource(db, table, asset, role)
        check(descriptor is not None, f"The stock catalog has no {table} row {asset!r}.")
        game._link_bundle_packs(db, [descriptor])
    data = game.load_asset(stock, descriptor, download=True, native_pack_roots=tuple(pack_roots), deadline=None)
    check(data is not None, f"The stock pack {descriptor['pack_name']} is not available.")
    digest = sha256(data).hexdigest()
    check(expected is None or digest == expected, f"The stock pack {descriptor['pack_name']} did not verify.")
    return data, {"table": table, "asset": asset, "pack": descriptor["pack_name"], "sha256": digest, "bytes": len(data)}


def live_sounds(master_db, live_id):
    """(bgm_path, chorus_bgm_path) of a stock live: the cue sheets a SIFAS song plays."""
    with _connect(master_db) as db:
        row = db.execute("SELECT bgm_path, chorus_bgm_path FROM m_live WHERE live_id=?", (live_id,)).fetchone()
    check(row is not None and row[0], f"Stock live {live_id} has no music cue sheet.")
    return tuple(row)


def fetch_sound(stock, sheet, *, pack_roots=()):
    """The stock ACB/AWB bytes of one exact cue sheet (the audio writer's format template, never its content)."""
    from webtools.core import mv_studio_game as game

    catalogs = game._gl_android_catalog_path(Path(stock) / "assets/db/gl")
    with _connect(catalogs / "asset_a_en.db") as db:
        sound = game._sound(db, sheet, [], "audio")
    check(sound and sound["sheet"] == sheet and sound["acb"] and sound["awb"],
          f"The stock catalog has no exact ACB/AWB cue sheet {sheet!r}.")
    out, info = [], {"sheet": sheet}
    for kind in ("acb", "awb"):
        data = game.load_asset(stock, sound[kind], download=True, native_pack_roots=tuple(pack_roots), deadline=None)
        check(data is not None, f"The stock {kind} of {sheet} is not available.")
        out.append(data)
        info[kind] = {"pack": sound[kind]["pack_name"], "sha256": sha256(data).hexdigest(), "bytes": len(data)}
    return tuple(out), info


def _android_asset(raw):
    import UnityPy

    asset, = UnityPy.load(raw).assets
    check(int(asset.target_platform) == 13, "The stock asset is not an Android bundle.")
    return asset


def member_skeleton(model_raw, core_skeleton):
    """Retarget skeleton JSON for the Avatar bound to the model's body Animator (any member and suit)."""
    asset = _android_asset(model_raw)
    avatars = {path_id: obj.read_typetree(check_read=True) for path_id, obj in asset.objects.items()
               if obj.type.name == "Avatar"}
    bodies = {path_id: tree for path_id, tree in avatars.items() if tree["m_Name"].endswith("_bodyAvatar")}
    check(len(bodies) == 1, "The suit model does not have exactly one body Avatar.")
    (avatar_id, avatar), = bodies.items()
    animators = [obj.read_typetree(check_read=True) for obj in asset.objects.values() if obj.type.name == "Animator"]
    bound = [tree for tree in animators if tree["m_Avatar"] == {"m_FileID": 0, "m_PathID": avatar_id}]
    check(len(bound) == 1, "The body Avatar is not bound by exactly one Animator.")
    root = asset.objects[bound[0]["m_GameObject"]["m_PathID"]].read_typetree()["m_Name"]
    rig = avatar["m_Avatar"]
    paths = dict(avatar["m_TOS"])
    nodes = rig["m_AvatarSkeleton"]["data"]["m_ID"]
    poses = rig["m_AvatarSkeletonPose"]["data"]["m_X"]
    by_path = {paths[node]: pose for node, pose in zip(nodes, poses, strict=True)}
    check("" in by_path and len(by_path) == len(nodes), "The body Avatar has ambiguous bone paths.")
    stock = json.loads(Path(core_skeleton).read_text(encoding="utf-8"))
    bones = []
    for ref in stock["bones"]:
        path = ref["rel_path"]
        if path not in by_path:
            continue
        pose = by_path[path]
        name = path.rsplit("/", 1)[-1] or root
        parent = path.rpartition("/")[0].rsplit("/", 1)[-1] or root
        bones.append({"name": name, "parent": parent if path else None, "rel_path": path,
                      "rot": [pose["q"][axis] for axis in "xyzw"], "pos": [pose["t"][axis] for axis in "xyz"]})
    names = {bone["name"] for bone in bones}
    core = [name for name in stock["core"] if name in names]
    check({"Hips", "LeftHand", "RightHand", "LeftFoot", "RightFoot"} <= set(core),
          "The body Avatar is missing core skeletal bindings.")
    return {"member_example": root, "bones": bones, "core": core}, set(by_path), avatar["m_Name"]


def body_clip(body_raw):
    """The single AnimationClip of a stock body bundle: (path id, clip name, avatar paths)."""
    asset = _android_asset(body_raw)
    clips = [(path_id, obj.read_typetree()["m_Name"]) for path_id, obj in asset.objects.items()
             if obj.type.name == "AnimationClip"]
    check(len(clips) == 1, "The stock body bundle does not hold exactly one AnimationClip.")
    avatars = [obj.read_typetree() for obj in asset.objects.values() if obj.type.name == "Avatar"]
    paths = {path for avatar in avatars for _, path in avatar["m_TOS"]}
    return clips[0][0], clips[0][1], paths, asset.name
