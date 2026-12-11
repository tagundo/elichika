"""Give every source laser emitter its own BeamMesh draw, its own Unity path and its own name.

The PS4 laser loader (eboot 0x22c2e0, research r18) creates one emitter object for every stage joint whose name
starts with a kind-2 gimmick's attachment and keeps it in that gimmick's own emitter vector (g+0x1a0). The vector has
no fixed size, and two gimmicks whose attachments match the same joint each create their own emitter on it, both
bound to that joint's matrix. ``sifac_native_laser.compile_schedule`` (ModTools 571e5e1) lists them in that order: one
row per (lane, matched joint). On the 30 PS4 stages (census of every stage x song with that schedule):

* st013 schedules up to 14 emitters (0510 and 44 other songs), st019 up to 12 (74 songs), st017 8;
* st017 (rows 34/35 and 36/37) and st019 (rows 2 and 3) bind two lanes to the same joints, so two rows name the
  same joint, and an emitter path ``<joint>/BeamMesh`` would be ambiguous (``Transform.Find`` and the Unity path
  hash bind only one of them, and the stage writer refuses two ``BeamMesh`` siblings);
* st002 has two lanes with the same label (records 53 and 54, ``laserbeamB1``) on different joints, so two rows share
  an emitter name, which the standalone rig keys its emitters by.

Repeated NODE names (st019 house/roof joints, decoded as ``<name>_dup``) are not laser joints on any stage.

``place`` resolves all three without dropping an emitter: a joint that carries one emitter keeps the previous draw
``<joint>/BeamMesh`` (unchanged output for every stage that compiled before); a joint that carries several gives each
of them an identity carrier joint, ``<joint>/BeamEmitterNN/BeamMesh`` with NN counting that joint's emitters from 01
in schedule order, so every emitter is its own draw with its own path under the source joint's matrix, as in the
engine. A repeated emitter name keeps its first row and gives the later ones ``<name>@<joint name>`` (plus ``~n``
only if that is taken too).

Emitter counts: the packet stores the count as a u16 and the client keeps the emitters in a vector, so the format
limit ``MAX_EMITTERS`` is the only structural limit (the old cap of 8 was a fixture bound from the 0540/st004 build,
not a client or engine limit). The standalone Timeline route has no client code for lasers and takes up to
``MAX_EMITTERS`` now. The editor packet is decoded by the runtime adapter (mv_stage_motion.h ``decodeBeams``); clients
up to this change refuse more than ``SHIPPED_EDITOR_MAX_EMITTERS``, so editor packets keep that cap
(``EDITOR_MAX_EMITTERS``) until the raised decoder ships in a client release and passes its device check.

The standalone route keeps its Timeline byte budget (``stage_timeline_transforms.stream_motion``, K4 = 2 * MAX_BYTES):
the per-tick bone keys of st019's 12 floor emitters on 0510 alone need 1,008,072 keys (20.2 MB), so that build is
refused there, loudly, not trimmed.
"""

from collections import Counter

BEAM = "BeamMesh"
CARRIER = "BeamEmitter{:02d}"
MAX_EMITTERS = 0xFFFF
SHIPPED_EDITOR_MAX_EMITTERS = 8
# Raise to MAX_EMITTERS once a client release carries the raised mv_stage_motion.h decodeBeams and the device check
# (more than 8 emitters and shared-joint carriers in the editor preview) passes.
EDITOR_MAX_EMITTERS = SHIPPED_EDITOR_MAX_EMITTERS


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def place(paths, emitters):
    """Return one ``(joint index, carrier name or None, beam path, emitter name)`` per scheduled emitter, in order.

    ``paths`` are the stage joint paths (index = hierarchy node), ``emitters`` the ``compile_schedule`` rows. A
    laser joint path that occurs twice in ``paths`` (two decoded joints with one Unity path) is refused, not guessed.
    """
    _require(len(emitters) <= MAX_EMITTERS, f"A stage packet holds at most {MAX_EMITTERS} laser emitters.")
    index, repeated = {}, set()
    for position, path in enumerate(paths):
        if path in index:
            repeated.add(path)
        index.setdefault(path, position)
    joints = [row["path"] for row in emitters]
    for joint in joints:
        _require(joint in index, f"The laser joint {joint!r} is not a stage joint.")
        _require(joint not in repeated, f"Two stage joints share the laser attachment path {joint!r}.")
    per_joint = Counter(joints)
    children = {}
    for position, path in enumerate(paths):
        parent, _, name = path.rpartition("/")
        children.setdefault(parent, set()).add(name)
    seen_joint, names, placed = Counter(), Counter(row["name"] for row in emitters), []
    used = set()
    for row in emitters:
        joint = row["path"]
        seen_joint[joint] += 1
        carrier = None
        if per_joint[joint] > 1:
            carrier = CARRIER.format(seen_joint[joint])
            _require(carrier not in children.get(joint, ()) and BEAM not in children.get(joint, ()),
                     f"The laser joint {joint!r} already has a child named {carrier} or {BEAM}.")
        else:
            _require(BEAM not in children.get(joint, ()), f"The laser joint {joint!r} already has a {BEAM} child.")
        name = row["name"]
        if name in used:
            leaf = joint.rsplit("/", 1)[-1]
            name, count = f"{row['name']}@{leaf}", 1
            while name in used or name in names:
                count += 1
                name = f"{row['name']}@{leaf}~{count}"
        used.add(name)
        beam = "/".join(part for part in (joint, carrier, BEAM) if part)
        placed.append((index[joint], carrier, beam, name))
    return placed
