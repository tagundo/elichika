"""Ledger rows of the authored motion tracks port_song P3 dropped (sifac_anim_retarget --drop-unbound-tracks).

P3 retargets each slot's SIFAC take with the slot's rest model (mod_NN_*.bmarc) as the source bind. A take may animate
bones that rest model does not have; P3 skips those tracks instead of refusing the song, and its result names them per
slot (bodies[].droppedTracks, with bodies[].droppedKeys their key counts). Each one gets a "dropped" ledger row here,
record song:<id>/slot<n>/motion/track/<bone>, with the reason of its kind (KINDS):
  prop    the root of a hand prop (sensu_mode_root: the fan). Prop motion is not ported: the port has no prop model.
  limb    extra arm / hand bones (armL_04, armL_05, armR_04, armR_05, handL_06, handR_06): no SIFAS bone carries them.
  other   any other bone the rest model lacks (XRefs in 1480).
A P3 result without droppedTracks (made before the option) dropped nothing: the retarget refused any such track then.
"""

import re

HANDLER = "sifac_anim_retarget --drop-unbound-tracks (port_song P3)"
PROPS = {"sensu_mode_root": "the fan (sensu)"}
_PROP = re.compile(r"\A[a-z]+_mode_root\Z")  # lower-case prop roots; the cast's own roots are <Cast>_model_root
_LIMB = re.compile(r"\A(?:arm|hand)[LR]_\d+\Z")


def kind(bone):
    """"prop", "limb" or "other" (module docstring)."""
    if bone in PROPS or _PROP.match(bone):
        return "prop"
    return "limb" if _LIMB.match(bone) else "other"


def _keys(counts):
    if not counts:
        return "key counts not recorded"
    return "keys " + ", ".join(f"{name} {counts[name]}" for name in ("translation", "rotation", "scale")
                               if name in counts)


def reason(bone, body):
    rest, motion = body.get("restModel", "the slot's rest model"), body.get("motion", "the slot's take")
    keys = _keys((body.get("droppedKeys") or {}).get(bone))
    found = kind(bone)
    if found == "prop":
        what = PROPS.get(bone, "a hand prop")
        return (f"Prop motion not ported: no prop model. {motion} animates the prop root {bone} ({what}); the rest "
                f"model {rest} has no such bone and the port carries no prop model, so P3 skipped the track ({keys}). "
                "The performer's own bones are retargeted as authored.")
    if found == "limb":
        return (f"Extra arm/hand bone without a SIFAS bone: {motion} animates {bone}, which the rest model {rest} "
                "does not have, and the SIFAS member skeleton has no such bone either (its arm and hand bones are "
                f"the core humanoid set; the roll bones follow the arm twist), so P3 skipped the track ({keys}). The "
                "bound arm and hand bones are retargeted as authored.")
    return (f"The rest model {rest} has no bone {bone}, so the track of {motion} has nothing to drive in the port; "
            f"P3 skipped it ({keys}).")


def dropped_track_rows(song, p3):
    """(ledger rows, record identities) for every track the P3 result dropped, in slot then bone order."""
    from sifac_port_ledger import row

    rows, records = [], []
    for body in sorted((p3 or {}).get("bodies", ()), key=lambda item: item["position"]):
        for bone in sorted(body.get("droppedTracks") or ()):
            record = f"song:{song}/slot{body['position']}/motion/track/{bone}"
            source = {key: body[key] for key in ("motion", "restModel") if key in body}
            counts = (body.get("droppedKeys") or {}).get(bone)
            rows.append(row(record, "motion.track", "dropped", handler=HANDLER, reason=reason(bone, body),
                            source={**source, "kind": kind(bone), **({"keys": counts} if counts else {})}))
            records.append(record)
    return rows, records
