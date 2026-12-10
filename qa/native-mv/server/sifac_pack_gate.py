"""Gate every SIFAC song pack before it gets its delivery name (hard failure).

Each .sifasmv writer stages the archive under a temporary name and calls require_song_pack_gate()
before it renames or links that file to the delivery name. A violation raises ValueError, the
temporary directory is removed, and no pack is published. The checks are:

- node scaling: the vendored nodescale_safe.gate (sha256 ce8a6d65..., rules R1-R5). With a
  reference (the pack a revision was built from) or the source root motion, each member body
  clip's world travel must equal it frame by frame, so a division hidden on Reference/Move fails.
- stage carrier + owned suits: a pack whose stage carries the shared performer lighting
  (ElichikaPerformerLighting) must not also own a cloned costume. This is the same check as
  the Susume composer's require(not owned.get("suits")).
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
        carriers = stage_carriers(pack_payloads(staged)) if suits else []
    except Stop as error:
        raise ValueError(f"The node-scaling gate stopped on the pack: {error}") from None
    except Exception as error:
        raise ValueError(f"The node-scaling gate cannot read the pack: {error}") from error
    if violations:
        raise ValueError(f"The pack breaks costume node scaling ({len(violations)} violation(s)): "
                         + _describe(violations))
    if carriers:
        raise ValueError("The package embeds the stage performer-lighting carrier and unexpectedly owns a cloned "
                         f"costume: {suits}.")
    evaluated = isinstance(info.get("R5a"), list)
    receipt = {"gateSha256": gate_sha256(), "violations": 0, "packSha256": info["sha256"],
               "bodyClips": len(info.get("bodyClips", ())),
               "travelProof": ("reference" if reference is not None else "source root motion") if evaluated
               else "not evaluated (no reference or source root motion)"}
    if reference is not None:
        receipt["referenceSha256"] = info.get("reference", {}).get("sha256")
    if suits:
        receipt["ownedSuits"] = suits
    return receipt
