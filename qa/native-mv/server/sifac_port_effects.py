"""Donor effects, Timeline length and the stage-effect shell of a SIFAC base port (bulk 1212 audit, fx1-fx3 and D22).

A port plays on a stock SIFAS template Timeline (12035 solo, the group template of P2) and its stock m_live_3d_asset
row. Three template parts belong to another song and are replaced here, for every song (solo and group):

- Donor effect tracks (DETACH_RULE, P7). The client's LiveQualityOperator sets the mute of every direct child track
  of the quality category groups (ModTools mv_studio_timeline._QUALITY_CATEGORIES, GL 3.12.0 0x20f3a00): at High and
  Max it unmutes them, so a donor track the port muted plays the template song's effects anyway. Every direct child
  of a StageEffect / MemberEffect / PropEffect category group that the port does not fill is detached from its group
  (m_Children; the object and its binding row stay, the device-proven form of patch_sifac_0540_post
  .remove_donor_post_tracks, R29). Kept: the stage slot (sifac_port_group_timeline.stage_clip_slot; P1 installs the
  song's stage clip there, and its stored takes are its children) and each LiveMemberAmbientTrack bound to a member
  (/EntryPoint/Live/Members/MemberK): pack-time performer lighting (sifac_member_lighting) rewrites it to one
  "SIFAC Performer Ambient" clip. At P9, sifac_port_donor also clears unwanted clips and binding rows, including
  GlobalEffect, MotionMisc, muted camera offsets and orphaned rim tracks. P11 checks the shipped result.
- Timeline length (DURATION_RULE, P7). The template's TimelineAsset ends where its donor clips end (m_DurationMode 0,
  BasedOnClips: 12035 106.68 s, 10015 122.77 s). The root gets m_DurationMode 1 (FixedLength) and m_FixedDuration =
  the song length (P6 durationSeconds), as the hand-made R18c (97.5) and R19 (128.2000208) packs ship.
- Stage effect (SHELL_RULE, P9). The template asset's stage_effect_asset_path names the template song's effect prefab
  (12035 '`fg', 10015 'uJ'). Every hand-made pack (R18c, R29, R6, R19) binds instead the neutral shell
  (neutral_0540_stage_effect.build_neutral_stage_effect of the stock '`fg' prefab: the native LiveCoreStageEffect and
  LiveCoreStageAmbient with no effect, display, light or material; 3069 B on each platform). P9 links the same shell
  under a per-song key with its stage_effect row in every GL asset catalog, its packs in live:<asset> and the MV
  ownership record (sifac_port_register.link_stage_effect).
- Lens flare (FLARE_RULE, decision D22): deferred, one ledger row per song.

gate_effects (G-FX) reads the shipped pack back: the Timeline root length, no reachable donor clip under the three
category roots, the shell bound with its rows and payload bytes on both platforms.
"""

from hashlib import sha256
import math
from pathlib import Path
import re

SCHEMA = "sifac-port-effects/1"
EFFECT_ROOTS = ("StageEffect", "MemberEffect", "PropEffect")
MEMBER_BINDING = re.compile(r"/EntryPoint/Live/Members/Member([1-9][0-9]*)")
PERFORMER_AMBIENT = "SIFAC Performer Ambient"  # sifac_member_lighting._track_edits m_DisplayName
DETACH_RULE = ("sifac-port-effects/detach/1: every direct child track of a StageEffect / MemberEffect / PropEffect "
               "quality category group (LiveQualityOperator sets their mutes) is detached from its group unless the "
               "port fills it: the stage slot (P1 stage clip and stored takes) and member-bound LiveMemberAmbientTracks "
               "(pack-time performer lighting)")
DURATION_RULE = ("sifac-port-effects/duration/1: TimelineAsset m_DurationMode 1 (FixedLength), m_FixedDuration = P6 "
                 "durationSeconds (the hand-made R18c / R19 form)")
SHELL_RULE = ("sifac-port-effects/shell/1: m_live_3d_asset.stage_effect_asset_path = 'mvstagefx_' + sha256(android "
              "shell + iOS shell + '/live/<live id>')[:16], the neutral shell of the stock '`fg' prefab "
              "(neutral_0540_stage_effect) on both platforms, stage_effect rows in every GL asset catalog, packs in "
              "live:<asset>, owned stageEffects")
FLARE_RULE = ("decision D22 (deferred): the SIFAC lens flare (stage op 100: a camera-locked textured quad, ModTools "
              "sifac_stage_flare) has no SIFAS source mapping; LiveFlareTrack is a quality-controlled lens post effect "
              "under StageEffect Post, and an approximation would need new Timeline objects the native MV install "
              "check does not accept (only camera and facial clip copies and stored stage takes)")
P7_RULE = f"{DETACH_RULE}; {DURATION_RULE}"
STOCK_EFFECT = "`fg"  # the stock 12035 stage effect the shell is built from (pinned by its sha256 per platform)
CATALOGS = {"android": "asset_a_en.db", "ios": "asset_i_en.db"}


class EffectsError(ValueError):
    pass


def check(condition, message):
    if not condition:
        raise EffectsError(message)


def _category_children(names, trees, tracks, reachable, paths):
    """[(group pid, child pointer, child pid, path, category)] of the reachable category groups of EFFECT_ROOTS."""
    from webtools.core.mv_studio_timeline import quality_category

    found = []
    for pid, group in tracks.items():
        if pid not in reachable or names.get(pid) != "GroupTrack":
            continue
        for pointer in group["m_Children"]:
            child = pointer["m_PathID"]
            path = paths.get(child) if pointer["m_FileID"] == 0 else None
            category = quality_category(path[1:]) if path else None
            if category is not None and path.split("/")[1] in EFFECT_ROOTS:
                found.append((pid, pointer, child, path, category))
    return found


def _subtree(tracks, pid):
    seen, todo = [], [pid]
    while todo:
        item = todo.pop()
        if item in tracks and item not in seen:
            seen.append(item)
            todo.extend(link["m_PathID"] for link in tracks[item]["m_Children"] if link["m_FileID"] == 0)
    return seen


def _root(names, trees):
    roots = [pid for pid, kind in names.items() if kind == "TimelineAsset"]
    check(len(roots) == 1, f"The Timeline has {len(roots)} TimelineAsset roots, not one.")
    return roots[0]


def apply_timeline_rules(raw, *, duration):
    """(Timeline bytes, receipt): DETACH_RULE and DURATION_RULE on a P7 Timeline (solo or group)."""
    from sifac_port_group_timeline import _binding_rows, _graph, stage_clip_slot

    check(isinstance(duration, (int, float)) and math.isfinite(duration) and 0 < duration <= 3600,
          "Choose the song length in seconds.")
    slot = stage_clip_slot(raw)
    env, objects, names, trees, tracks, reachable, paths = _graph(raw)
    _, rows = _binding_rows(names, trees)
    binding_of = {row["playableAssetPath"]: row["bindObjectPath"] for row in rows}
    kept, detached, edited, gone = [], [], {}, set()
    for group, pointer, child, path, category in _category_children(names, trees, tracks, reachable, paths):
        kind = names.get(child)
        if child == slot["track"]:
            reason = "stage slot (P1 installs the song's stage clip; stored takes are its children)"
        elif kind == "LiveMemberAmbientTrack" and MEMBER_BINDING.fullmatch(binding_of.get(path) or ""):
            reason = f"performer ambient of {binding_of[path]} (pack-time sifac_member_lighting)"
        else:
            reason = None
        if reason is not None:
            kept.append({"track": path, "class": kind, "category": category, "reason": reason})
            continue
        subtree = _subtree(tracks, child)
        gone.add(child)
        detached.append({"track": path, "class": kind, "category": category,
                         "clips": sum(len(tracks[item]["m_Clips"]) for item in subtree),
                         "tracks": len(subtree)})
        tree = edited.get(group, trees[group])
        edited[group] = {**tree, "m_Children": [link for link in tree["m_Children"] if link != pointer]}
    root = _root(names, trees)
    before = {"mode": trees[root]["m_DurationMode"], "fixed": trees[root]["m_FixedDuration"]}
    edited[root] = {**trees[root], "m_DurationMode": 1, "m_FixedDuration": float(duration)}
    for pid, tree in edited.items():
        objects[pid].save_typetree(tree)
    out = env.file.save(packer="lz4")
    # Read back: the root length, and only the kept tracks under the category groups.
    _, _, names2, trees2, tracks2, reachable2, paths2 = _graph(out)
    root2 = trees2[_root(names2, trees2)]
    check(root2["m_DurationMode"] == 1 and root2["m_FixedDuration"] == float(duration),
          "The Timeline length did not round-trip.")
    live = sorted(path for _, _, _, path, _ in _category_children(names2, trees2, tracks2, reachable2, paths2))
    check(live == sorted(item["track"] for item in kept),
          f"After the detach the category groups hold {live}, not the kept tracks.")
    check(not gone & set(reachable2), "A detached donor track is still reachable.")
    return out, {"schema": SCHEMA, "rule": P7_RULE, "stageSlot": slot["trackPath"], "kept": kept,
                 "detached": sorted(detached, key=lambda item: item["track"]),
                 "duration": {"before": before, "mode": 1, "fixedSeconds": float(duration)},
                 "sha256": sha256(out).hexdigest()}


# ---- stage-effect shell (SHELL_RULE)

# Plaintext neutral shells, identical across R18c, R29, R6 and R19.
SHELL_SHA256 = {"android": "ad94df89c66d7a8386809d9cb5a38ab338568c9cf36c4e4a66d895f65d5e3f2f",
                "ios": "fdfb6a68fbe3434aeffc8693bccc1707d97d790dc208fb2e967277c137ed9760"}


def shell_inputs(config):
    """Optional host stageEffectShells maps android and ios to plaintext files. P9 hashes each file on resume."""
    if "stageEffectShells" not in config:
        return {}
    paths = config["stageEffectShells"]
    check(isinstance(paths, dict) and set(paths) == set(CATALOGS), "Provide both android and ios stageEffectShells.")
    return {f"shell_{platform}": Path(path) for platform, path in paths.items()}


def local_shells(config):
    """Reuse only the exact cross-song neutral shells. An invalid local source never falls back to a download."""
    shells, receipt = {}, {"rule": SHELL_RULE, "source": "stageEffectShells"}
    paths = shell_inputs(config)
    for platform, expected in SHELL_SHA256.items():
        raw = paths[f"shell_{platform}"].read_bytes()
        check(sha256(raw).hexdigest() == expected, f"The {platform} neutral stage-effect shell differs from its pin.")
        shells[platform] = raw
        receipt[platform] = {"sha256": expected, "bytes": len(raw)}
    return shells, receipt


def stage_effect_shells(stock, *, pack_roots=()):
    """({"android": shell bytes, "ios": shell bytes}, receipt): the neutral shell built from the stock '`fg' prefab of
    each platform (fetched by catalog identity and verified against neutral_0540_stage_effect.SOURCE_SHA256)."""
    import sifac_port_stock
    from neutral_0540_stage_effect import SOURCE_SHA256, build_neutral_stage_effect

    shells, receipt = {}, {"rule": SHELL_RULE, "stockEffect": STOCK_EFFECT}
    for platform, catalog in CATALOGS.items():
        raw, info = sifac_port_stock.fetch(stock, "stage_effect", STOCK_EFFECT, "stage_effect",
                                           expected=SOURCE_SHA256[platform], pack_roots=pack_roots, catalog=catalog)
        shell, built = build_neutral_stage_effect(raw)
        check(built["platform"] == platform, f"The {platform} stock stage effect built a {built['platform']} shell.")
        shells[platform] = shell
        receipt[platform] = {"stockPack": info["pack"], "stockSha256": info["sha256"], "sha256": built["sha256"],
                             "bytes": built["bytes"], "cab": built["cab"], "objects": built["objects"]}
    return shells, receipt


def stage_effect_key(shells, live_id):
    """SHELL_RULE: the song's own stage effect key (uninstall and upgrade refuse a key another asset uses)."""
    check(isinstance(live_id, int) and live_id > 0 and set(shells) == set(CATALOGS), "Choose both shells and the live.")
    return "mvstagefx_" + sha256(shells["android"] + shells["ios"] + f"/live/{live_id}".encode()).hexdigest()[:16]


# ---- ledger and gate

def ledger_rows(song, *, p7, p9, flare_events, overlay=None):
    """P12 rows of the rules above (records song:<id>/effects/...)."""
    from sifac_port_ledger import row

    effects, shell = p7.get("effects"), p9.get("stageEffect")
    check(effects is not None, f"{song}: the P7 receipt predates the donor-effect rule; rerun P7.")
    check(shell is not None, f"{song}: the P9 receipt predates the stage-effect shell rule; rerun P9.")
    rows = [row(f"song:{song}/effects/donorTracks", "timeline.donorEffects", "converted",
                handler="sifac_port_effects.apply_timeline_rules",
                target={"rule": DETACH_RULE, "detached": [item["track"] for item in effects["detached"]],
                        "kept": [item["track"] for item in effects["kept"]]}),
            row(f"song:{song}/effects/duration", "timeline.duration", "converted",
                handler="sifac_port_effects.apply_timeline_rules",
                target={"rule": DURATION_RULE, "fixedSeconds": effects["duration"]["fixedSeconds"],
                        "template": effects["duration"]["before"]}),
            row(f"song:{song}/effects/stageEffect", "stage.effect", "approximated",
                reason=("The SIFAC stage has no SIFAS stage-effect prefab; its effects play from the stage bundle and "
                        f"the stage clip. The template's effect {shell['template']!r} (another song's) is unbound and "
                        "the neutral shell every hand-made pack binds is bound instead (SHELL_RULE)."),
                target={"key": shell["key"], "template": shell["template"],
                        "packs": shell["packs"], "shellSha256": {p: shell["shells"][p]["sha256"] for p in CATALOGS}}),
            row(f"song:{song}/effects/flare", "stage.flare", "deferred", adapter="D22 SIFAC lens flare",
                reason=FLARE_RULE, target={"op100Events": flare_events})]
    overlay = overlay or {}
    if flares := overlay.get("flares"):
        rows[-1] = row(f"song:{song}/effects/flare", "stage.flare", "approximated",
                       target={"op100Events": len(flares), "events": flares},
                       reason="Default scene op 100 geometry, blend, tint and intensity in the diffusion pass. "
                              "The soft alpha profile approximates texture 2.")
    if depth := overlay.get("depth"):
        rows.append(row(f"song:{song}/effects/depth", "stage.depth", "approximated", target=depth,
                        reason="Baked lens and interest curves for live and export. Member targets use camera interest. "
                               "Untraced camera commands are listed under unsupported."
                        if depth.get("animated") else "Fixed LGT ranges. No member autofocus."))
    return rows


def detached_paths(p7):
    return tuple(item["track"] for item in (p7.get("effects") or {}).get("detached", ()))


def gate_effects(timeline, catalog, payloads, *, duration, p7, p9):
    """G-FX on the shipped pack: Timeline length, no donor clip under the category roots, the shell bound.

    The stage slot is the one P7 kept (p7["effects"]["stageSlot"]): after P1 it may hold stored takes as children, so
    stage_clip_slot no longer finds it in the shipped Timeline; it and every track under it are the port's own."""
    from sifac_port_group_timeline import _graph

    findings = []
    _, _, names, trees, tracks, reachable, paths = _graph(timeline)
    root = trees[_root(names, trees)]
    if root["m_DurationMode"] != 1 or not math.isclose(root["m_FixedDuration"], duration, abs_tol=1e-6):
        findings.append(f"Timeline length mode {root['m_DurationMode']} fixed {root['m_FixedDuration']}, "
                        f"not FixedLength {duration}")
    slot = (p7.get("effects") or {}).get("stageSlot")
    if not slot:
        findings.append("the P7 receipt names no stage slot (it predates the donor-effect rule)")
        slot = "\0"  # matches no track: every clip under the categories is reported
    if "donorCleanup" in p9:
        from sifac_port_donor import findings as donor_findings
        findings.extend(donor_findings(names, trees, tracks, reachable, paths, slot))
    live = []
    for pid in reachable:
        path, track = paths[pid], tracks[pid]
        parts = path.split("/")
        if len(parts) < 5 or parts[1] not in EFFECT_ROOTS or not track["m_Clips"]:
            continue
        if path == slot or path.startswith(slot + "/"):
            continue  # the song's stage clip and its stored takes
        if (names.get(pid) == "LiveMemberAmbientTrack" and len(track["m_Clips"]) == 1
                and track["m_Clips"][0]["m_DisplayName"] == PERFORMER_AMBIENT):
            continue
        live.append(path)
    if live:
        findings.append(f"donor clips remain under the quality categories: {sorted(live)}")
    shell = p9.get("stageEffect")
    if shell is None:
        findings.append("the P9 receipt binds no stage-effect shell")
    else:
        key = shell["key"]
        assets = catalog["catalogs"]["masterdata.db"].get("m_live_3d_asset")
        bound = [] if assets is None else [values[assets["columns"].index("stage_effect_asset_path")]
                                           for _, values in assets["rows"]]
        if bound != [key]:
            findings.append(f"m_live_3d_asset binds stage effects {bound}, not {key}")
        present = set()
        for name, tables in sorted(catalog["catalogs"].items()):
            if not name.startswith("asset_"):
                continue
            platform = "android" if name.startswith("asset_a_") else "ios"
            present.add(platform)
            block = tables.get("stage_effect")
            rows = [] if block is None else [dict(zip(block["columns"], values)) for _, values in block["rows"]]
            pack = shell["packs"].get(platform)
            if [row.get("asset_path") for row in rows] != [key] or rows[0].get("pack_name") != pack:
                findings.append(f"{name}: stage_effect rows {rows} do not bind {key} to {pack}")
        for platform, expected in SHELL_SHA256.items():
            if platform not in present:
                findings.append(f"no {platform} stage-effect catalog")
            pack = shell["packs"].get(platform)
            data = payloads.get(f"static/{pack}") if pack else None
            recorded = shell["shells"].get(platform, {}).get("sha256")
            if data is None or recorded != expected or sha256(data).hexdigest() != expected:
                findings.append(f"the {platform} stage-effect payload {pack} is not the neutral shell")
    return {"gate": "G-FX", "pass": not findings, "findings": findings,
            "rules": [DETACH_RULE, DURATION_RULE, SHELL_RULE], "stageSlot": slot,
            "fixedSeconds": root["m_FixedDuration"], "durationMode": root["m_DurationMode"]}
