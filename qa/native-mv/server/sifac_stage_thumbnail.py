#!/usr/bin/env python3
"""Render one thumbnail per SIFAC stage from the stage's own 3D data, for the SIFAC stages admin page.

The SIFAC data we hold has no stage-select pictures, so Elichika renders its own. Every stage gets the
same camera, size and shading, so the pictures differ only by the stage:

  - geometry and textures: the stage PAC through ModTools (webtools.core.sifac_stage_source and
    sifac_stage_geometry.build_preview with stage_basis=True, no motion: every node at its rest pose),
    with the noesis-llsifac decoders (SIFAC_TOOLS_DIR);
  - camera (CAMERA): in Blender's Z-up world of the imported stage, at (0, 14, 3) m looking at
    (0, -4, 2.5) m, a 20 mm lens on a 36 mm sensor (84 degrees across), 480x270 pixels. In the
    stage's glTF/Unity space (Y up) that is the camera at (0, 3, -14) looking at (0, 2.5, 4): from
    the audience side, above the front edge of the performance area, over the whole stage;
  - shading: unlit, every surface emits the base colour Blender's glTF importer builds for it (its
    texture, with the vertex colour where the stage has one), alpha as transparency, black
    background, Standard view transform; SIFAC shaders, lights and effects are not drawn;
  - render: Cycles on the CPU, 32 samples, seed 0, no adaptive sampling, no denoising, no light
    bounces; the PNG is then rewritten by Pillow without metadata, so the same inputs give the same
    bytes.

  python3 -I -B qa/native-mv/server/sifac_stage_thumbnail.py --pac-dir STAGE_DIR --noesis-tools DIR \\
      --blender BLENDER --out NEW_DIR [--modtools DIR] [--stage stNNN ...] [--threads N]

STAGE_DIR holds the original stNNN.pac files (read only). --modtools defaults to the repository's
ModTools gitlink checkout (modtools/). NEW_DIR (outside the repository: these pictures are
game-derived and are never committed) gets stNNN.png, SHA256SUMS and thumbnails.json (the inputs'
SHA-256, each picture's size and SHA-256, the camera and the tool versions). A stage that cannot be
rendered is listed under "failed" and the exit status is 1; the others are still written.

Pin a picture in the stage library with
  python3 -I sifac_stage_library.py add --out UPLOAD_DIR --thumbnail stNNN NEW_DIR/stNNN.png
(docs/sifac_stage_library.ko.md).
"""

import argparse
from contextlib import contextmanager
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

REPOSITORY = Path(__file__).resolve().parents[3]
FORMAT = "elichika.sifac-stage-thumbnails/1"
WIDTH, HEIGHT = 480, 270
STAGE_FILE = re.compile(r"(st[0-9]{3,4})\.pac")
CAMERA = {"location": [0.0, 14.0, 3.0], "target": [0.0, -4.0, 2.5], "lensMm": 20.0, "sensorWidthMm": 36.0,
          "clipStart": 0.1, "clipEnd": 1000.0, "space": "Blender Z-up world of the glTF stage (stage_basis=True)"}
RENDER = {"engine": "CYCLES", "device": "CPU", "samples": 32, "seed": 0, "adaptiveSampling": False,
          "denoising": False, "shading": "unlit emission of the imported glTF base colour, alpha as transparency",
          "background": [0, 0, 0], "viewTransform": "Standard", "width": WIDTH, "height": HEIGHT}

# Runs inside Blender (blender -b --factory-startup --python THIS -- GLB OUT.png THREADS SETTINGS.json).
BLENDER_SCRIPT = r'''
import json, sys
import bpy, mathutils

glb, out, threads, settings = sys.argv[sys.argv.index("--") + 1:]
settings = json.loads(open(settings, encoding="utf-8").read())
camera, render = settings["camera"], settings["render"]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=glb)
scene = bpy.context.scene
scene.frame_set(0)
for material in bpy.data.materials:
    if not material.use_nodes:
        continue
    nodes = material.node_tree
    bsdf = next((node for node in nodes.nodes if node.type == "BSDF_PRINCIPLED"), None)
    output = next((node for node in nodes.nodes if node.type == "OUTPUT_MATERIAL"), None)
    if bsdf is None or output is None:
        continue
    emission = nodes.nodes.new("ShaderNodeEmission")
    clear = nodes.nodes.new("ShaderNodeBsdfTransparent")
    mix = nodes.nodes.new("ShaderNodeMixShader")
    base = bsdf.inputs["Base Color"]
    if base.is_linked:
        nodes.links.new(base.links[0].from_socket, emission.inputs["Color"])
    else:
        emission.inputs["Color"].default_value = base.default_value
    alpha = bsdf.inputs["Alpha"]
    if alpha.is_linked:
        nodes.links.new(alpha.links[0].from_socket, mix.inputs["Fac"])
    else:
        mix.inputs["Fac"].default_value = alpha.default_value
    nodes.links.new(clear.outputs[0], mix.inputs[1])
    nodes.links.new(emission.outputs[0], mix.inputs[2])
    nodes.links.new(mix.outputs[0], output.inputs["Surface"])
lens = bpy.data.cameras.new("Thumbnail")
lens.lens, lens.sensor_fit, lens.sensor_width = camera["lensMm"], "HORIZONTAL", camera["sensorWidthMm"]
lens.clip_start, lens.clip_end = camera["clipStart"], camera["clipEnd"]
eye = bpy.data.objects.new("Thumbnail", lens)
scene.collection.objects.link(eye)
scene.camera = eye
eye.location = camera["location"]
direction = mathutils.Vector(camera["target"]) - mathutils.Vector(camera["location"])
eye.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
world = bpy.data.worlds.new("Thumbnail")
world.color = render["background"]
scene.world = world
settings_ = scene.render
settings_.engine = render["engine"]
settings_.resolution_x, settings_.resolution_y, settings_.resolution_percentage = render["width"], render["height"], 100
settings_.film_transparent = False
settings_.use_stamp = False
settings_.threads_mode, settings_.threads = "FIXED", int(threads)
settings_.image_settings.file_format, settings_.image_settings.color_mode = "PNG", "RGB"
settings_.image_settings.color_depth = "8"
scene.view_settings.view_transform, scene.view_settings.look = render["viewTransform"], "None"
scene.view_settings.exposure, scene.view_settings.gamma = 0.0, 1.0
cycles = scene.cycles
cycles.device, cycles.samples, cycles.seed, cycles.use_animated_seed = render["device"], render["samples"], render["seed"], False
cycles.use_adaptive_sampling, cycles.use_denoising = render["adaptiveSampling"], render["denoising"]
cycles.max_bounces, cycles.diffuse_bounces, cycles.glossy_bounces = 16, 0, 0
cycles.transmission_bounces, cycles.volume_bounces, cycles.transparent_max_bounces = 0, 0, 16
settings_.filepath = out
bpy.ops.render.render(write_still=True)
print("ELICHIKA-THUMBNAIL", bpy.app.version_string)
'''


class ThumbnailError(ValueError):
    """A stage could not be rendered; the message says why."""


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        while chunk := stream.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def _inside(path, root):
    path, root = Path(path).resolve(), Path(root).resolve()
    return path == root or root in path.parents


@contextmanager
def _tools_on_path(modtools, noesis_tools):
    previous_path, previous_env = list(sys.path), os.environ.get("SIFAC_TOOLS_DIR")
    sys.path.insert(0, str(Path(modtools).resolve()))
    os.environ["SIFAC_TOOLS_DIR"] = str(Path(noesis_tools).resolve())
    try:
        yield
    finally:
        sys.path[:] = previous_path
        if previous_env is None:
            os.environ.pop("SIFAC_TOOLS_DIR", None)
        else:
            os.environ["SIFAC_TOOLS_DIR"] = previous_env


def stage_glb(pac, modtools, noesis_tools):
    """(GLB bytes, PAC sha256) of the stage at its rest pose, through ModTools."""
    with _tools_on_path(modtools, noesis_tools):
        try:
            from webtools.core import sifac_stage_geometry as geometry
            from webtools.core import sifac_stage_source as source
        except ImportError as error:
            raise ThumbnailError(f"ModTools at {modtools} cannot be imported: {error}") from None
        needed = ("_read_pac", "decoder_modules", "_arc", "_stage_model", "_stage_textures", "_texture_files")
        missing = [name for name in needed if not hasattr(source, name)]
        if missing or not hasattr(geometry, "build_preview"):
            raise ThumbnailError(f"ModTools at {modtools} lacks the stage reader this renderer uses "
                                 f"(sifac_stage_source.{', '.join(missing) or 'build_preview'}); use the gitlink commit")
        raw, digest = source._read_pac(Path(pac), None)
        native, bmarc, btx, png = source.decoder_modules()
        try:
            packs = source._arc(raw, native)
            model = source._stage_model(packs, native, bmarc)
            images, _, _ = source._stage_textures(source._texture_files(packs, native), model, btx, png)
            return geometry.build_preview(model, images, [], stage_basis=True), digest
        except (IndexError, KeyError, ValueError) as error:
            raise ThumbnailError(f"{Path(pac).name}: {error}") from None


def canonical_png(raw):
    """The picture re-encoded by Pillow: RGB, 8 bit, no text chunks or timestamps."""
    from PIL import Image

    with Image.open(io.BytesIO(raw)) as image:
        if image.size != (WIDTH, HEIGHT):
            raise ThumbnailError(f"Blender wrote {image.size[0]}x{image.size[1]}, not {WIDTH}x{HEIGHT}")
        out = io.BytesIO()
        image.convert("RGB").save(out, format="PNG", optimize=False, compress_level=9)
    return out.getvalue()


def render(glb, blender, work, threads):
    """Render GLB bytes with BLENDER_SCRIPT and return (canonical PNG bytes, Blender version)."""
    work = Path(work)
    (work / "stage.glb").write_bytes(glb)
    (work / "render.py").write_text(BLENDER_SCRIPT, encoding="utf-8")
    (work / "settings.json").write_text(json.dumps({"camera": CAMERA, "render": RENDER}), encoding="utf-8")
    raw = work / "raw.png"
    done = subprocess.run([str(blender), "-b", "--factory-startup", "-noaudio", "--python", str(work / "render.py"), "--",
                           str(work / "stage.glb"), str(raw), str(threads), str(work / "settings.json")],
                          capture_output=True, text=True, cwd=work)
    version = re.findall(r"^ELICHIKA-THUMBNAIL (\S+)$", done.stdout, re.M)
    if done.returncode != 0 or not version or not raw.is_file():
        tail = (done.stdout + done.stderr).strip().splitlines()[-5:]
        raise ThumbnailError("Blender did not render the stage: " + " | ".join(tail))
    return canonical_png(raw.read_bytes()), version[0]


def stage_pacs(pac_dir, wanted):
    found = {}
    for path in sorted(Path(pac_dir).iterdir()):
        match = STAGE_FILE.fullmatch(path.name)
        if match and path.is_file():
            found[match.group(1)] = path
    if wanted:
        missing = [stage for stage in wanted if stage not in found]
        if missing:
            raise ThumbnailError(f"{pac_dir} has no {', '.join(m + '.pac' for m in missing)}")
        found = {stage: found[stage] for stage in wanted}
    if not found:
        raise ThumbnailError(f"{pac_dir} holds no stNNN.pac")
    return found


def run(pac_dir, out, modtools, noesis_tools, blender, stages=(), threads=4, log=print):
    out = Path(out)
    if _inside(out, REPOSITORY):
        raise ThumbnailError(f"--out {out} is inside the repository; the pictures are game-derived and are never committed")
    if out.is_symlink() or (out.exists() and (not out.is_dir() or any(out.iterdir()))):
        raise ThumbnailError(f"--out {out} already exists and is not an empty folder")
    pacs = stage_pacs(pac_dir, list(stages))
    out.mkdir(parents=True, exist_ok=True)
    rendered, failed, versions = [], [], set()
    for stage_id, pac in pacs.items():
        try:
            glb, pac_sha = stage_glb(pac, modtools, noesis_tools)
            with tempfile.TemporaryDirectory(prefix="sifac-thumb-") as work:
                picture, version = render(glb, blender, work, threads)
        except (ThumbnailError, OSError) as error:
            failed.append({"id": stage_id, "pac": pac.name, "reason": str(error)})
            log(f"{stage_id}: FAILED {error}")
            continue
        versions.add(version)
        name = f"{stage_id}.png"
        (out / name).write_bytes(picture)
        rendered.append({"id": stage_id, "pac": pac.name, "pacSha256": pac_sha, "file": name, "size": len(picture),
                         "sha256": sha256_bytes(picture)})
        log(f"{stage_id}: {len(picture)} bytes {sha256_bytes(picture)}")
    (out / "SHA256SUMS").write_text("".join(f"{item['sha256']}  {item['file']}\n" for item in rendered), encoding="utf-8")
    document = {"format": FORMAT, "camera": CAMERA, "render": RENDER, "blender": sorted(versions),
                "glb": "ModTools sifac_stage_geometry.build_preview(stage_basis=True), no motion",
                "stages": rendered, "failed": failed}
    (out / "thumbnails.json").write_text(json.dumps(document, indent=1) + "\n", encoding="utf-8")
    return document


def main(argv=None):
    parser = argparse.ArgumentParser(description="Render one fixed-camera thumbnail per SIFAC stage PAC.")
    parser.add_argument("--pac-dir", required=True, type=Path, help="folder with the original stNNN.pac files")
    parser.add_argument("--noesis-tools", required=True, type=Path, help="noesis-llsifac tools folder (SIFAC_TOOLS_DIR)")
    parser.add_argument("--blender", required=True, type=Path, help="Blender 4.x executable")
    parser.add_argument("--out", required=True, type=Path, help="new folder outside the repository")
    parser.add_argument("--modtools", type=Path, default=REPOSITORY / "modtools", help="ModTools checkout (default: the gitlink)")
    parser.add_argument("--stage", action="append", default=[], help="only this stage (repeatable)")
    parser.add_argument("--threads", type=int, default=4)
    args = parser.parse_args(argv)
    if shutil.which(str(args.blender)) is None and not args.blender.is_file():
        parser.error(f"--blender {args.blender} is not an executable")
    try:
        document = run(args.pac_dir, args.out, args.modtools, args.noesis_tools, args.blender, args.stage, args.threads)
    except ThumbnailError as error:
        print(f"sifac_stage_thumbnail: {error}", file=sys.stderr)
        return 1
    print(f"{len(document['stages'])} thumbnail(s) in {args.out}; {len(document['failed'])} failed")
    return 1 if document["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
