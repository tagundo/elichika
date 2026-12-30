"""Adapter exposing llas_asset_extractor.py (the LLAS asset extractor / decryptor)
in the web UI.

The CLI walks the user through: pick the asset DB, pick a character, list that
character's costumes, multi-select, then decrypt the chosen costume models out of
the game packs into an `extracted/` folder. We drive its *building blocks*
directly (DB lookup, PackResolver, extract_one) instead of its input()-based
mode_costume(), so the web form can offer a character -> costume dropdown and run
one costume at a time. Output goes to the shared sukusta/extracted folder, which
is exactly the Asset-editing tools' input root.
"""
import os
import re
import sqlite3
import sys

from adminui import i18n
from adminui.tools.common import capture_stdout, ensure_repo_on_path


def _mod():
    ensure_repo_on_path()
    import llas_asset_extractor
    return llas_asset_extractor


def _names():
    """Shared character-name tables (full names for labels, first names for
    filenames). None if the module can't be imported (callers fall back to the
    extractor's own CHARACTERS)."""
    ensure_repo_on_path()
    try:
        import character_names
        return character_names
    except Exception:
        return None


def _extracted_dir():
    """The shared extracted/ folder the modding tools read from."""
    base = os.environ.get("SUKUSTA_DIR") or os.path.expanduser("~/storage/downloads/sukusta")
    return os.path.join(base, "extracted")


# Dictionary file per UI language; SIFAS_LANG is set by the app (en/ko/ja).
_DICT_BY_LANG = {
    "en": "dictionary_en_k.db", "ko": "dictionary_ko_k.db",
    "ja": "dictionary_ja_k.db", "jp": "dictionary_ja_k.db",
    "zh": "dictionary_zh_k.db",
}


def _dictionary_conn(x, base=".", lang=None):
    """Open the dictionary DB matching the request language, so costume names show
    in the user's language; fall back to the extractor's English-first
    find_dictionary(). `lang` is the per-request UI language (?lang=, same as the
    rest of the WebUI); we fall back to SIFAS_LANG only when it isn't given, so a
    live language switch is honoured instead of the value fixed at server launch."""
    lang = (lang or os.environ.get("SIFAS_LANG") or "en").strip().lower().split("-")[0].split("_")[0]
    want = _DICT_BY_LANG.get(lang)
    if want:
        for loc in ("gl", "jp"):
            p = os.path.join(base, "assets", "db", loc, want)
            if os.path.isfile(p):
                return sqlite3.connect(p)
    dp = x.find_dictionary(base)
    return sqlite3.connect(dp) if dp else None


def _pick_asset_db(x, base=".", *, platform=None):
    """Keep legacy priorities within the selected platform's native catalogs."""
    dbs = x.list_asset_dbs(base)
    if platform is not None:
        prefix = "asset_i_" if platform == "ios" else "asset_a_"
        dbs = [path for path in dbs if os.path.basename(path).lower().startswith(prefix)]
    if not dbs:
        return None

    def score(p):
        n = os.path.basename(p).lower()
        s = 0
        if "asset_a" in n:
            s += 4
        if (os.sep + "gl" + os.sep) in p.lower():
            s += 2
        if "_en" in n:
            s += 1
        return -s

    return sorted(dbs, key=score)[0]


def character_choices():
    """[{value, label}] of every character for the picker, using the shared
    full-name table (falls back to the extractor's own names)."""
    nm = _names()
    chars = nm.CHARACTERS if nm else {}
    if not chars:
        try:
            chars = _mod().CHARACTERS
        except Exception:
            return []
    return [{"value": str(cid), "label": f"{cid} — {name}"}
            for cid, name in sorted(chars.items())]


def _newest_first_dir(md):
    """'ASC' or 'DESC': which way display_order must be sorted so the NEWEST
    costumes come first in THIS masterdata. Different data sources disagree on
    the meaning of display_order (harasho: lower = newer; other builds: higher =
    newer), so probe instead of assuming: the launch base suit (id 100011001,
    the oldest costume, present in every SIFAS masterdata) sits at the OLD end
    of the range — if it is at the high end, low = new, so newest-first is ASC."""
    try:
        row = md.execute("SELECT display_order FROM m_suit WHERE id = 100011001").fetchone()
        # compare against the MEDIAN, not the range midpoint: add-on installs from the
        # other convention leave outlier values at one end, which would skew a
        # midpoint but barely move the median.
        med = md.execute("SELECT display_order FROM m_suit ORDER BY display_order "
                         "LIMIT 1 OFFSET (SELECT COUNT(*)/2 FROM m_suit)").fetchone()
        if row and med and row[0] != med[0]:
            return "ASC" if row[0] > med[0] else "DESC"
    except sqlite3.Error:
        pass
    return "DESC"


def costume_options(params):
    """Costumes for the dynamic dropdown. Two modes:
      - a non-empty `search` string matches costume/character names across ALL
        characters (labels are "Character — costume");
      - otherwise list the picked `character`'s costumes (label = costume name).
    Names use the app-language dictionary."""
    x = _mod()
    md_path = x.find_masterdata(".")
    if not md_path:
        return []
    search = (params.get("search") or "").strip()
    cid = (params.get("character") or "").strip()
    md = sqlite3.connect(md_path)
    try:
        # newest costumes first (direction probed per-DB, see _newest_first_dir);
        # the (name LIKE '%_cloned') key floats cloned costumes to the top.
        direction = _newest_first_dir(md)
        if search:
            rows = md.execute(
                "SELECT id, member_m_id, name, model_asset_path FROM m_suit "
                "WHERE model_asset_path IS NOT NULL AND model_asset_path <> '' "
                f"ORDER BY (name LIKE '%_cloned') DESC, display_order {direction}").fetchall()
        elif cid.isdigit():
            rows = md.execute(
                "SELECT id, member_m_id, name, model_asset_path FROM m_suit "
                "WHERE member_m_id = ? "
                f"ORDER BY (name LIKE '%_cloned') DESC, display_order {direction}",
                (int(cid),)).fetchall()
        else:
            return []
    finally:
        md.close()
    nm = _names()
    full = nm.CHARACTERS if nm else {}
    dc = _dictionary_conn(x, lang=params.get("lang"))
    try:
        q = search.lower()
        out = []
        for suit_id, member_id, name_key, model_path in rows:
            if not model_path:
                continue
            rname = x.real_costume_name(dc, name_key) or ""
            if search:
                cname = full.get(member_id) or x.CHARACTERS.get(member_id, str(member_id))
                if q not in rname.lower() and q not in cname.lower():
                    continue
                label = f"{cname} — {rname}"
            else:
                label = rname
            # A cloned suit can share its model with another member. Keep the
            # actual suit identity through selection and batch extraction.
            out.append({"value": f"suit:{suit_id}", "label": label,
                        "model_path": model_path})
        return out[:200]  # cap so a broad search stays a usable dropdown
    finally:
        if dc:
            dc.close()


def _resolve_pick(x, base, selection, cid, lang=None):
    """(model, owner, filename) for a selected suit, or a legacy model path.

    Suit IDs preserve cloned costumes' owner and title even when several suits
    share one model. Raw model paths remain accepted for existing API callers;
    only those legacy requests use the first matching suit as metadata.
    """
    suit_id = None
    if selection.startswith("suit:"):
        raw_id = selection.partition(":")[2]
        if not raw_id.isdigit():
            raise ValueError("Invalid costume selection; refresh the costume list.")
        suit_id = int(raw_id)
    md_path = x.find_masterdata(base)
    row = None
    if md_path:
        md = sqlite3.connect(md_path)
        try:
            columns = "id, member_m_id, name, thumbnail_image_asset_path, model_asset_path"
            if suit_id is not None:
                row = md.execute(f"SELECT {columns} FROM m_suit WHERE id = ?",
                                 (suit_id,)).fetchone()
            else:
                row = md.execute(f"SELECT {columns} FROM m_suit WHERE model_asset_path = ? "
                                 "ORDER BY id LIMIT 1", (selection,)).fetchone()
        finally:
            md.close()
    if suit_id is not None and row is None:
        raise ValueError(f"Costume {suit_id} no longer exists; refresh the costume list.")
    model = selection
    rname, code = "", ""
    if row:
        resolved_id, owner, name_key, thumbnail, model = row
        if not model:
            raise ValueError(f"Costume {resolved_id} has no model asset to extract.")
        if owner is None and suit_id is not None:
            raise ValueError(f"Costume {resolved_id} has no owner in masterdata.")
        if owner is not None:
            cid = str(owner)
        code = f"id{resolved_id}"
        for path in (thumbnail, model):
            match = re.search(r"ch\d+_co\d+", path or "", re.IGNORECASE)
            if match:
                code = match.group(0).lower()
                break
        dc = _dictionary_conn(x, base, lang=lang)
        try:
            rname = x.real_costume_name(dc, name_key) or ""
        finally:
            if dc:
                dc.close()
    nm = _names()
    if cid.isdigit():
        cname = (nm.FIRST_NAMES.get(int(cid)) if nm else None) or x.CHARACTERS.get(int(cid), cid)
    else:
        cname = cid
    # Useful, complete filename: character · canonical chNNNN_coNNNN code · costume
    # name — not the cryptic internal model path (which stays in the manifest).
    return model, cid, x.sanitize("_".join(p for p in (str(cname), code, rname) if p))


def _resolve_cid_and_label(x, base, model, cid, lang=None):
    """Compatibility helper for callers resolving a raw model path."""
    _, owner, label = _resolve_pick(x, base, model, cid, lang=lang)
    return owner, label


# ---------------------------------------------- one-step irochi recolour
# An irochi (colour variant) costume shares its base costume's model_asset_path,
# so picking it only yields the base-colour model. But the recolour texture bundle
# IS reachable: it is the base model's costume-SPECIFIC member_model dependency —
# the one no other model depends on. Verified against the asset DB: every
# shared-model (irochi) costume has exactly one such dependency; plain costumes
# have none. So when a picked costume has one, we decrypt it and composite its _cN
# textures onto the just-extracted base model -> a ready-to-use recoloured model.


def _ensure_modtools_on_path():
    """Put the texture-import stack (texture_importer, webtools.*) on sys.path.
    The APK layout already has it on the app root via ensure_repo_on_path; the
    local dev layout needs <elichika>/modtools added (mirrors selftest.py)."""
    ensure_repo_on_path()
    import sys
    repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    mt = os.path.join(repo, "modtools")
    if os.path.isdir(mt) and mt not in sys.path:
        sys.path.insert(0, mt)


def _recolour_dep_paths(asset, base_model_path):
    """member_model dependencies of the base model that are costume-specific — a
    recolour (irochi) bundle is depended on by exactly one model. Usually one."""
    out = []
    try:
        deps = [r[0] for r in asset.execute(
            "SELECT dependency FROM member_model_dependency WHERE asset_path = ?",
            (base_model_path,))]
    except sqlite3.Error:
        return out
    for dep in deps:
        if not asset.execute("SELECT 1 FROM member_model WHERE asset_path = ? LIMIT 1",
                             (dep,)).fetchone():
            continue
        rev = asset.execute("SELECT COUNT(*) FROM member_model_dependency "
                            "WHERE dependency = ?", (dep,)).fetchone()[0]
        if rev == 1:
            out.append(dep)
    return out


def _extract_one_to(x, resolver, staging, model_path, mm_row, label):
    """Decrypt one member_model asset into `staging`; return its written path."""
    pack_name, head, size, key1, key2 = mm_row
    used, man = set(), []
    ok = x.extract_one(resolver, staging, "member_model", model_path, pack_name,
                       head, size, key1, key2, used, man, file_label=label)
    if ok and man and man[-1][8] == "OK":
        return os.path.join(staging, man[-1][7])
    return None


def _composite_recolour(base_bundle, variant_bundle, out_path, *, attach_key=None, log=print):
    """Composite original variant textures; optionally select an exact game key.

    The Server-content caller retains its existing all-colour behavior. The 3D
    game picker supplies m_suit_attach.attach_key and a bounded set of source
    bundles, so another _cN can never silently replace the selected colour.
    """
    _ensure_modtools_on_path()
    base_bundle, out_path = map(os.fspath, (base_bundle, out_path))
    variants = variant_bundle if isinstance(variant_bundle, (list, tuple)) else [variant_bundle]
    from webtools.tools.texture import ensure_astc_cli
    from webtools.core.tkstub import ensure_tk_stub
    ensure_astc_cli()
    ensure_tk_stub()
    import hashlib
    import re
    import tempfile
    import shutil
    import UnityPy
    import texture_importer as ti
    cn = re.compile(r"_c\d+$", re.IGNORECASE)
    if attach_key is not None and not re.fullmatch(r"c[1-9][0-9]{0,2}", attach_key):
        raise ValueError("Invalid costume colour attachment.")
    tmp = tempfile.mkdtemp(prefix="irochi_tex_")
    mapping, signatures = {}, {}
    try:
        for variant in variants:
            env = UnityPy.load(os.fspath(variant))
            for obj in env.objects:
                if obj.type.name != "Texture2D":
                    continue
                data = obj.read()
                nm = getattr(data, "m_Name", "") or ""
                if attach_key is not None and not nm.lower().endswith("_" + attach_key):
                    continue
                # Texture names are identifiers, not paths. Keep temporary PNGs
                # inside their directory even for an edited/custom game pack.
                png = os.path.join(tmp, hashlib.sha256(nm.encode("utf-8")).hexdigest() + ".png")
                try:
                    image = data.image
                    key = cn.sub("", nm)
                    signature = (image.size, hashlib.sha256(image.convert("RGBA").tobytes()).digest())
                    if attach_key is not None and key in signatures and signatures[key] != signature:
                        raise ValueError("The selected costume colour has conflicting textures.")
                    image.save(png)
                    mapping[key], signatures[key] = png, signature
                except Exception as exc:  # noqa: BLE001
                    if attach_key is not None:
                        raise ValueError("A selected costume colour texture could not be decoded.") from exc
                    log(f"  ! variant texture {nm}: {exc}")
        if not mapping:
            return 0
        os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
        imported, _skipped, _errors = ti.process_bundle(
            base_bundle, out_path, lambda n: mapping.get(n), "Keep Original", log)
        if attach_key is not None and _errors:
            raise ValueError("A selected costume colour texture could not be saved.")
        return imported
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _extract_recolours(x, asset, resolver, out_dir, base_model_path, base_bundle,
                       label, all_manifest, used_names=None):
    """Decrypt each of the costume's recolour dependencies and composite it onto
    the just-extracted base model -> recoloured model(s). Returns how many made."""
    import tempfile
    import shutil
    deps = _recolour_dep_paths(asset, base_model_path)
    if not deps or not base_bundle or not os.path.isfile(base_bundle):
        return 0
    made = 0
    for i, dep in enumerate(deps):
        drow = asset.execute("SELECT pack_name, head, size, key1, key2 "
                             "FROM member_model WHERE asset_path = ?", (dep,)).fetchone()
        if not drow:
            continue
        staging = tempfile.mkdtemp(prefix="irochi_dep_")
        try:
            var_bundle = _extract_one_to(x, resolver, staging, dep, drow, "variant")
            if not var_bundle:
                continue
            tag = "_recolour" if len(deps) == 1 else f"_c{i + 1}"
            stem = x.sanitize(label) + tag
            relative = os.path.join(x.category_dir("member_model"), stem + ".unity")
            if used_names is not None:
                n = 1
                while relative in used_names:
                    relative = os.path.join(x.category_dir("member_model"), f"{stem}_{n}.unity")
                    n += 1
                used_names.add(relative)
            out_path = os.path.join(out_dir, relative)
            if _composite_recolour(base_bundle, var_bundle, out_path) > 0:
                made += 1
                print(f"  ✓ {label}{tag}  (recoloured onto base model)")
                all_manifest.append(("member_model", dep, drow[0], drow[1], drow[2],
                                     drow[3], drow[4],
                                     os.path.relpath(out_path, out_dir), "OK_RECOLOURED"))
            elif os.path.exists(out_path):
                os.remove(out_path)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
    return made


def _rina_unmask_model(x, base, model_path):
    """Rina (member 209) wears a masked board by default; every one of her suits has a
    SEPARATE no-mask model in m_suit_view (view_status=2) at a different asset path than
    m_suit.model_asset_path. Return that no-mask path (or None if this isn't a Rina suit
    or there's no distinct no-mask model), so both versions can be extracted."""
    md_path = x.find_masterdata(base)
    if not md_path:
        return None
    md = sqlite3.connect(md_path)
    try:
        r = md.execute("SELECT id, member_m_id FROM m_suit WHERE model_asset_path = ? "
                       "LIMIT 1", (model_path,)).fetchone()
        if not r or r[1] != 209:
            return None
        v = md.execute("SELECT model_asset_path FROM m_suit_view "
                       "WHERE suit_master_id = ? AND view_status = 2", (r[0],)).fetchone()
        if v and v[0] and v[0] != model_path:
            return v[0]
    except sqlite3.Error:
        return None
    finally:
        md.close()
    return None


GAMES = {"android": "Android", "ios": "iOS"}
NO_FILE = ("“{name}” has no file for the {game} game. Choose “{other}” as the asset platform, or use “Make Installed Costumes "
           "Work in Both Games” first.")
NO_MODEL = "“{name}”: the game data names no model file for it."


class _Game:
    """The catalog of one game, and what is extracted from it."""

    def __init__(self, x, asset_db, platform, out_dir, pack_roots, cdn_base):
        self.x, self.name, self.platform, self.out_dir = x, os.path.basename(asset_db), platform, out_dir
        self.asset = sqlite3.connect(asset_db)
        self.resolver = x.PackResolver(pack_roots, x.COPIED_PACKS_DIR, cdn_base, self.asset)
        # Suit IDs are distinct even when repeated clones have identical labels.
        # Preserve every selected suit and its companion files within this job.
        self.used, self.manifest = set(), []

    def row(self, model):
        return self.asset.execute(
            "SELECT pack_name, head, size, key1, key2 FROM member_model "
            "WHERE asset_path = ?", (model,)).fetchone()

    def here(self, model):
        """Whether the pack is on this device already."""
        pack = self.row(model)[0]
        return bool(self.resolver._in_packs(pack) or self.resolver._in_other_roots(pack))


def _games(x, base, platform):
    """{platform: catalog} to look into, the preferred one first. None is an older caller's choice: the first catalog."""
    if platform is None:
        path = _pick_asset_db(x, base)
        return {None: path} if path else {}
    # The iPhone app and a Mac play the iOS game.
    order = ("ios", "android") if sys.platform in ("ios", "darwin") else ("android", "ios")
    found = {name: _pick_asset_db(x, base, platform=name) for name in (order if platform == "auto" else (platform,))}
    return {name: path for name, path in found.items() if path}


def _extract(game, model, label, recolour):
    """Extract one costume with its colour variants, and Rina's model without the board."""
    x, asset, resolver, out_dir = game.x, game.asset, game.resolver, game.out_dir
    pack_name, head, size, key1, key2 = game.row(model)
    manifest = []
    ok = x.extract_one(resolver, out_dir, "member_model", model,
                       pack_name, head, size, key1, key2, game.used, manifest,
                       file_label=label)
    game.manifest.extend(manifest)
    if not ok:
        return False
    print(f"✓ {label}")
    # Keep companion names associated with the actual base
    # output after extract_one has disambiguated a collision.
    output_label = os.path.splitext(os.path.basename(manifest[-1][7]))[0]
    # If this costume has an irochi (colour-variant) recolour bundle,
    # decrypt it too and composite it onto the base model we just
    # wrote, so the picker's variant comes out ready-to-use.
    if recolour and manifest and manifest[-1][8] == "OK" and manifest[-1][7]:
        base_bundle = os.path.join(out_dir, manifest[-1][7])
        try:
            _extract_recolours(x, asset, resolver, out_dir, model,
                               base_bundle, output_label, game.manifest, game.used)
        except Exception as exc:  # noqa: BLE001
            print(f"  ! colour variant skipped: {exc}")
    # Rina (209): also extract the no-mask model (m_suit_view
    # view_status=2), which lives at a different asset path, so both the
    # masked and unmasked versions come out.
    unmask = _rina_unmask_model(x, ".", model)
    if unmask:
        umm = game.row(unmask)
        if umm:
            man_u = []
            oku = x.extract_one(resolver, out_dir, "member_model", unmask,
                                umm[0], umm[1], umm[2], umm[3], umm[4],
                                game.used, man_u, file_label=output_label + "_nomask")
            game.manifest.extend(man_u)
            if oku:
                print(f"✓ {label}_nomask")
        else:
            print(f"  ! Rina no-mask model {unmask} not in member_model — skipped")
    return True


# What the tool says at its end, in the language of the page.
NO_MATCH = "No costumes matched. Pick a character or type a search first."
PICK_FIRST = "Pick a costume to extract first, or turn on “Extract all matches”."
EXTRACTED = "Extracted to {folder}. Open it in the asset editing tools."
EXTRACTED_SOME = "Extracted {done}/{total} costumes to {folder}. Open them in the asset editing tools."
EXTRACTED_NONE = "Extracted {done}/{total} costumes."
NOTHING_CDN_ON = "Nothing was extracted: the game files of this costume are missing and could not be downloaded. See the log above."
NOTHING_CDN_OFF = ("Nothing was extracted: the game files of this costume are not on this device. "
                   "Turn on the option that downloads missing files and try again.")


def _say(job, words, **values):
    from adminui import i18n
    return i18n.tr(words, getattr(job, "lang", None) or os.environ.get("SIFAS_LANG")).format(**values)


def run_extract(job, params):
    x = _mod()
    base = "."
    platform = params.get("platform")
    if "platform" in params and platform not in ("auto", "android", "ios"):
        raise ValueError("Choose Android or iOS game assets.")
    paths = _games(x, base, platform)
    if not paths:
        if platform in GAMES:
            raise FileNotFoundError(f"No {GAMES[platform]} asset DB under assets/db.")
        raise FileNotFoundError(
            "No asset DB under assets/db — download or rebuild the game data first.")

    # Work list: batch = every costume matched by the character/search filters;
    # otherwise the single chosen costume.
    if params.get("batch"):
        selections = [it["value"] for it in costume_options(params)]
        if not selections:
            raise ValueError(_say(job, NO_MATCH))
    else:
        chosen = params.get("costume")
        if isinstance(chosen, (list, tuple)):
            selections = [str(m).strip() for m in chosen if str(m).strip()]
        elif chosen and str(chosen).strip():
            selections = [str(chosen).strip()]
        else:
            selections = []
        if not selections:
            raise ValueError(_say(job, PICK_FIRST))

    cid0 = (params.get("character") or "").strip()
    # Resolve the complete batch before writing files. Stale selections fail
    # clearly instead of being mistaken for asset paths or extracting a donor.
    work = [_resolve_pick(x, base, pick, cid0, lang=params.get("lang"))
            for pick in selections]
    out_dir = _extracted_dir()
    use_cdn = params.get("cdn", True)
    game_found = [p for p, s in x.detect_game_candidates() if s == "found"]
    pack_roots = x.build_pack_roots(base, None, game_found)
    cdn_base = x.DEFAULT_CDN_BASE if use_cdn else None

    total = len(work)
    done_ok, folders, refused = 0, [], []
    job.progress(0, total)
    with capture_stdout(job):
        # Model paths may be shared by Android and iOS, while bytes and
        # decryption keys differ. Separate their outputs and manifests.
        games = [_Game(x, path, name, os.path.join(out_dir, name) if name else out_dir, pack_roots, cdn_base)
                 for name, path in paths.items()]
        try:
            for i, (model, _cid, label) in enumerate(work):
                job.progress(i, total)
                having = [game for game in games if game.row(model)]
                if not having:
                    refused.append(_missing(x, base, model, label, platform, job))
                    print(refused[-1])
                    continue
                game = next((game for game in having if game.here(model)), having[0]) if len(having) > 1 else having[0]
                os.makedirs(game.out_dir, exist_ok=True)
                if _extract(game, model, label, params.get("recolour_variant", True)):
                    done_ok += 1
                    if game.out_dir not in folders:
                        folders.append(game.out_dir)
            for game in games:
                if game.manifest:
                    x.write_manifest(game.out_dir, game.manifest)
                    x.print_resolver_stats(game.resolver)
        finally:
            for game in games:
                game.resolver.cleanup()
                game.asset.close()
    job.progress(total, total)
    where = " + ".join(folders)
    if total > 1:
        return "\n".join([_say(job, EXTRACTED_SOME if where else EXTRACTED_NONE, done=done_ok, total=total, folder=where),
                          *dict.fromkeys(refused)])
    if refused:
        return refused[0]
    if not done_ok:
        return _say(job, NOTHING_CDN_ON if use_cdn else NOTHING_CDN_OFF)
    return _say(job, EXTRACTED, folder=where)


def _missing(x, base, model, label, platform, job):
    """Why a costume cannot be extracted: a mod can have a file for one game only."""
    lang = getattr(job, "lang", None)
    other = {"android": "ios", "ios": "android"}.get(platform)
    path = other and _pick_asset_db(x, base, platform=other)
    if path:
        asset = sqlite3.connect(path)
        try:
            if asset.execute("SELECT 1 FROM member_model WHERE asset_path = ?", (model,)).fetchone():
                return i18n.tr(NO_FILE, lang).format(name=label, game=GAMES[platform], other=GAMES[other])
        finally:
            asset.close()
    return i18n.tr(NO_MODEL, lang).format(name=label)
