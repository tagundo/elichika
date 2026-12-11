"""port_song step PD: the SIFAC stage depth of field of one song, per frame (decision D24).

The scene timeline scene_<id>_000_default.btlb drives the stage DoF through ops 105-112 (135/136 only flip the
camera-mode lock, which state 0, the stage camera, never reads). ModTools ``sifac_stage_dof_schedule`` replays the
eboot's listener, per-frame update and submit in exact f32; this step runs it on the song's own events and writes the
result in the form libfovmod (Elichika b5450f3e) reads:

- the stage gets the drawless carrier ``ElichikaStageRig/ElichikaSifacDepthOfField`` (the four GLES3 passes of the
  Susume R19 carrier, materials in the stage's existing sharedAssets CAB) with two direct children ``Near`` and
  ``Far``. Their localPosition is (start, end, rate) of the submitted near / far block; the static value is the
  first rendered frame.
- the composed Timeline's stage clip ``ElichikaStageTransforms`` gets one position binding per child, keyed with hold
  keys on the 60 fps audio-frame grid (time n/60 holds the value of audio frame n). Hold keys evaluate to their value
  bit for bit; every existing curve and key is kept.
- the composite's authored ``_SifacDofNear`` / ``_SifacDofFar`` are the stage defaults with both rates zero. A client
  with b5450f3e accepts that because the children are animated and reads the children every frame; a client
  without it (GL 2026.12.08.2, JP 2026.12.10.1: static DoF of 284d6bc4) rejects a carrier whose rates are all zero
  ("depth-of-field carrier rejected"), so it shows no DoF and its diffusion is unchanged; older clients never look
  for the marker.

Clock: the eboot's camera time of a rendered frame is floor(audio seconds * 60) + lead, lead = s_music_datas +0x104
(sourceFrameAtAudioZero, the value at Live+0x2498); the stage init seeks to lead. The camera track of the port uses
the same lead, so audio frame n shows camera frame lead + n here and in the camera.

Values come from the source only: the events, the stage LGT dofData (the defaults: the only DoF record of the stage
PAC; which record the eboot copies is not traced, see the ledger), s_camera_common_env_datas (autofocus P). Autofocus
(112 with a nonzero flag) also needs the camera position (BSCAM translation), the camera FOV (BSCAM FOV in degrees
taken as camera +0x420 in radians: the axis is not traced) and the Camera_Interest world position (camera BMARC, keys
joined linearly: the eboot's interpolation is not traced). Those frames are ledgered approximated; every other frame
is checked to be independent of them. A song with op 106 (member bone at model+0x418a, not decoded) or ops 130/131
(not modeled) is not written: its DoF rows are deferred.
"""

from bisect import bisect_left, bisect_right
from hashlib import sha256
import json
import math
from pathlib import Path
from struct import iter_unpack, pack, unpack
from zlib import crc32

import numpy as np
import UnityPy


SCHEMA = "sifac-port-dof/1"
RULE = ("D24 per-frame stage DoF: eboot simulator on scene_<id>_000_default.btlb, lead = s_music_datas +0x104, "
        "defaults = stage LGT dofData, Near/Far children of ElichikaSifacDepthOfField, hold keys at n/60 in "
        "ElichikaStageTransforms, authored rates 0")
MARKER = "ElichikaSifacDepthOfField"
CHILDREN = ("Near", "Far")
PASSES = ("Downsample", "FilterX", "FilterY", "Composite")
SHADER_PREFIX = "Hidden/Elichika/SifacDepthOfField/"
STAGE_CLIP = "ElichikaStageTransforms"
RATE = 60
SENTINEL = -3.4028234663852886e38
MAX_CLIP_BYTES = 10 << 20       # stage_timeline_transforms: MAX_BYTES * 2
DOF_OPS = (105, 106, 107, 109, 110, 111, 112)
DEFERRED_OPS = {106: "op 106 member DoF: the member bone (model+0x418a) and the member lookup 0xb9740 are not decoded",
                130: "op 130 calls the camera controller; its effect on the DoF state is not traced",
                131: "op 131 calls the camera controller; its effect on the DoF state is not traced"}
CLIENT = "Elichika b5450f3e (libfovmod: animated Near/Far children of the DoF carrier)"
F = np.float32

STEP = "_SifacDofStep"
BLURRED = "_SifacDofBlurred"
DEPTH = "_SifacDofDepth"
CAMERA = "_SifacDofCamera"
NEAR = "_SifacDofNear"
FAR = "_SifacDofFar"
SAMPLER = (4, (0., 0., 0., 0.))
VECTOR = (1, (0., 0., 0., 0.))

# The four passes are the GLSL of the Susume R19 DoF carrier (the static DoF that libfovmod 284d6bc4 validates).
_DOWNSAMPLE = b"""
uniform highp vec4 _SifacDofStep;

void main() {
    vec2 stepUv = _SifacDofStep.xy;
    vec2 other = vec2(stepUv.x, -stepUv.y);
    SV_Target0 = 0.25 * (texture(_MainTex, uv + stepUv) + texture(_MainTex, uv - stepUv)
                      + texture(_MainTex, uv + other) + texture(_MainTex, uv - other));
}
"""

_GAUSSIAN = b"""
uniform highp vec4 _SifacDofStep;

void main() {
    vec2 stepUv = FILTER_AXIS;
    vec2 inner = stepUv * 1.384615421295166;
    vec2 outer = stepUv * 3.230769157409668;
    SV_Target0 = texture(_MainTex, uv) * 0.4054054021835327
        + (texture(_MainTex, uv - inner) + texture(_MainTex, uv + inner)) * 0.227027028799057
        + (texture(_MainTex, uv - outer) + texture(_MainTex, uv + outer)) * 0.07027027010917664;
}
"""

_COMPOSITE = b"""
uniform highp sampler2D _SifacDofBlurred;
uniform highp sampler2D _SifacDofDepth;
uniform highp sampler2D _CameraDepthTexture;
uniform highp vec4 _SifacDofCamera;
uniform highp vec4 _SifacDofNear;
uniform highp vec4 _SifacDofFar;

void main() {
    vec4 sharp = texture(_MainTex, uv);
    float mode = _SifacDofCamera.w;
    if (mode == 0.0) {
        SV_Target0 = sharp;
        return;
    }
    if (mode == 3.0) {
        // Preserve the raw main eye depth in the export's private RFloat
        // target, before the separately rendered overlay changes camera state.
        SV_Target0 = vec4(sharp.r, 0.0, 0.0, 1.0);
        return;
    }
    float raw = mode == 1.0 ? texture(_CameraDepthTexture, uv).r : texture(_SifacDofDepth, uv).r;
    float deviceDepth = mix(raw, 1.0 - raw, _SifacDofCamera.z);
    float nearClip = _SifacDofCamera.x;
    float farClip = _SifacDofCamera.y;
    // Equivalent to projection-inverse view Z for a perspective scene camera
    // with Unity's GPU device-range and Z direction.
    float distance = nearClip * farClip / (farClip - deviceDepth * (farClip - nearClip));
    float nearMix = 0.0;
    if (_SifacDofNear.z > 0.0) {
        nearMix = clamp((_SifacDofNear.y - distance) / (_SifacDofNear.y - _SifacDofNear.x), 0.0, 1.0)
                * _SifacDofNear.z;
    }
    float farMix = 0.0;
    if (_SifacDofFar.z > 0.0) {
        farMix = clamp((distance - _SifacDofFar.x) / (_SifacDofFar.y - _SifacDofFar.x), 0.0, 1.0)
               * _SifacDofFar.z;
    }
    SV_Target0 = vec4(mix(sharp.rgb, texture(_SifacDofBlurred, uv).rgb, nearMix + farMix), 1.0);
}
"""


class DofError(ValueError):
    pass


def check(condition, message):
    if not condition:
        raise DofError(message)


def f32(value):
    return float(F(value))


def _bits(value):
    return int(np.array([value], dtype=np.float32).view(np.uint32)[0])


def schedule_module():
    try:
        from webtools.core import sifac_stage_dof_schedule as schedule
    except ImportError as error:
        raise DofError("The DoF step needs ModTools 318ded4 or later (webtools.core.sifac_stage_dof_schedule) as "
                       "tools.modtools.") from error
    return schedule


# ------------------------------------------------------------------------------------------------------ source data

def scene_name(song, written):
    """The song's scene default timeline (the BTLB with the DoF ops): scene_<id>_000_default.btlb."""
    name = f"scene_{song}_000_default.btlb"
    check(name in written, f"{song}: the song PACs hold no {name} (the scene timeline with the DoF ops).")
    return name


def scene_events(raw):
    """[(track index, event)] of every start reference, as ModTools read_timeline lists them."""
    from webtools.core.sifac_stage_timeline import read_timeline

    return [(track["index"], event) for track in read_timeline(raw) for event in track["events"]]


def stage_defaults(pac_raw):
    """The six DoF defaults (nearStart, nearEnd, nearRate, farStart, farEnd, farRate) of the stage LGT dofData."""
    from webtools.core import sifac_stage_source
    from webtools.core.sifac_stage_lighting import parse_stage_light_data

    native = sifac_stage_source.decoder_modules()[0]
    found = []

    def walk(data, prefix):
        for name, value in sorted(sifac_stage_source._arc(data, native).items()):
            if name.endswith(".pac"):
                walk(value, f"{prefix}{name}/")
            elif name.rsplit("/", 1)[-1] == "light_data.lgt":
                found.append((prefix + name, value))

    walk(pac_raw, "")
    check(len(found) == 1, f"The stage PAC holds {len(found)} light_data.lgt entries; expected one.")
    entry, lgt = found[0]
    dof = parse_stage_light_data(lgt)["sections"].get("dofData") or {}
    keys = ("nearStart", "nearEnd", "nearRate", "farStart", "farEnd", "farRate")
    check(all(key in dof and math.isfinite(dof[key]) for key in keys), "The stage LGT has no complete dofData.")
    return {"values": [f32(dof[key]) for key in keys], "entry": entry, "lgtSha256": sha256(lgt).hexdigest()}


class _Channel:
    """A keyed channel sampled like mv_studio_sifac_camera: hold keys keep their value, others join linearly."""

    def __init__(self, keys, base, holds=()):
        self.times = [frame for frame, _ in keys]
        self.values = [value for _, value in keys] or [base]
        self.holds = set(holds)
        check(all(a < b for a, b in zip(self.times, self.times[1:])), "A camera channel has unordered keys.")

    def sample(self, frame):
        right = bisect_right(self.times, frame)
        if right == 0 or not self.times:
            return self.values[0], False
        left = right - 1
        if right == len(self.times) or self.times[left] == frame or self.times[left] in self.holds:
            return self.values[left], False
        a, b = self.values[left], self.values[right]
        t = (frame - self.times[left]) / (self.times[right] - self.times[left])
        return tuple(x + (y - x) * t for x, y in zip(a, b)), a != b


def _vec(value):
    return (value.x, value.y, value.z)


def camera_inputs(bscam_raw, bmarc_raw, *, names=("camera.bscam", "camera.bmarc")):
    """inputs(frame, camera time) for the simulator, and what each autofocus frame read.

    camera +0x3d4: the BSCAM translation (the port camera's source space, Y up); camera +0x420: the BSCAM FOV in
    degrees as f32 radians (assumption: which BSCAM axis feeds +0x420 is not traced); Camera_Interest: the keyed
    translation of the camera BMARC node joined linearly between keys (assumption) and carried to world by its parent's
    bind matrix (bml_axisNode, Z up -> Y up). Any other animated ancestor is refused.
    """
    from webtools.core import sifac_stage_source

    schedule = schedule_module()
    _, bmarc, *_ = sifac_stage_source.decoder_modules()
    camera = bmarc.parse_bscam(bscam_raw, names[0]).camera
    check(camera is not None and camera.fps == RATE, "The BSCAM camera is not a 60 fps camera.")
    position = _Channel([(f, _vec(v)) for f, v in camera.translation], _vec(camera.base_pos),
                        camera.translation_holds)
    fov = _Channel([(f, (v,)) for f, v in camera.fov], (camera.base_fov,), camera.fov_holds)
    archive = bmarc.parse_bmarc(bmarc_raw, names[1])
    bones = {bone.name: bone for bone in archive.model.bones} if archive.model else {}
    interest = bones.get("Camera_Interest")
    tracks = {track.bone_name: track for animation in archive.animations for track in animation.tracks}
    ancestors, parent = [], None
    if interest is not None:
        check(sum(bone.name == "Camera_Interest" for bone in archive.model.bones) == 1,
              "The camera BMARC has more than one Camera_Interest node.")
        parent = bones.get(interest.parent_name) if interest.parent_name else None
        node = parent
        while node is not None:
            ancestors.append(node.name)
            node = bones.get(node.parent_name) if node.parent_name else None
        check(not any(name in tracks for name in ancestors), "A Camera_Interest ancestor is animated (not modeled).")
        track = tracks.get("Camera_Interest")
        local = _Channel([(f, _vec(v)) for f, v in track.translation] if track else [],
                         _vec(interest.local_matrix.translation_part()))
    seen = {"interpolatedInterest": set(), "beyondCamera": set()}
    rad = F(math.pi / 180)

    def inputs(frame, time):
        t = float(time)
        if t > camera.end_frame:
            seen["beyondCamera"].add(frame)
        where, _ = position.sample(t)
        (degrees,), _ = fov.sample(t)
        world = None
        if interest is not None:
            point, joined = local.sample(t)
            if joined:
                seen["interpolatedInterest"].add(frame)
            if parent is not None:
                vector = type(parent.world_matrix.translation_part())
                moved = parent.world_matrix.transform_point(vector(*point))
                point = (moved.x, moved.y, moved.z)
            world = tuple(F(v) for v in point)
        return schedule.FrameInputs(camera_position=tuple(F(v) for v in where), camera_fov=F(F(degrees) * rad),
                                    interest_position=world)

    info = {"cameraEnd": camera.end_frame, "interest": interest is not None, "interestParents": ancestors,
            "interestKeys": len(tracks["Camera_Interest"].translation) if "Camera_Interest" in tracks else 0}
    return inputs, seen, info


def _shifted(inputs):
    """The same inputs moved, for the check that frames outside autofocus never read them."""
    schedule = schedule_module()

    def moved(frame, time):
        base = inputs(frame, time)
        shift = lambda point, d: None if point is None else tuple(F(F(v) + F(d)) for v in point)  # noqa: E731
        return schedule.FrameInputs(camera_position=shift(base.camera_position, 0.75),
                                    camera_fov=F(F(base.camera_fov) * F(0.5)),
                                    interest_position=shift(base.interest_position, -0.5))
    return moved


def simulate(raw, *, defaults, lead, frames, env_p, inputs):
    """FrameRecords (0 = the stage init at camera time lead, n + 1 = audio frame n), the autofocus flag after each
    record, and every command the listener took after the init as (record, opcode, payload)."""
    schedule = schedule_module()
    autofocus, fired = [], []

    def observer(frame, sim, player):
        autofocus.append(bool(sim.autofocus))
        if frame == 0:
            listener = sim.command
            sim.command = lambda opcode, payload: (fired.append((len(autofocus), opcode, bytes(payload))),
                                                   listener(opcode, payload))[1]

    times = [F(F(n) + F(lead)) for n in range(frames)]
    records = schedule.simulate(raw, defaults=defaults, init_time=F(lead), camera_times=times, dt=1.0,
                                env_p=env_p, inputs=inputs, observer=observer)
    return records, autofocus, fired


# ----------------------------------------------------------------------------------------------- client semantics

def _within(value, low, high):
    value = F(value)
    return bool(np.isfinite(value)) and F(low) <= value <= F(high)


def range_valid(vector):
    """libfovmod b5450f3e range_valid (also the per-range check of the 284d6bc4 load)."""
    x, y, z, w = (F(v) for v in vector)
    return bool(_within(x, 0, 100000) and _within(y, x, 100000) and _within(z, 0, 1) and w == 0
                and (z == 0 or F(y - x) >= F(0.0001)))


def ranges_ordered(near, far):
    return bool(F(near[2]) == 0 or F(far[2]) == 0 or F(near[1]) <= F(far[0]))


def old_client_accepts(near, far):
    """depth_controls of GL 2026.12.08.2 / JP 2026.12.10.1 (284d6bc4, without b5450f3e)."""
    return bool(range_valid(near) and range_valid(far) and (F(near[2]) > 0 or F(far[2]) > 0)
                and ranges_ordered(near, far))


def new_client_accepts(near, far, *, animated):
    """depth_controls of b5450f3e."""
    return bool(range_valid(near) and range_valid(far) and (animated or F(near[2]) > 0 or F(far[2]) > 0)
                and ranges_ordered(near, far))


def client_frames(values, authored):
    """What b5450f3e update_ranges shows per frame: {"rejected": frames with any value kept, "shown": [(near, far)]}."""
    current = [tuple(authored[0]), tuple(authored[1])]
    rejected, shown = [], []
    for frame, pair in enumerate(zip(values["Near"], values["Far"])):
        following, bad = list(current), False
        for index, read in enumerate(pair):
            vector = (*read, 0.)
            if range_valid(vector):
                following[index] = tuple(F(v) for v in vector)
            else:
                bad = True
        if not ranges_ordered(*following):
            following, bad = list(current), True
        current = following
        shown.append(tuple(current))
        if bad:
            rejected.append(frame)
    return {"rejected": rejected, "shown": shown}


# --------------------------------------------------------------------------------------------------- stage carrier

def _shader(donor, name, code, properties):
    from sifac_stage_diffusion import VERTEX, _PASS_STATE
    from stage_shaft_program import assemble_transparent_program, make_transparent_stage_shader

    program = assemble_transparent_program(donor, VERTEX, code)
    tree = make_transparent_stage_shader(donor, program, SHADER_PREFIX + name, _PASS_STATE, properties)
    subshader, = tree["m_ParsedForm"]["m_SubShaders"]
    render_pass, = subshader["m_Passes"]
    render_pass["m_State"]["m_Name"] = name
    return tree


def fragments():
    from sifac_stage_diffusion import _HEADER

    return (_HEADER + _DOWNSAMPLE,
            _HEADER + _GAUSSIAN.replace(b"FILTER_AXIS", b"vec2(_SifacDofStep.x, 0.0)"),
            _HEADER + _GAUSSIAN.replace(b"FILTER_AXIS", b"vec2(0.0, _SifacDofStep.y)"),
            _HEADER + _COMPOSITE)


def pass_properties(near, far):
    first = {"_MainTex": SAMPLER, STEP: VECTOR}
    return (first, first, first, {"_MainTex": SAMPLER, BLURRED: SAMPLER, DEPTH: SAMPLER, CAMERA: VECTOR,
                                  NEAR: (1, tuple(near)), FAR: (1, tuple(far))})


def authored_ranges(defaults):
    """The composite's static ranges: the stage defaults with both rates 0 (see the module notes)."""
    d = [f32(v) for v in defaults]
    near, far = (d[0], d[1], 0., 0.), (d[3], d[4], 0., 0.)
    check(range_valid(near) and range_valid(far), f"The stage DoF defaults {d} are outside the client's ranges.")
    return near, far


def apply_carrier(stage, shader_donor, defaults, first):
    """Add the drawless DoF carrier with Near/Far children (localPosition = first) to a composed stage."""
    from sifac_shared_diffusion import _resource_target
    from sifac_stage_diffusion import _KEYWORD, _rig, _saved
    from stage_scene_fixture import parsed_scene_identity
    from stage_scene_hierarchy import RIG_ROOT, _pointer, _transform
    from stage_scene_mesh import _append_object
    from stage_shader_emission import _append

    near, far = authored_ranges(defaults)
    environment = UnityPy.load(stage)
    baseline = parsed_scene_identity(environment)
    check(not any(obj.type.name == "GameObject" and obj.peek_name() in (MARKER, *CHILDREN)
                  for obj in environment.objects), "The stage already has a DoF carrier or a Near/Far object.")
    check(any(obj.type.name == "GameObject" and obj.peek_name() == "ElichikaSifacDiffusion"
              for obj in environment.objects),
          "The stage has no diffusion carrier; libfovmod looks for the DoF carrier only next to an enabled one.")
    donor, = [obj for obj in UnityPy.load(shader_donor).objects
              if obj.type.name == "Shader" and obj.read().m_ParsedForm.m_Name == "AS/General/Transparent"]
    rig, game, parent = _rig(environment)
    scene = rig.assets_file
    renderer = next(obj for obj in scene.objects.values() if obj.type.name == "MeshRenderer")
    resources, external, material_template, shader_template = _resource_target(environment, scene, donor)
    material_tree = material_template.read_typetree(check_read=True)
    expected, material_refs = [], []
    next_id = max((0, *resources.objects)) + 1
    for name, code, properties in zip(PASSES, fragments(), pass_properties(near, far), strict=True):
        shader_id, material_id = next_id, next_id + 1
        _append(resources, shader_template, shader_id, _shader(donor, name, code, properties),
                shader_template.type_id)
        saved = _saved(properties)
        material = {**material_tree, "m_Name": MARKER + "_" + name, "m_Shader": _pointer(shader_id),
                    "m_ShaderKeywords": _KEYWORD, "m_CustomRenderQueue": -1, "m_SavedProperties": saved,
                    "stringTagMap": [], "disabledShaderPasses": []}
        _append(resources, material_template, material_id, material, material_template.type_id)
        expected.append(saved)
        material_refs.append({"m_FileID": external, "m_PathID": material_id})
        next_id += 2
    start = max((0, *scene.objects)) + 1
    game_id, transform_id, renderer_id, *child_ids = range(start, start + 3 + 2 * len(CHILDREN))
    parent_tree = parent.read_typetree(check_read=True)
    parent_tree["m_Children"].append(_pointer(transform_id))
    parent.save_typetree(parent_tree)
    node = {**game, "m_Name": MARKER, "m_IsActive": True, "m_StaticEditorFlags": 0,
            "m_Component": [{"component": _pointer(pid)} for pid in (transform_id, renderer_id)]}
    _append_object(rig, game_id, node)
    children = [(child_ids[2 * i], child_ids[2 * i + 1]) for i in range(len(CHILDREN))]
    _append_object(parent, transform_id, _transform(parent, {}, game_id, parent.path_id,
                                                    [transform for _, transform in children]))
    for name, (child_game, child_transform), value in zip(CHILDREN, children, first, strict=True):
        _append_object(rig, child_game, {**game, "m_Name": name, "m_IsActive": True, "m_StaticEditorFlags": 0,
                                         "m_Component": [{"component": _pointer(child_transform)}]})
        _append_object(parent, child_transform, _transform(parent, {"translation": [float(v) for v in value]},
                                                           child_game, transform_id, []))
    draw = renderer.read_typetree(check_read=True)
    draw.update(m_GameObject=_pointer(game_id), m_Enabled=False, m_Materials=material_refs,
                m_StaticBatchInfo={"firstSubMesh": 0, "subMeshCount": 0}, m_StaticBatchRoot=_pointer(0))
    _append_object(renderer, renderer_id, draw)
    serialized = environment.file.save(packer="lz4")
    del environment
    reopened = UnityPy.load(serialized)
    check(parsed_scene_identity(reopened) == baseline, "The DoF carrier changed the stage's scene identity.")
    verify_carrier(reopened, external, expected, first)
    return serialized, {"marker": f"{RIG_ROOT}/{MARKER}", "children": list(CHILDREN), "passes": list(PASSES),
                        "authored": {"near": list(near), "far": list(far)}, "resourceCAB": resources.name,
                        "shaderDonorSha256": sha256(shader_donor).hexdigest()}


def verify_carrier(environment, external, expected, first):
    from sifac_shared_diffusion import _local, _non_null_pointers
    from sifac_stage_diffusion import _KEYWORD, _rig

    rig, _, parent = _rig(environment)
    marker, = [obj for obj in environment.objects if obj.type.name == "GameObject" and obj.peek_name() == MARKER]
    node = marker.read_typetree(check_read=True)
    refs = [row["component"] for row in node["m_Component"]]
    check(node["m_IsActive"] and len(refs) == 2 and rig.assets_file is marker.assets_file,
          "The DoF carrier is not an active drawless stage child.")
    transform = _local(marker.assets_file, refs[0], "Transform")
    draw = _local(marker.assets_file, refs[1], "MeshRenderer")
    check(transform.read().m_Father.deref() is parent and not draw.read().m_Enabled,
          "The DoF carrier changed its parent or draws in the scene.")
    for name, material, wanted in zip(PASSES, draw.read().m_Materials, expected, strict=True):
        check(material.m_FileID == external, "A DoF material lost its sharedAssets route.")
        obj = material.deref()
        tree = obj.read_typetree(check_read=True)
        shader = _local(obj.assets_file, tree["m_Shader"], "Shader").read_typetree(check_read=True)
        check(tree["m_Name"] == MARKER + "_" + name and tree["m_ShaderKeywords"] == _KEYWORD
              and tree["m_SavedProperties"] == wanted and list(_non_null_pointers(tree)) == [tree["m_Shader"]]
              and shader["m_ParsedForm"]["m_Name"] == SHADER_PREFIX + name and shader["platforms"] == [9]
              and not list(_non_null_pointers(shader)), "A DoF material or shader did not round-trip.")
    tree = transform.read_typetree(check_read=True)
    found = {}
    for pointer in tree["m_Children"]:
        child = _local(marker.assets_file, pointer, "Transform").read_typetree(check_read=True)
        child_game = _local(marker.assets_file, child["m_GameObject"], "GameObject").read_typetree(check_read=True)
        check(child["m_Father"] == {"m_FileID": 0, "m_PathID": transform.path_id} and child_game["m_IsActive"]
              and len(child_game["m_Component"]) == 1, "A DoF child is not an active Transform-only object.")
        found[child_game["m_Name"]] = tuple(child["m_LocalPosition"][axis] for axis in "xyz")
    check(set(found) == set(CHILDREN), f"The DoF carrier has children {sorted(found)}, not {list(CHILDREN)}.")
    for name, value in zip(CHILDREN, first, strict=True):
        check([_bits(v) for v in found[name]] == [_bits(v) for v in value],
              f"The static {name} position is not the first frame's value.")
    return found


def rig_paths(environment):
    """{path below ElichikaStageRig: Transform tree} of the stage rig (the Animator's binding root)."""
    from stage_scene_hierarchy import RIG_ROOT

    rigs = [obj for obj in environment.objects if obj.type.name == "GameObject" and obj.peek_name() == RIG_ROOT]
    check(len(rigs) == 1, "The stage needs exactly one ElichikaStageRig.")
    file = rigs[0].assets_file
    root, = [file.objects[row["component"]["m_PathID"]] for row in rigs[0].read_typetree()["m_Component"]
             if file.objects[row["component"]["m_PathID"]].type.name == "Transform"]
    paths = {}

    def visit(node, path):
        check(path not in paths, "The stage rig has an ambiguous path.")
        tree = node.read_typetree(check_read=True)
        paths[path] = tree
        for pointer in tree["m_Children"]:
            child = file.objects[pointer["m_PathID"]]
            name = file.objects[child.read_typetree()["m_GameObject"]["m_PathID"]].peek_name()
            visit(child, f"{path}/{name}" if path else name)

    visit(root, "")
    return paths


# ------------------------------------------------------------------------------------------------- Timeline clip

_CURVES = {1: 3, 2: 4, 3: 3, 4: 3}     # transform position, rotation, scale, euler


def _curve_count(binding):
    check(not binding["isPPtrCurve"], "The stage clip has a PPtr curve (unsupported).")
    if binding["typeID"] == 4:
        check(binding["attribute"] in _CURVES, "The stage clip has an unknown transform attribute.")
        return _CURVES[binding["attribute"]]
    return 1


def decode_stream(words):
    """[(time bits, [(curve, c0, c1, c2, c3) as u32 words])] of a Unity streamed clip, the terminator dropped."""
    rows, position = [], 0
    while True:
        check(position + 2 <= len(words), "The streamed clip has no terminator.")
        time, count = words[position], words[position + 1]
        position += 2
        if time == 0x7F800000:
            check(count == 0 and position == len(words), "The streamed clip has data after its terminator.")
            return rows
        keys = [tuple(words[position + 5 * i:position + 5 * i + 5]) for i in range(count)]
        check(all(a[0] < b[0] for a, b in zip(keys, keys[1:])), "A streamed clip row has unordered curves.")
        rows.append((time, keys))
        position += 5 * count


def encode_stream(rows):
    words = []
    for time, keys in rows:
        words += [time, len(keys)]
        for key in keys:
            words += list(key)
    words += [0x7F800000, 0]
    check(len(words) * 4 <= MAX_CLIP_BYTES, "The stage clip exceeds the packed clip size limit.")
    return words


def _u32(value):
    return unpack("<I", pack("<f", value))[0]


def _float(word):
    return unpack("<f", pack("<I", word))[0]


def frame_count(stop):
    """The number of audio frames n whose key time f32(n/60) lies before the clip's stop time."""
    stop = F(stop)
    count = max(0, int(math.ceil(float(stop) * RATE)))
    while F(count / RATE) < stop:
        count += 1
    while count > 0 and F((count - 1) / RATE) >= stop:
        count -= 1
    return count


def channel_keys(values, stop):
    """Hold keys of one channel: (time f32, value f32) at frame 0 and at every frame whose value changes."""
    keys = []
    for n, value in enumerate(values):
        if not keys or _bits(value) != _bits(keys[-1][1]):
            keys.append((f32(n / RATE), f32(value)))
    check(all(time < f32(stop) for time, _ in keys), "A DoF key lies after the stage clip's end.")
    return keys


def _channel_rows(curve, keys, stop):
    yield _u32(SENTINEL), (curve, 0, 0, 0, _u32(keys[0][1]))
    for time, value in keys:
        yield _u32(time), (curve, 0, 0, 0, _u32(value))
    yield _u32(f32(stop)), (curve, 0, 0, 0, _u32(keys[-1][1]))


def _clip(environment):
    clips = [obj for obj in environment.objects if obj.type.name == "AnimationClip" and obj.peek_name() == STAGE_CLIP]
    check(len(clips) == 1, f"The composed Timeline holds {len(clips)} {STAGE_CLIP} clips; expected one.")
    return clips[0]


def add_channels(timeline, paths, values):
    """Add the Near/Far position bindings and their hold keys to the composed stage clip; every other curve is kept.

    values: {"Near": [(start, end, rate) per audio frame], "Far": [...]}. Returns the Timeline and a receipt.
    """
    from stage_timeline_transforms import muscle_size

    environment = UnityPy.load(timeline)
    clip = _clip(environment)
    tree = clip.read_typetree(check_read=True)
    muscle = tree["m_MuscleClip"]
    data = muscle["m_Clip"]["data"]
    check(not data["m_DenseClip"]["m_CurveCount"] and not data["m_ConstantClip"]["data"],
          "The stage clip has dense or constant curves (unsupported).")
    padding = tree["m_MuscleClipSize"] - muscle_size(clip, muscle)
    stop = muscle["m_StopTime"]
    check(padding >= 0 and muscle["m_StartTime"] == 0, "The stage clip has an unexpected layout.")
    bindings = tree["m_ClipBindingConstant"]["genericBindings"]
    streamed = data["m_StreamedClip"]
    counts = [_curve_count(binding) for binding in bindings]
    check(sum(counts) == streamed["curveCount"] == len(muscle["m_ValueArrayDelta"]),
          "The stage clip's bindings and curves disagree.")
    by_hash = {}
    for path in paths:
        by_hash.setdefault(crc32(path.encode("utf-8")), []).append(path)
    check(all(len(found) == 1 for found in by_hash.values()), "Two stage rig paths share a Unity path hash.")
    transforms = [i for i, binding in enumerate(bindings) if binding["typeID"] == 4]
    check(transforms == list(range(len(transforms))), "The stage clip's transform bindings are not first.")
    order = []
    for binding in bindings[:len(transforms)]:
        found = by_hash.get(binding["path"])
        check(found is not None, "A stage clip transform binding has no rig path.")
        order.append((found[0], binding["attribute"]))
    check(order == sorted(order), "The stage clip's transform bindings are not in path order.")
    new_paths = [f"{MARKER}/{name}" for name in CHILDREN]
    check(all(path in paths for path in new_paths), "The stage has no DoF children to bind.")
    check(not any(crc32(path.encode("utf-8")) == binding["path"] for path in new_paths for binding in bindings),
          "A DoF child path is already bound.")
    # Insert each child's position binding at its path order among the transform bindings.
    inserts = sorted((bisect_left(order, (path, 1)), path, name) for path, name in zip(new_paths, CHILDREN))
    layout, cursor = [], 0                                  # (old binding index or None, path, name)
    for position, path, name in inserts:
        layout += [(i, None, None) for i in range(cursor, position)]
        layout.append((None, path, name))
        cursor = position
    layout += [(i, None, None) for i in range(cursor, len(bindings))]
    old_start = np.cumsum([0, *counts]).tolist()
    remap, new_curves, merged, deltas, curve = {}, {}, [], [], 0
    for index, path, name in layout:
        if index is None:
            merged.append({"path": crc32(path.encode("utf-8")), "attribute": 1,
                           "script": {"m_FileID": 0, "m_PathID": 0},
                           "typeID": 4, "customType": 0, "isPPtrCurve": 0})
            new_curves[name] = list(range(curve, curve + 3))
            for axis in range(3):
                column = [value[axis] for value in values[name]]
                deltas.append({"m_Start": f32(column[0]), "m_Stop": f32(column[-1])})
            curve += 3
        else:
            merged.append(bindings[index])
            for offset in range(counts[index]):
                remap[old_start[index] + offset] = curve + offset
                deltas.append(muscle["m_ValueArrayDelta"][old_start[index] + offset])
            curve += counts[index]
    frames = len(values[CHILDREN[0]])
    check(frames == frame_count(stop) and all(len(values[name]) == frames for name in CHILDREN),
          f"The DoF schedule has {frames} frames; the stage clip ({stop} s) needs {frame_count(stop)}.")
    old_rows = decode_stream(streamed["data"])
    rows = {time: [(remap[key[0]], *key[1:]) for key in keys] for time, keys in old_rows}
    order_times = [time for time, _ in old_rows]
    keys_written = {}
    for name in CHILDREN:
        for axis, index in enumerate(new_curves[name]):
            keys = channel_keys([value[axis] for value in values[name]], stop)
            keys_written[f"{name}.{'xyz'[axis]}"] = len(keys)
            for time, row in _channel_rows(index, keys, stop):
                if time not in rows:
                    rows[time] = []
                    order_times.append(time)
                rows[time].append(row)
    order_times = sorted(set(order_times), key=_float)
    check(_float(order_times[0]) == SENTINEL and order_times[-1] == _u32(f32(stop)),
          "The stage clip does not start at the sentinel or end at its stop time.")
    words = encode_stream([(time, sorted(rows[time])) for time in order_times])
    data["m_StreamedClip"] = {"curveCount": curve, "data": words}
    muscle["m_ValueArrayDelta"] = deltas
    tree["m_ClipBindingConstant"]["genericBindings"] = merged
    tree["m_MuscleClipSize"] = muscle_size(clip, muscle) + padding
    clip.save_typetree(tree)
    output = environment.file.save(packer="lz4")
    receipt = {"clipPathId": clip.path_id, "bindings": [len(bindings), len(merged)], "curves": [sum(counts), curve],
               "curveIndices": new_curves, "keys": keys_written, "frames": frames, "stopTime": stop,
               "streamBytes": [4 * sum(2 + 5 * len(keys) for _, keys in old_rows) + 8, 4 * len(words)]}
    return output, receipt, (bindings, counts, old_rows, remap)


def verify_clip(timeline, values, before):
    """Decode the written clip: every old curve keeps its keys; every Near/Far curve evaluates to the schedule's f32
    value on every audio frame (at n/60 and mid-frame), the way Unity evaluates a cubic streamed key."""
    old_bindings, counts, old_rows, remap = before
    environment = UnityPy.load(timeline)
    tree = _clip(environment).read_typetree(check_read=True)
    muscle = tree["m_MuscleClip"]
    streamed = muscle["m_Clip"]["data"]["m_StreamedClip"]
    bindings = tree["m_ClipBindingConstant"]["genericBindings"]
    rows = decode_stream(streamed["data"])
    check(streamed["curveCount"] == len(muscle["m_ValueArrayDelta"]) == sum(map(_curve_count, bindings)),
          "The written clip's curve count is inconsistent.")
    child_hashes = {crc32(f"{MARKER}/{name}".encode("utf-8")) for name in CHILDREN}
    check([b for b in bindings if b["path"] not in child_hashes] == old_bindings,
          "The written clip changed or reordered an existing binding.")
    per_curve = {}
    for time, keys in rows:
        for key in keys:
            per_curve.setdefault(key[0], []).append((time, key[1:]))
    for time, keys in old_rows:
        for key in keys:
            check((time, key[1:]) in per_curve.get(remap[key[0]], ()), "An existing stage clip key changed.")
    kept = set(remap.values())
    check(all(len(per_curve.get(remap[curve], ())) == sum(key[0] == curve for _, keys in old_rows for key in keys)
              for curve in remap), "An existing stage clip curve gained or lost keys.")
    new_indices = sorted(set(per_curve) - kept)
    check(len(new_indices) == 3 * len(CHILDREN), "The written clip does not hold six DoF curves.")
    frames = len(values[CHILDREN[0]])
    expected_paths = {crc32(f"{MARKER}/{name}".encode("utf-8")): name for name in CHILDREN}
    curve, columns = 0, {}
    for binding in bindings:
        if binding["path"] in expected_paths and binding["typeID"] == 4:
            check(binding["attribute"] == 1, "A DoF child is bound to something other than its position.")
            columns[expected_paths[binding["path"]]] = list(range(curve, curve + 3))
        curve += _curve_count(binding)
    check(sorted(i for name in columns for i in columns[name]) == new_indices, "The DoF curves are misplaced.")
    checked = 0
    for name in CHILDREN:
        for axis, index in enumerate(columns[name]):
            keys = per_curve[index]
            times = [_float(time) for time, _ in keys]
            check(times[0] == SENTINEL, "A DoF curve has no sentinel key.")
            for n in range(frames):
                want = F(values[name][n][axis])
                for t in (F(n / RATE), F((n + 0.5) / RATE)):
                    k = bisect_right(times, float(t)) - 1
                    c0, c1, c2, c3 = (F(_float(w)) for w in keys[k][1])
                    dt = F(t - F(times[k]))
                    got = F(F(F(F(F(c0 * dt) + c1) * dt) + c2) * dt) + c3
                    check(_bits(got) == _bits(want) or (got == want == 0),
                          f"{name}.{'xyz'[axis]} at frame {n} evaluates to {got}, not {want}.")
                    checked += 1
            delta = muscle["m_ValueArrayDelta"][index]
            check(_bits(delta["m_Start"]) == _bits(values[name][0][axis])
                  and _bits(delta["m_Stop"]) == _bits(values[name][-1][axis]), "A DoF curve's value delta is wrong.")
    return {"evaluations": checked, "curves": len(new_indices), "oldKeysKept": sum(len(k) for _, k in old_rows)}


# ------------------------------------------------------------------------------------------------------ the step

def _event_rows(song, events, *, lead, frames, autofocus_frames, skip):
    from sifac_port_ledger import row

    rows, identities = [], []
    for track, event in events:
        op, frame = event["opcode"], event["sourceFrame"]
        identity = f"song:{song}/scene-btlb/t{track}/f{frame}/op{op}#{event['index']}"
        identities.append(identity)
        audio = max(0, frame - int(lead))
        target = {"sourceFrame": frame, "audioFrame": audio, **({"preRoll": True} if frame <= lead else {})}
        if op in (135, 136):
            rows.append(row(identity, "scene.camera-flag", "dropped",
                            reason="Camera-mode lock flag (+0xf51): state 0 of the DoF update (the stage camera) "
                                   "never reads it and SIFAS has no other camera mode (eboot 0xbfd80)."))
        elif op == 100:
            rows.append(row(identity, "scene.flare", "unread",
                            reason="Lens flare command (op 100): not a depth-of-field field; no port reader."))
        elif op not in (*DOF_OPS, 130, 131):
            rows.append(row(identity, "scene.other", "unread", reason=f"Op {op}: no port reader consumes it."))
        elif skip is not None:
            rows.append(row(identity, "scene.dof", "deferred", adapter="sifac_port_dof: " + skip,
                            reason="This song's DoF is not written: " + skip + "."))
        elif frame >= lead + frames:
            rows.append(row(identity, "scene.dof", "dropped", reason="After the song's last rendered frame."))
        elif op == 112 and event["payload"][:2] != "00":
            rows.append(row(identity, "scene.dof", "approximated", handler="sifac_port_dof", target=target,
                            reason="Autofocus (112, flag set): rates and ranges follow the Camera_Interest "
                                   "distance; camera position, FOV axis and Camera_Interest interpolation are port "
                                   f"assumptions ({autofocus_frames} autofocus frames; see "
                                   f"song:{song}/dof/autofocus)."))
        else:
            rows.append(row(identity, "scene.dof", "converted", handler="sifac_port_dof", target=target))
    return rows, identities


def step(run, *, stock_fetch=None):
    """port_song PD. Writes pd/dof.json, and pd/stage.unity3d + pd/timeline.unity3d when the DoF is written."""
    from sifac_port_ledger import row

    c = run.config
    song = c["song"]
    out = run.path("pd")
    if out.exists():
        import shutil

        shutil.rmtree(out)
    out.mkdir()
    written = json.loads(run.path("src-index.json").read_text())["written"]
    name = c.get("sceneBtlb") or scene_name(song, written)
    raw = run.path("src", name).read_bytes()
    events = scene_events(raw)
    present = sorted({event["opcode"] for _, event in events} & set(DEFERRED_OPS))
    skip = "; ".join(DEFERRED_OPS[op] for op in present) or None
    lead = float(run.state["P0"]["music"]["sourceFrameAtAudioZero"])
    check(lead.is_integer() and lead >= 0, f"{song}: the clock {lead} is not a whole source frame.")
    timeline_in, stage_in = run.path("p1/compose/timeline.unity3d"), run.path("p1/layers/r6-stage.unity3d")
    report = json.loads(run.path("p1/compose/report.json").read_text())
    check(not report.get("bindings", {}).get("storedTakeTracks"),
          f"{song}: the composed stage has stored-take override tracks; the DoF step supports the plain stage clip.")
    stop = _clip(UnityPy.load(timeline_in.read_bytes())).read_typetree()["m_MuscleClip"]["m_StopTime"]
    frames = frame_count(stop)
    defaults = stage_defaults(Path(c["stage"]["pac"]).read_bytes())
    env_path = camera_env_path(c)
    env_raw = env_path.read_bytes()
    document = {"schema": SCHEMA, "rule": RULE, "song": song, "scene": name, "sceneSha256": sha256(raw).hexdigest(),
                "lead": lead, "frames": frames, "stopTime": stop, "defaults": defaults,
                "cameraEnvDatas": {"path": str(env_path), "sha256": sha256(env_raw).hexdigest()},
                "client": CLIENT, "applied": False, "skipped": skip}
    used = {name: ["sifac_port_dof (per-event rows below)", {"applied": skip is None}]}
    extra = []
    autofocus_count = 0
    if skip is None:
        schedule = schedule_module()
        env_p = [f32(v) for v in schedule.read_camera_env_p(env_raw)]
        document["envP"] = env_p
        bscam, bmarc_name = c["camera"], c["camera"][:-len(".bscam")] + ".bmarc"
        inputs, seen, info = camera_inputs(run.path("src", bscam).read_bytes(),
                                           run.path("src", bmarc_name).read_bytes(), names=(bscam, bmarc_name))
        records, autofocus, fired = simulate(raw, defaults=defaults["values"], lead=lead, frames=frames,
                                             env_p=env_p, inputs=inputs)
        check(all(record.enable == 1 for record in records), f"{song}: the DoF enable flag drops (unsupported).")
        moved, _, _ = simulate(raw, defaults=defaults["values"], lead=lead, frames=frames, env_p=env_p,
                               inputs=_shifted(inputs))
        dependent = [n for n in range(frames) if [_bits(v) for v in records[n + 1].params]
                     != [_bits(v) for v in moved[n + 1].params]]
        af = [n for n in range(frames) if autofocus[n + 1]]
        check(set(dependent) <= set(af), f"{song}: frames {sorted(set(dependent) - set(af))[:8]} read the camera "
                                         "outside autofocus.")
        autofocus_count = len(af)
        timing = event_timing(events, fired, lead=lead, frames=frames)
        values = {"Near": [tuple(f32(v) for v in record.params[0:3]) for record in records[1:]],
                  "Far": [tuple(f32(v) for v in record.params[3:6]) for record in records[1:]]}
        first = [values[name][0] for name in CHILDREN]
        donor = stock_fetch() if stock_fetch else _shader_donor(c)
        stage, carrier = apply_carrier(stage_in.read_bytes(), donor, defaults["values"], first)
        paths = rig_paths(UnityPy.load(stage))
        timeline, clip, before = add_channels(timeline_in.read_bytes(), paths, values)
        proof = verify_clip(timeline, values, before)
        near, far = (carrier["authored"][key] for key in ("near", "far"))
        shown = client_frames(values, (near, far))
        (out / "stage.unity3d").write_bytes(stage)
        (out / "timeline.unity3d").write_bytes(timeline)
        document.update(
            applied=True, carrier=carrier, clip=clip, verify=proof, timing=timing,
            autofocus={"frames": autofocus_count, "inputDependentFrames": len(dependent),
                       "interestInterpolatedFrames": len(seen["interpolatedInterest"] & {n + 1 for n in af}),
                       "beyondCameraFrames": len(seen["beyondCamera"]), "camera": info},
            clientCheck={"oldClientAccepts": old_client_accepts((*near,), (*far,)),
                         "newClientAccepts": new_client_accepts(near, far, animated=True),
                         "newClientRejectedFrames": len(shown["rejected"]),
                         "firstRejectedFrames": shown["rejected"][:12]},
            first={name: list(value) for name, value in zip(CHILDREN, first)},
            outputs={key: {"path": f"pd/{key}.unity3d", "sha256": sha256(blob).hexdigest()}
                     for key, blob in (("stage", stage), ("timeline", timeline))})
        check(not document["clientCheck"]["oldClientAccepts"] and document["clientCheck"]["newClientAccepts"],
              "The authored carrier would not be rejected by old clients or accepted by b5450f3e.")
        if autofocus_count:
            used[bmarc_name] = ["sifac_port_dof Camera_Interest (autofocus distance)",
                                {"keys": info["interestKeys"], "frames": autofocus_count}]
            extra.append(row(f"song:{song}/dof/autofocus", "dof.autofocus", "approximated", handler="sifac_port_dof",
                             target=document["autofocus"],
                             reason="Autofocus frames read the camera position (BSCAM translation), the FOV (BSCAM "
                                    "degrees taken as camera +0x420: the axis is not traced) and the Camera_Interest "
                                    "world position (camera BMARC keys joined linearly: the eboot's interpolation is "
                                    "not traced); the camera/DoF update order within a frame is not traced either."))
        if shown["rejected"]:
            extra.append(row(f"song:{song}/dof/client-ranges", "dof.client", "approximated",
                             reason=f"{len(shown['rejected'])} frames carry a range libfovmod refuses (end before "
                                    "start, overlap, or out of range); it keeps the previous value on those frames."))
    rows, identities = _event_rows(song, events, lead=lead, frames=frames, autofocus_frames=autofocus_count,
                                   skip=skip)
    values6 = defaults["values"]
    extra += [
        row(f"song:{song}/dof/defaults", "dof.defaults", "approximated", handler="sifac_port_dof",
            target={"values": values6, "entry": defaults["entry"]},
            reason="The stage init copies the DoF defaults from the global DoF parameter block; which stage record "
                   "fills it is not traced. The stage LGT dofData is the only DoF record in the stage PAC."),
        row(f"song:{song}/dof/clock", "dof.clock", "converted", handler="sifac_port_dof",
            target={"lead": lead, "source": "s_music_datas +0x104 = Live+0x2498"}),
        row(f"song:{song}/dof/blur", "dof.blur", "dropped",
            reason="No Blur child: the 112 value only scales the autofocus rates (already in Near/Far) and the "
                   "135/136 flag is not read in state 0; the composite has no _SifacDofBlur input."),
        row(f"song:{song}/dof/client-release", "dof.client", "deferred",
            adapter="next client release (APK) containing " + CLIENT,
            reason="Clients without b5450f3e (GL 2026.12.08.2, JP 2026.12.10.1) reject the carrier (all authored "
                   "rates zero) and show no DoF; diffusion is unchanged."),
        row(f"song:{song}/dof/editor", "dof.editor", "deferred", adapter="web MV Studio SIFAC stage DoF preview",
            reason="client-only: the game client and the Android MV editor / MP4 export (libfovmod capture_depth) "
                   "read the Near/Far children; the web MV Studio preview has its own SIFAS DoF model and does not "
                   "render the SIFAC stage DoF."),
    ] if document["applied"] else []
    document.update(rows=rows + extra, enumerated=identities, used=used)
    text = json.dumps(document, indent=1, sort_keys=True) + "\n"
    (out / "dof.json").write_text(text)
    return {"applied": document["applied"], "skipped": skip, "scene": name, "frames": frames,
            "autofocusFrames": autofocus_count, "dof": "pd/dof.json", "sha256": sha256(text.encode()).hexdigest(),
            **({"outputs": document["outputs"], "keys": document["clip"]["keys"],
                "clientCheck": document["clientCheck"]} if document["applied"] else {})}


def event_timing(events, fired, *, lead, frames):
    """Every scene timeline event whose source frame lies inside the song reaches the DoF listener on audio frame
    (frame - lead); earlier ones at the init (pre-roll), later ones never. ``fired``: (record, opcode, payload) the
    listener took after the init."""
    starts = sorted((event["sourceFrame"], event["opcode"], bytes.fromhex(event["payload"])) for _, event in events)
    after = [(frame, op, payload) for frame, op, payload in starts if lead < frame <= lead + frames - 1]
    got = sorted((int(lead) + record - 1, op, payload) for record, op, payload in fired)
    check(got == after, "A DoF event fired on another frame than its source frame minus the clock.")
    return {"events": len(starts), "preRoll": sum(frame <= lead for frame, _, _ in starts),
            "inSong": len(after), "afterEnd": sum(frame > lead + frames - 1 for frame, _, _ in starts)}


def camera_env_path(config):
    """camera_env_datas.bin: the config's inputs.cameraEnvDatas, else the file next to inputs.liveDatas."""
    named = config["inputs"].get("cameraEnvDatas")
    return Path(named) if named else Path(config["inputs"]["liveDatas"]).with_name("camera_env_datas.bin")


def _shader_donor(config):
    import sifac_port_stock as stock
    from sifac_0540_stock import TEMPLATES

    table, asset, digest = TEMPLATES["laser-shader.unity3d"]
    data, _ = stock.fetch(config["stock"], table, asset, "shader", expected=digest)
    return data


def step_inputs(run):
    c = run.config
    written = json.loads(run.path("src-index.json").read_text())["written"]
    name = c.get("sceneBtlb") or scene_name(c["song"], written)
    camera = c["camera"]
    return {"timeline": run.path("p1/compose/timeline.unity3d"), "stage": run.path("p1/layers/r6-stage.unity3d"),
            "scene": run.path("src", name), "bscam": run.path("src", camera),
            "bmarc": run.path("src", camera[:-len(".bscam")] + ".bmarc"), "stagePac": Path(c["stage"]["pac"]),
            "cameraEnv": camera_env_path(c), "clock": run.state["P0"]["music"]["sourceFrameAtAudioZero"], "rule": RULE}


def stage_outputs(run):
    """(Timeline, stage) for P9: PD's when it wrote the DoF (sha256 checked), else P1's."""
    result = run.state.get("PD")
    if not result or not result.get("applied"):
        return run.path("p1/compose/timeline.unity3d"), run.path("p1/layers/r6-stage.unity3d")
    paths = []
    for key in ("timeline", "stage"):
        item = result["outputs"][key]
        path = run.path(item["path"])
        check(path.is_file() and sha256(path.read_bytes()).hexdigest() == item["sha256"],
              f"{item['path']} differs from the PD receipt; rerun PD (--force PD).")
        paths.append(path)
    return tuple(paths)


def ledger_part(run):
    """(used, rows, enumerated) for P12 when PD ran, else None."""
    result = run.state.get("PD")
    if not result:
        return None
    text = run.path(result["dof"]).read_text()
    check(sha256(text.encode()).hexdigest() == result["sha256"], "pd/dof.json differs from the PD receipt.")
    document = json.loads(text)
    return {key: tuple(value) for key, value in document["used"].items()}, document["rows"], document["enumerated"]
