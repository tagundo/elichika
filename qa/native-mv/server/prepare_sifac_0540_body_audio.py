"""Prepare the original 0540 body and audio for the private Android replay fixture."""

import argparse
from contextlib import closing
from hashlib import file_digest, sha256
import json
import math
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import NAMESPACE_URL, uuid5


REPO = Path(__file__).resolve().parents[3]
NOESIS_REVISION = "cf61a39c0d194742e1a52fb0ac608b84c0828921"
BODY = ("UGp", "3j6x7y", "997870abcba17bb51e6573b00b3c2cb50130647d720e5f90aa791b0c5e90b716")
BODY_CAB = "CAB-a1600f34dce5a67c3abab6068c0996fe"
BODY_CLIP = 6826311605069373343
NICO_SUIT = 400092002
NICO_MODEL = ("zd", "0nza78", "fbdc07be916e46985c5341a58ee3e8a0ef2577a088466dc84ca19962cc39b409")
NICO_CAB = "CAB-2333cdacde8714721623fe1f8f446a91"
NICO_AVATAR = -7825993165500237485
SAMPLE_RATE = 60
SOURCE_FRAME = 749
SOURCE_AUDIO_SAMPLES = 5313601
OUTPUT_AUDIO_SAMPLES = 4881871
SOURCE_DIGESTS = {
    "motion": "ed2bc8b25ab36fafbeffd1d2913fe888dc50be81f98bb356c081f0bb5cc7ca12",
    "rest": "74bf15e856b9785eff1d4e702120e6a4627b312e15d343d5dd3e8315fa9be378",
    "awb": "7af1ae4c4898d2a046d2320dc1aff436fc722ba2da8ab0ea7aacec3f3b4a0627",
    "score": "4a649d0e3246a21339dbcf1eee9c11a666043544d145d8c0c2df8b38255651a8",
}
SOUND = {
    "music_0076": (
        ("t68yo4", "0601de455d8b5a3eb29a1aab0064a00a645e94599a41cb552f11ef2ef388204b"),
        ("f8lwn5", "3bc5a64c969013dd7f043a0e9f88cb77fd95201e9e3942e68151a8d16b4ad9e1"),
    ),
    "music_0076_SABI": (
        ("cpfst2", "30a48645ee3fa5e1854cceb2ffa054964bc41dc6afd100b29151866ba4b83402"),
        ("qhnxgx", "ed5d0dc2bfb94a6df352e59666af3537e426a71246b6fd0a8066803a4bb40546"),
    ),
}


def check(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as source:
        return file_digest(source, "sha256").hexdigest()


def run(label, command, timeout):
    try:
        result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                timeout=timeout, check=True, text=True)
    except (OSError, subprocess.SubprocessError):
        # Keep local input paths and subprocess output out of runner logs.
        raise ValueError(f"{label} failed.") from None
    return result.stdout.strip()


def stock_inputs(root, stock_model, pack_roots):
    from webtools.core import mv_studio_game as game

    def fetch(descriptor, pack, expected, supplied=None):
        check(descriptor and descriptor["pack_name"] == pack, "A stock catalog pack differs.")
        data = supplied.read_bytes() if supplied else game.load_asset(
            root, descriptor, download=True, native_pack_roots=pack_roots)
        check(data is not None and sha256(data).hexdigest() == expected, f"The stock pack {pack} did not verify.")
        return data

    catalog_path = game._gl_android_catalog_path(root / "assets/db/gl")
    with closing(sqlite3.connect((catalog_path / "masterdata.db").as_uri() + "?mode=ro", uri=True)) as master, \
         closing(sqlite3.connect((catalog_path / "asset_a_en.db").as_uri() + "?mode=ro", uri=True)) as catalog:
        suit = master.execute("SELECT member_m_id, model_asset_path FROM m_suit WHERE id=?", (NICO_SUIT,)).fetchone()
        check(suit == (9, NICO_MODEL[0]), "The installed Original deck does not have the verified Nico stock suit.")
        timeline_row = master.execute("SELECT timeline FROM m_live_3d_asset WHERE id=1203503").fetchone()
        check(timeline_row is not None, "The stock native 1203503 timeline is missing.")
        timeline_key, = timeline_row
        timeline = game._resource(catalog, "live_timeline", timeline_key, "timeline")
        body = game._resource(catalog, "live_timeline", BODY[0], "body")
        model = game._resource(catalog, "member_model", NICO_MODEL[0], "nico")
        linked = catalog.execute("SELECT 1 FROM live_timeline_dependency WHERE asset_path=? AND dependency=?",
                                 (timeline_key, BODY[0])).fetchone()
        check(linked is not None, "The stock timeline does not use the verified Android body donor.")
        game._link_bundle_packs(catalog, [timeline, body, model])
        timeline = fetch(timeline, "delkx5", "097f00cedc71dd6d0bec3fd7c25dee9d8df8ec2b840a0a216bc3d89d649ac917")
        body = fetch(body, *BODY[1:])
        model = fetch(model, *NICO_MODEL[1:], supplied=stock_model)
        audio = {}
        for sheet, pins in SOUND.items():
            sound = game._sound(catalog, sheet, [], "audio")
            check(sound["sheet"] == sheet, "The stock catalog did not select the exact music cue sheet.")
            audio[sheet] = tuple(fetch(sound[kind], *pin) for kind, pin in zip(("acb", "awb"), pins))
    return timeline, body, model, audio


def verified_asset(raw, cab):
    import UnityPy

    asset, = UnityPy.load(raw).assets
    check(asset.name.casefold() == cab.casefold() and int(asset.target_platform) == 13,
          "The Unity asset is not the verified Android donor CAB.")
    return asset


def write_nico_skeleton(tool_root, raw, destination):
    asset = verified_asset(raw, NICO_CAB)
    avatar = asset.objects[NICO_AVATAR].read_typetree(check_read=True)
    animators = [obj.read_typetree(check_read=True) for obj in asset.objects.values() if obj.type.name == "Animator"]
    bindings = [obj for obj in animators if obj["m_Avatar"] == {"m_FileID": 0, "m_PathID": NICO_AVATAR}]
    check(len(bindings) == 1 and avatar["m_Name"] == "ch0009_co0011_bodyAvatar",
          "The verified Nico Avatar is missing its stock body Animator.")
    root = asset.objects[bindings[0]["m_GameObject"]["m_PathID"]].read_typetree()["m_Name"]
    rig = avatar["m_Avatar"]
    paths = dict(avatar["m_TOS"])
    nodes = rig["m_AvatarSkeleton"]["data"]["m_ID"]
    poses = rig["m_AvatarSkeletonPose"]["data"]["m_X"]
    stock = json.loads((tool_root / "data/sifas_core_skeleton.json").read_text(encoding="utf-8"))
    by_path = {paths[node]: pose for node, pose in zip(nodes, poses, strict=True)}
    check("" in by_path and len(by_path) == len(nodes), "The verified Nico Avatar has ambiguous bone paths.")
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
    bone_names = {bone["name"] for bone in bones}
    core = [name for name in stock["core"] if name in bone_names]
    check({"Hips", "LeftHand", "RightHand", "LeftFoot", "RightFoot"} <= set(core),
          "The verified Nico Avatar is missing its core skeletal bindings.")
    destination.write_text(json.dumps({"member_example": root, "bones": bones, "core": core}), encoding="utf-8")
    return set(by_path)


def prepare_body(args, body, model, workspace, published, duration):
    from sifac_anim_to_bundle import inject
    from sifac_bmarc import parse_bmarc
    from zlib import crc32

    motion, = parse_bmarc(args.motion.read_bytes(), args.motion.stem).animations
    end_frame = SOURCE_FRAME + math.ceil(duration * SAMPLE_RATE)
    check(motion.name == "mot_09_nico_0540_MTH" and motion.fps == SAMPLE_RATE and motion.end_frame >= end_frame,
          "The original BMARC does not cover the soundtrack at the verified source rate.")
    fbx, animation, skeleton, donor = (workspace / name for name in ("body.fbx", "body.anim", "nico.json", "stock.unity3d"))
    nico_paths = write_nico_skeleton(args.noesis_tools, model, skeleton)
    donor.write_bytes(body)
    stock = verified_asset(body, BODY_CAB)
    donor_avatar, = [obj.read_typetree() for obj in stock.objects.values() if obj.type.name == "Avatar"]
    donor_paths = {path for _, path in donor_avatar["m_TOS"]}
    check(donor_paths <= nico_paths, "The native body donor uses paths absent from the stock Nico Avatar.")
    clip_name = stock.objects[BODY_CLIP].read_typetree()["m_Name"]
    blender = (args.blender, "--background", "--factory-startup", "--python-exit-code", "1", "--python")
    run("Original motion FBX conversion",
        [*blender, args.noesis_tools / "sifac_fbx_bpy.py", "--", args.rest, fbx, "--motion", args.motion, "--anim-only"], 300)
    # Noesis writes raw key f at FBX frame f+1. Blender imports this action at frame 1.
    run("Nico body retarget",
        [*blender, args.noesis_tools / "sifac_anim_retarget.py", "--", "--sifac", fbx, "--out", animation,
         "--skeleton", skeleton, "--start", str(SOURCE_FRAME + 1), "--end", str(end_frame + 1)], 600)
    check(animation.is_file() and animation.stat().st_size > 0, "Blender produced no Nico body clip.")
    target = published / "body.unity3d"
    inject(donor, animation, target, sample_rate=SAMPLE_RATE, target=clip_name, match_avatar=True, verbose=False)
    # The anatomical retarget preserves local joint articulation. Align its
    # global facing and travel with the original stage's coordinate system.
    from sifac_0540_root_motion import apply_source_stage_alignment, source_pelvis_positions

    imported = verified_asset(target.read_bytes(), BODY_CAB)
    clip = imported.objects[BODY_CLIP]
    tree = clip.read_typetree(check_read=True)
    source_model = parse_bmarc(args.rest.read_bytes(), args.rest.stem).model
    check(source_model is not None, "The verified 0540 rest asset has no source skeleton.")
    stock_nico = verified_asset(model, NICO_CAB).objects[NICO_AVATAR].read_typetree(check_read=True)
    pelvis = source_pelvis_positions(source_model, motion, SOURCE_FRAME, end_frame - SOURCE_FRAME + 1)
    stage_alignment = apply_source_stage_alignment(tree, stock_nico, pelvis)
    clip.save_typetree(tree)
    target.write_bytes(imported.parent.save(packer="lz4"))
    del tree, clip, imported
    tree = verified_asset(target.read_bytes(), BODY_CAB).objects[BODY_CLIP].read_typetree(check_read=True)
    muscle = tree["m_MuscleClip"]
    dense = muscle["m_Clip"]["data"]["m_DenseClip"]
    bindings = tree["m_ClipBindingConstant"]["genericBindings"]
    paths = {crc32(path.encode()): path.rsplit("/", 1)[-1] for path in donor_paths}
    frames, curves, samples = (dense[name] for name in ("m_FrameCount", "m_CurveCount", "m_SampleArray"))
    check(tree["m_Name"] == clip_name and muscle["m_StartTime"] == 0 and muscle["m_StopTime"] >= duration
          and frames == end_frame - SOURCE_FRAME + 1 and dense["m_SampleRate"] == SAMPLE_RATE
          and curves > 0 and len(samples) == frames * curves and all(map(math.isfinite, samples)),
          "The injected clip does not preserve moving native samples across the soundtrack.")
    moves = set()
    offset = 0
    for binding in bindings:
        width = {1: 3, 2: 4}[binding["attribute"]]
        bone = paths[binding["path"] & 0xFFFFFFFF]
        first = samples[offset:offset + width]
        for second in (2, 5, 22, 55, 109):
            start = second * SAMPLE_RATE * curves + offset
            if samples[start:start + width] != first:
                moves.add(bone)
                break
        offset += width
    checked_bones = {"Hips", "LeftHand", "RightHand", "LeftFoot", "RightFoot"}
    check(offset == curves and checked_bones <= moves, "The serialized clip has static or missing core bones.")
    return {"bundle": target.name, "clipPathId": BODY_CLIP, "sourceStartFrame": SOURCE_FRAME,
            "sourceEndFrame": end_frame, "sampleRate": SAMPLE_RATE, "sampleFrames": frames,
            "curves": curves, "bindings": len(bindings), "avatarPathId": NICO_AVATAR, "suitId": NICO_SUIT,
            "verifiedMovingBones": sorted(checked_bones), "sourceStageAlignment": stage_alignment}


def prepare_audio(args, stock, workspace, published):
    from webtools.core import cri_acb_write as writer, cri_audio_decode as decoder, cri_hca_encode, sifac_stage_program

    lead, tempo = sifac_stage_program.score_clock(args.score)
    check(lead == 2400 and tempo == ((0.0, 300000),), "The score does not hold the verified 0540 beat grid.")
    # The 2400 ms score lead is exactly eight beats in this score.
    beat = {"bpm": 60_000_000 / tempo[0][1], "firstBeat": 0.0}
    library = workspace / "libelichika_hca.so"
    run("Host HCA decoder build",
        [args.cc, "-O2", "-shared", "-fPIC", args.modtools / "webtools/core/resources/cri_hca/clhca.c",
         "-o", library, "-lm"], 60)
    os.environ["ELICHIKA_HCA_LIBRARY"] = str(library)
    source_pcm, converted = workspace / "source.wav", workspace / "resampled.wav"
    decoded = decoder.decode_single_awb(args.awb.read_bytes(), source_pcm)
    check((decoded["rate"], decoded["channels"], decoded["frames"]) == (48000, 2, SOURCE_AUDIO_SAMPLES),
          "The original AWB does not decode to the verified stereo source.")
    run("Original soundtrack resampling",
        [args.ffmpeg, "-nostdin", "-v", "error", "-i", source_pcm, "-ar", "44100", "-c:a", "pcm_s16le", converted], 120)
    pcm = cri_hca_encode.read_wav(converted.read_bytes())
    check(len(pcm) == OUTPUT_AUDIO_SAMPLES, "The stock-format PCM sample count differs from the verified soundtrack.")
    audio = published / "audio"
    audio.mkdir(mode=0o700)
    music, preview = "music_90540", "music_90540_SABI"
    length = writer.template_info(*stock["music_0076_SABI"])["sampleCount"]
    full = writer.make_cue(pcm, *stock["music_0076"], sheet=music, beat=beat,
                           guid=uuid5(NAMESPACE_URL, f"elichika/0540/{music}").bytes, scratch_dir=workspace)
    excerpt = writer.make_preview(pcm, *stock["music_0076_SABI"], sheet=preview, start_seconds=36.6, beat=beat,
                                  length_samples=length, guid=uuid5(NAMESPACE_URL, f"elichika/0540/{preview}").bytes,
                                  scratch_dir=workspace)
    for cue, result in ((music, full), (preview, excerpt)):
        check(isinstance(result["awb"], bytes), "The original audio template does not produce an external AWB.")
        for kind in ("acb", "awb"):
            (audio / f"{cue}.{kind}").write_bytes(result[kind])
    return {"samples": len(pcm), "durationSeconds": len(pcm) / cri_hca_encode.SAMPLE_RATE, "sourceLeadMs": lead,
            "bpm": beat["bpm"], "snrDb": round(full["snrDb"], 2), "previewSamples": excerpt["sampleCount"],
            "previewStartSample": excerpt["startSample"], "previewSnrDb": round(excerpt["snrDb"], 2)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "motion", "rest", "awb", "score", "noesis-tools", "output"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--modtools", type=Path, default=REPO / "modtools")
    parser.add_argument("--stock-model", type=Path, help="Use a locally supplied decoded copy of the verified stock Nico model.")
    parser.add_argument("--native-pack-root", type=Path, action="append", default=[])
    parser.add_argument("--blender", default="blender")
    parser.add_argument("--cc", default="cc")
    parser.add_argument("--ffmpeg", default="ffmpeg")
    args = parser.parse_args()
    os.umask(0o077)

    for name in ("source", "motion", "rest", "awb", "score", "noesis_tools", "modtools"):
        setattr(args, name, getattr(args, name).resolve(strict=True))
    if args.stock_model is not None:
        args.stock_model = args.stock_model.resolve(strict=True)
    args.native_pack_root = [value.resolve(strict=True) for value in args.native_pack_root]
    output = args.output.absolute()
    output = output.parent.resolve(strict=True) / output.name
    check(output.parent.is_dir() and not output.exists() and not output.is_symlink()
          and not output.is_relative_to(args.source), "Choose a fresh output outside the initialized source catalogs.")
    check(all(shutil.which(getattr(args, tool)) for tool in ("blender", "cc", "ffmpeg")),
          "Linux replay preparation requires Blender, a C compiler, and FFmpeg.")
    check(run("Noesis source revision check", ["git", "-C", args.noesis_tools, "rev-parse", "HEAD"], 20)
          == NOESIS_REVISION, "Check out the verified Noesis body and Avatar conversion revision.")
    check(all(digest(getattr(args, name)) == expected for name, expected in SOURCE_DIGESTS.items()),
          "The staged 0540 source files do not match the verified motion, rest, soundtrack, and score.")
    sys.path[:0] = [str(REPO), str(args.modtools), str(args.noesis_tools)]

    with TemporaryDirectory(prefix=".sifac-0540-body-audio-", dir=output.parent) as work:
        workspace = Path(work)
        published = workspace / "verified"
        published.mkdir(mode=0o700)
        timeline, body, model, audio = stock_inputs(args.source, args.stock_model, args.native_pack_root)
        (published / "stock-timeline.unity3d").write_bytes(timeline)
        (published / "nico-model.unity3d").write_bytes(model)
        print("Verified the stock Android body, Nico Avatar, timeline and audio donors.", flush=True)
        audio_receipt = prepare_audio(args, audio, workspace, published)
        print("Verified the original soundtrack and encoded native cues.", flush=True)
        body_receipt = prepare_body(args, body, model, workspace, published, audio_receipt["durationSeconds"])
        receipt = {"schema": "elichika.sifac-0540-body-audio/1", "sourceSha256": SOURCE_DIGESTS,
                   "body": body_receipt, "audio": audio_receipt, "noesisRevision": NOESIS_REVISION,
                   "files": {p.relative_to(published).as_posix(): digest(p) for p in sorted(published.rglob("*"))
                             if p.is_file()}}
        (published / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        check(not output.exists() and not output.is_symlink(), "The private output path changed during preparation.")
        published.rename(output)
    print("Verified the timed Nico native clip and published its private QA inputs.", flush=True)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TimeoutError) as error:
        sys.exit(str(error))
