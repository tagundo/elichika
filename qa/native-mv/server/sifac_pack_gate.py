"""Gate every SIFAC song pack before it gets its delivery name (hard failure).

Each .sifasmv writer stages the archive under a temporary name and calls require_song_pack_gate()
before it renames or links that file to the delivery name. A violation raises ValueError, the
temporary directory is removed, and no pack is published. The checks are:

- node scaling: the vendored nodescale_safe.gate (sha256 ce8a6d65..., rules R1-R5). With a
  reference (the pack a revision was built from) or the source root motion, each member body
  clip's world travel must equal it frame by frame, so a division hidden on Reference/Move fails.
- stage carrier + owned suits: a pack whose stage carries the shared performer lighting
  (ElichikaPerformerLighting) must not also own a cloned costume with its own shader (the
  Susume composer's require(not owned.get("suits")); both would light the member). The one
  exception is a retired slot costume kept only so saved decks never point at a missing suit:
  every member_model row of that suit uses either a stock pack or a payload of this pack with
  no Shader object (each material keeps its external stock AS/Member shader), so only the
  carrier can light it.
"""

from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZipFile

from nodescale_safe import Stop, gate, pack_payloads


CARRIER = "ElichikaPerformerLighting"
GATE_PATH = Path(__file__).resolve().with_name("nodescale_safe.py")
_SHOWN = 8


def gate_sha256():
    return sha256(GATE_PATH.read_bytes()).hexdigest()


def owned_suits(path):
    """{target: sorted m_suit ids} for every playback target whose catalog adds costumes."""
    owned = {}
    with ZipFile(path) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        for target in sorted(manifest.get("targets", {})):
            catalog = json.loads(archive.read(f"catalog/{target}.json"))
            suits = catalog.get("catalogs", {}).get("masterdata.db", {}).get("m_suit")
            if suits and suits.get("rows"):
                column = suits["columns"].index("id")
                owned[target] = sorted(row[column] for _, row in suits["rows"])
    return owned


def _after_rows(tables, name):
    table = tables.get(name)
    if not table:
        return []
    return [dict(zip(table["columns"], after)) for _, after in table["rows"] if after is not None]


def suit_model_packs(path):
    """{target: {m_suit id: sorted pack names of its member_model rows in every asset catalog}}."""
    found = {}
    with ZipFile(path) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        for target in sorted(manifest.get("targets", {})):
            catalogs = json.loads(archive.read(f"catalog/{target}.json")).get("catalogs", {})
            paths = {row.get("id"): row.get("model_asset_path")
                     for row in _after_rows(catalogs.get("masterdata.db", {}), "m_suit")}
            if not paths:
                continue
            packs = {suit: set() for suit in paths}
            for name, tables in catalogs.items():
                if name.startswith("asset_"):
                    for row in _after_rows(tables, "member_model"):
                        for suit, model in paths.items():
                            if model is not None and row.get("asset_path") == model:
                                packs[suit].add(row.get("pack_name"))
            found[target] = {suit: sorted(value, key=str) for suit, value in packs.items()}
    return found


def _shader_names(plain):
    import UnityPy

    return sorted(obj.read_typetree()["m_ParsedForm"]["m_Name"] for obj in UnityPy.load(plain).objects
                  if obj.type.name == "Shader")


def costume_shaders(path, payloads):
    """{m_suit id: why} for each owned costume whose model can light itself: a shipped model with Shader
    objects, or a costume without any member_model row. Stock packs (not shipped) carry no private shader."""
    private = {}
    for target, suits in suit_model_packs(path).items():
        for suit, packs in suits.items():
            if not packs:
                private[suit] = "no member_model row"
                continue
            for pack in packs:
                plain = payloads.get(f"static/{pack}")
                names = _shader_names(plain) if plain is not None else []
                if names:
                    private[suit] = f"{pack} ships {names[0]}" + (f" and {len(names) - 1} more" if len(names) > 1 else "")
    return dict(sorted(private.items()))


def stage_carriers(payloads):
    """Payload names whose Unity bundle holds the shared performer-lighting carrier."""
    import UnityPy

    found = []
    for name, plain in sorted(payloads.items()):
        environment = UnityPy.load(plain)
        if any(obj.type.name in ("GameObject", "Material") and obj.read().m_Name == CARRIER
               for obj in environment.objects):
            found.append(name)
    return found


def _describe(violations):
    shown = "; ".join(f"{item['rule']} {item['where']}: {item['detail']}" for item in violations[:_SHOWN])
    more = len(violations) - _SHOWN
    return shown + (f"; and {more} more" if more > 0 else "")


def require_song_pack_gate(staged, *, reference=None, source_travel=None, allow=None, require_proof=False):
    """Raise ValueError unless the staged pack passes the node-scaling gate and the carrier check."""
    try:
        violations, info = gate(staged, reference=reference, source_travel=source_travel, allow=allow,
                                require_proof=require_proof)
        suits = owned_suits(staged)
        payloads = pack_payloads(staged) if suits else {}
        carriers = stage_carriers(payloads) if suits else []
        private = costume_shaders(staged, payloads) if carriers else {}
    except Stop as error:
        raise ValueError(f"The node-scaling gate stopped on the pack: {error}") from None
    except Exception as error:
        raise ValueError(f"The node-scaling gate cannot read the pack: {error}") from error
    if violations:
        raise ValueError(f"The pack breaks costume node scaling ({len(violations)} violation(s)): "
                         + _describe(violations))
    if private:
        raise ValueError("The package embeds the stage performer-lighting carrier and unexpectedly owns a cloned "
                         f"costume: {suits} ({'; '.join(f'{suit}: {why}' for suit, why in private.items())}).")
    evaluated = isinstance(info.get("R5a"), list)
    receipt = {"gateSha256": gate_sha256(), "violations": 0, "packSha256": info["sha256"],
               "bodyClips": len(info.get("bodyClips", ())),
               "travelProof": ("reference" if reference is not None else "source root motion") if evaluated
               else "not evaluated (no reference or source root motion)"}
    if reference is not None:
        receipt["referenceSha256"] = info.get("reference", {}).get("sha256")
    if suits:
        receipt["ownedSuits"] = suits
    if carriers:
        # Reached only when no owned costume ships its own shader (retired slot costumes kept for saved decks).
        receipt["stockMaterialSuitsBesideCarrier"] = suits
    return receipt
