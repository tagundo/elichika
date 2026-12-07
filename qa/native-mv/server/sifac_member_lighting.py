"""Apply a SIFAC stage's performer ambient light through native SIFAS tracks."""

from hashlib import sha256
import math
import re

import UnityPy

from sifac_member_light_source import SCHEMA
from sifac_performer_light_tracks import detach_borrowed_performer_lighting
from stage_scene_fixture import require
from webtools.core.mv_studio_timeline import parse_timeline


_MEMBER = re.compile(r"/EntryPoint/Live/Members/Member([1-9][0-9]*)")
_AMBIENT_TRACK = "LiveMemberAmbientTrack"
_AMBIENT_CLIP = "LiveMemberAmbientClip"
_NEUTRAL_BLEND = {"r": 1., "g": 1., "b": 1., "a": 0.}
_NEUTRAL_TINT = dict.fromkeys("rgba", 1.)
_REC709 = (0.2126, 0.7152, 0.0722)
_SPHERE_DIFFUSE_MEAN = 0.25


def _light_rgb(colors, kind):
    require(all(len(color) == 4 and all(type(value) is int and 0 <= value <= 255 for value in color)
                for color in colors), f"A SIFAC performer {kind} color is invalid.")
    return [math.fsum(color[axis] * color[3] for color in colors) / (255 * 255) for axis in range(3)]


def _directional_rgb(profile):
    return _light_rgb([record["color"] for record in profile["records"]
                       if record["kind"] == "directional" and record["groupMask"] & 2], "directional")


def _fold_directional_tint(ambient, directional):
    rgb = [base + source * _SPHERE_DIFFUSE_MEAN for base, source in zip(ambient, directional)]
    luma = math.fsum(channel * weight for channel, weight in zip(ambient, _REC709))
    mixed_luma = math.fsum(channel * weight for channel, weight in zip(rgb, _REC709))
    scale = min(luma / mixed_luma, 1. / max(rgb))
    return [min(1., value * scale) for value in rgb]


def performer_tint(profile, *, directional_as_ambient=False):
    """Convert source light energy to tint, with neutral gain for directional-only trials."""
    if profile is None:
        return None
    require(profile.get("schema") == SCHEMA, "Choose a verified SIFAC performer light profile.")
    colors = [record["color"] for record in profile["records"] if record["kind"] == "ambient"]
    directional = _directional_rgb(profile) if directional_as_ambient else ()
    if not colors:
        return dict.fromkeys("rgba", 1.) if any(directional) else None
    channels = [min(1., value) for value in _light_rgb(colors, "ambient")]
    if any(directional):
        channels = _fold_directional_tint(channels, directional)
    return dict(zip("rgba", (*channels, 1.)))


def _object_identity(value):
    cabinet, path = value.rsplit(":", 1)
    return cabinet.casefold(), int(path)


def _resource_fingerprint(environment):
    return {name: sha256(stream.bytes).digest() for name, stream in environment.file.files.items()
            if not hasattr(stream, "objects")}


def _track_edits(track, objects, duration, tint):
    key = _object_identity(track["id"])
    asset = objects[key]
    record = asset.read_typetree(check_read=True)
    authored = record["m_Clips"]
    require(authored, "The native performer ambient track has no playable to bind.")
    clip = min(authored, key=lambda item: item["m_Start"])
    pointer = clip["m_Asset"]
    require(pointer["m_FileID"] == 0, "The native performer ambient playable is external.")
    playable_key = (key[0], pointer["m_PathID"])
    playable = objects[playable_key]
    require(playable.read().m_Script.read().m_ClassName == _AMBIENT_CLIP,
            "The native performer ambient track uses a different playable.")
    values = playable.read_typetree(check_read=True)
    values.update(colorSpecifiedType=0, color=dict(_NEUTRAL_BLEND), tintColor=tint)
    # AS/Member uses AmbientColor.a to replace texture RGB. Keep the blend
    # neutral and let TintColor multiply the source costume and face colors.
    clip.update(m_Start=0., m_ClipIn=0., m_Duration=duration, m_TimeScale=1.,
                m_EaseInDuration=0., m_EaseOutDuration=0., m_BlendInDuration=-1., m_BlendOutDuration=-1.,
                m_PreExtrapolationMode=0, m_PostExtrapolationMode=0,
                m_PreExtrapolationTime=0., m_PostExtrapolationTime=0., m_DisplayName="SIFAC Performer Ambient")
    record.update(m_Clips=[clip], m_Muted=False)
    return {key: record, playable_key: values}


def apply_performer_lighting(raw, profile, duration=None, *, member_slots=None, directional_as_ambient=False,
                             ambient_in_shader=False):
    """Bind source ambient or neutralize the native tint when a shader supplies it."""
    require(not (ambient_in_shader and directional_as_ambient), "Choose one way to apply source ambient.")
    tint = performer_tint(profile, directional_as_ambient=directional_as_ambient)
    if tint is None and not (ambient_in_shader and profile):
        return raw, {"applied": False, "reason": "No source performer ambient light"}
    native_tint = dict(_NEUTRAL_TINT) if ambient_in_shader else tint
    timeline = parse_timeline(raw, "SIFAC performer lighting")
    if duration is None:
        duration = timeline["duration"]
    require(type(duration) in (int, float) and math.isfinite(duration) and 0 < duration <= 3600,
            "Choose the measured playback duration for the performer light.")
    bound = []
    for track in timeline["tracks"]:
        binding = _MEMBER.fullmatch(track.get("binding") or "")
        if track.get("nativeClass") == _AMBIENT_TRACK and binding is not None:
            slot = int(binding[1])
            if member_slots is None or slot in member_slots:
                bound.append((slot, track))
    slots = {slot for slot, _ in bound}
    require(slots and (member_slots is None or slots == set(member_slots)),
            "The native Timeline does not bind performer ambient light for every selected member.")
    environment = UnityPy.load(raw)
    objects = {(file.name.casefold(), obj.path_id): obj for file in environment.assets for obj in file.objects.values()}
    edits = {}
    for _, track in bound:
        for key, value in _track_edits(track, objects, duration, native_tint).items():
            require(key not in edits or value == edits[key], "Two performer tracks disagree on a shared light playable.")
            edits[key] = value
    preserved = {key: sha256(obj.get_raw_data()).digest() for key, obj in objects.items() if key not in edits}
    resources = _resource_fingerprint(environment)
    changed = {key: objects[key].save_typetree(value) for key, value in edits.items()}
    revised = environment.file.save(packer="lz4")
    readback = UnityPy.load(revised)
    written = {(file.name.casefold(), obj.path_id): obj for file in readback.assets for obj in file.objects.values()}
    require(written.keys() == objects.keys() and _resource_fingerprint(readback) == resources
            and all(written[key].get_raw_data() == data for key, data in changed.items())
            and all(sha256(written[key].get_raw_data()).digest() == digest for key, digest in preserved.items()),
            "The performer ambient light or an unrelated Timeline object did not round-trip.")
    mapped = {"ambient"} if any(row["kind"] == "ambient" for row in profile["records"]) else set()
    receipt = {"applied": True, "stageSha256": profile["stageSha256"], "lightSha256": profile["lightSha256"],
               "memberSlots": sorted(slots), "tracks": len(bound), "durationSeconds": duration,
               "ambientTint": native_tint, "ambientBlend": dict(_NEUTRAL_BLEND)}
    if ambient_in_shader:
        receipt["sourceAmbientTint"] = tint
    if directional_as_ambient:
        has_ambient = any(r["kind"] == "ambient" for r in profile["records"])
        has_directional = any(_directional_rgb(profile))
        if has_ambient and has_directional:
            mapped.add("directional")
        receipt["directionalAsAmbient"] = {"weight": _SPHERE_DIFFUSE_MEAN, "luma": "Rec.709",
                                            "applied": has_ambient and has_directional,
                                            "neutralFallback": has_directional and not has_ambient}
    receipt["unmappedLightKinds"] = sorted({r["kind"] for r in profile["records"]} - mapped)
    return revised, receipt


def prepare_performer_lighting(raw, profile, duration=None, *, member_slots=None, directional_as_ambient=False,
                               ambient_in_shader=False):
    """Prepare a borrowed Timeline by removing donor lights and binding source ambient."""
    detached, cleanup = detach_borrowed_performer_lighting(raw)
    revised, receipt = apply_performer_lighting(detached, profile, duration, member_slots=member_slots,
                                                directional_as_ambient=directional_as_ambient,
                                                ambient_in_shader=ambient_in_shader)
    return revised, {**receipt, "detachedDonorLighting": cleanup}
