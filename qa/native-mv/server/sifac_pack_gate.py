"""Gate every SIFAC song pack before it gets its delivery name (hard failure).

Each .sifasmv writer stages the archive under a temporary name and calls require_song_pack_gate()
before it renames or links that file to the delivery name. A violation raises ValueError, the
temporary directory is removed, and no pack is published. The checks are:

- node scaling: the vendored nodescale_safe.gate (sha256 ce8a6d65..., rules R1-R5). With a
  reference or the source root motion, each member body clip's world travel must equal it frame
  by frame, so a division hidden on Reference/Move fails.
- travel proof (on by default): every member body clip must be proven undivided by one of
    * the source root motion it was baked from (source_travel), or
    * a reference pack whose matching body clip is a travel anchor, or
    * being byte for byte a travel anchor itself.
  A travel anchor (data/sifac_body_travel_anchors.json) is a body clip whose travel was proven
  against the source. A revision writer's own input is not proof by itself: an input that already
  carries a division would equal its output. Without a proof the pack is refused.
- stage carrier + owned suits: a pack whose stage carries the shared performer lighting
  (ElichikaPerformerLighting) must not own any costume. Members wear their own suits, so each
  suit's own node scaling applies (the Susume composer's require(not owned.get("suits"))).
"""

from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZipFile

from nodescale_safe import Stop, gate, member_body_clips, pack_payloads


CARRIER = "ElichikaPerformerLighting"
GATE_PATH = Path(__file__).resolve().with_name("nodescale_safe.py")
ANCHORS_PATH = Path(__file__).resolve().parent / "data" / "sifac_body_travel_anchors.json"
ANCHORS_SCHEMA = "elichika.sifac-body-travel-anchors/1"
CARRIER_SUIT_REFUSAL = ("The package embeds the stage performer-lighting carrier and unexpectedly owns a cloned "
                        "costume")
# An update that drops a costume a previous version owned needs the installer that repairs every saved use
# of it (mv_song_pack.CAPABILITIES); older installers refuse a target that requires it.
RETIRED_REPAIR = "retired-costume-repair/1"
RETIRED_REFUSAL = "The update retires costumes but does not require the installer's retired-costume repair"
UNPROVEN = ("The pack's member body travel is not proven undivided")
_SHOWN = 8


def gate_sha256():
    return sha256(GATE_PATH.read_bytes()).hexdigest()


def load_anchors(path=ANCHORS_PATH):
    """{clip raw sha256: anchor entry} of the body clips whose travel was proven against the source."""
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    anchors = document.get("anchors") if isinstance(document, dict) else None
    if not isinstance(anchors, dict) or document.get("schema") != ANCHORS_SCHEMA:
        raise ValueError("The body travel anchor list is invalid.")
    for digest, entry in anchors.items():
        if len(digest) != 64 or not isinstance(entry, dict) or not isinstance(entry.get("clip"), str):
            raise ValueError("The body travel anchor list is invalid.")
    return anchors


def body_clips(payloads):
    """{(clip name, pathId): {"payload", "clipSha256"}} of the member body clips in decrypted payloads."""
    import UnityPy

    found = {}
    for name, plain in sorted(payloads.items()):
        for obj in member_body_clips(list(UnityPy.load(plain).objects)):
            found[(obj.read_typetree()["m_Name"], obj.path_id)] = {
                "payload": name, "clipSha256": sha256(obj.get_raw_data()).hexdigest()}
    return found


def _matching(reference, clip, path_id):
    """The reference clips the gate compares with (nodescale_safe._reference_match)."""
    same = [value for (name, pid), value in reference.items() if name == clip and pid == path_id]
    return same or [value for (name, _), value in reference.items() if name == clip]


def travel_proofs(staged_clips, anchors, *, reference_clips=None, source_names=()):
    """({(clip, pathId): proof}, [unproven "clip (payload)"]) for the staged pack's body clips."""
    proofs, unproven = {}, []
    for (clip, path_id), entry in sorted(staged_clips.items(), key=lambda item: (item[0][0], item[0][1])):
        if clip in source_names:
            proofs[(clip, path_id)] = "source root motion"
            continue
        matches = _matching(reference_clips, clip, path_id) if reference_clips is not None else []
        if matches and all(match["clipSha256"] in anchors for match in matches):
            proofs[(clip, path_id)] = "anchored reference"
        elif entry["clipSha256"] in anchors:
            proofs[(clip, path_id)] = "anchored body clip"
        else:
            unproven.append(f"{clip} ({entry['payload']}, clip sha256 {entry['clipSha256'][:16]})")
    return proofs, unproven


def _catalog_suits(raw):
    suits = json.loads(raw).get("catalogs", {}).get("masterdata.db", {}).get("m_suit")
    if not suits or not suits.get("rows"):
        return set()
    column = suits["columns"].index("id")
    return {row[column] for _, row in suits["rows"] if row is not None}


def owned_suits(path):
    """{target: sorted m_suit ids} for every playback target whose catalog adds costumes."""
    owned = {}
    with ZipFile(path) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        for target in sorted(manifest.get("targets", {})):
            suits = _catalog_suits(archive.read(f"catalog/{target}.json"))
            if suits:
                owned[target] = sorted(suits)
    return owned


def retired_suits(path):
    """{target: (sorted m_suit ids a predecessor catalog owned and this one drops, declared requirements)}."""
    retired = {}
    with ZipFile(path) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        names = archive.namelist()
        for target, profile in sorted(manifest.get("targets", {}).items()):
            current = _catalog_suits(archive.read(f"catalog/{target}.json"))
            previous = set()
            for name in names:
                if name.startswith(f"catalog/{target}.previous") and name.endswith(".json"):
                    previous |= _catalog_suits(archive.read(name))
            if previous - current:
                retired[target] = sorted(previous - current), list(profile.get("requires", ()))
    return retired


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


def require_song_pack_gate(staged, *, reference=None, source_travel=None, allow=None, require_proof=True):
    """Raise ValueError unless the staged pack passes the node-scaling gate, the travel proof and the carrier check.

    reference: a pack to compare each body clip's world travel with (a revision writer's input). It proves
    the travel only where its matching body clip is a travel anchor. source_travel: {clip name: source root
    motion samples} from the converter. require_proof=False skips only the proof requirement (tests).
    """
    try:
        violations, info = gate(staged, reference=reference, source_travel=source_travel, allow=allow,
                                require_proof=False)
        payloads = pack_payloads(staged)
        staged_clips = body_clips(payloads)
        anchors = load_anchors() if staged_clips else {}
        reference_clips = body_clips(pack_payloads(reference)) if reference is not None and staged_clips else None
        suits = owned_suits(staged)
        carriers = stage_carriers(payloads) if suits else []
        retired = retired_suits(staged)
    except Stop as error:
        raise ValueError(f"The node-scaling gate stopped on the pack: {error}") from None
    except Exception as error:
        raise ValueError(f"The node-scaling gate cannot read the pack: {error}") from error
    if violations:
        raise ValueError(f"The pack breaks costume node scaling ({len(violations)} violation(s)): "
                         + _describe(violations))
    proofs, unproven = travel_proofs(staged_clips, anchors, reference_clips=reference_clips,
                                     source_names=set(source_travel or ()))
    if unproven and require_proof:
        raise ValueError(f"{UNPROVEN}: {'; '.join(unproven[:_SHOWN])}. Give the source root motion the clip was "
                         "baked from (--nodescale-source-travel), or a reference pack whose body clip is a travel "
                         f"anchor (--nodescale-reference; anchors: {ANCHORS_PATH.name}).")
    if carriers:
        raise ValueError(f"{CARRIER_SUIT_REFUSAL}: {suits}. Members wear their own costumes, so the pack must not "
                         "own m_suit rows.")
    undeclared = {target: ids for target, (ids, requires) in retired.items() if RETIRED_REPAIR not in requires}
    if undeclared:
        raise ValueError(f"{RETIRED_REFUSAL}: {undeclared}. Add \"requires\": [\"{RETIRED_REPAIR}\"] to each target, so "
                         "an installer that cannot give players the original costume back refuses the pack.")
    kinds = sorted(set(proofs.values()))
    receipt = {"gateSha256": gate_sha256(), "violations": 0, "packSha256": info["sha256"],
               "bodyClips": len(staged_clips),
               "travelProof": ("no member body clips" if not staged_clips else
                               "not proven (proof not required)" if unproven else " + ".join(kinds))}
    if staged_clips:
        receipt["bodyClipProofs"] = [{"clip": clip, "pathId": path_id, "clipSha256": staged_clips[(clip, path_id)]
                                      ["clipSha256"], "proof": proofs.get((clip, path_id), "not proven")}
                                     for clip, path_id in sorted(staged_clips)]
    if reference is not None:
        receipt["referenceSha256"] = info.get("reference", {}).get("sha256")
    if suits:
        receipt["ownedSuits"] = suits
    if retired:
        receipt["retiredSuits"] = {target: ids for target, (ids, _) in retired.items()}
    return receipt
