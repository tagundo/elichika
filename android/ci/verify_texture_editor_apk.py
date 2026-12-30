"""Bind the final APK's texture editor UI and Python code to reviewed sources."""
import argparse
import hashlib
import importlib.util
import io
import json
import marshal
from pathlib import Path
import types
import zipfile


SOURCE = Path(__file__).resolve().parents[2]
PYTHON_ASSET = "assets/chaquopy/app.imy"
STATIC_FILES = tuple("webtools/web/" + name for name in (
    "index.html", "static/app.js", "static/style.css", "static/platform.js", "static/model-viewer.js",
    "static/viewer-persistence.js", "static/sifas-material.js",
    "static/viewer-uv-color.js", "static/texture-png.js",
    "static/texture-color-math.js", "static/texture-color-worker.js",
    "static/texture-paint-engine.js", "static/texture-uv-selection.js",
    "static/viewer-interaction-tools.js", "static/viewer-interaction-tools.css",
    "static/viewer-signed-inputs.js", "static/viewer-signed-inputs.css",
    "static/viewer-editing.js", "static/viewer-physics.js", "static/viewer-thumbnails.js",
    "static/viewer-mesh-tools.js", "static/viewer-mesh-runtime.js", "static/viewer-outlines.js", "static/viewer-near-clip.js",
    "static/viewer-transplants.js", "static/viewer-rig.js", "static/panel-settings.js", "static/viewer-texture-tools.js",
    "static/viewer-texture-tools.css", "static/uv-face-core.js", "static/viewer-uv-faces.js",
    "static/viewer-fbx.js", "static/viewer-fbx.css", "static/viewer-session.js", "static/viewer-session.css",
    "static/texture-panel-expand.js",
    "static/texture-panel-expand.css", "static/vendor/fflate-0.8.2/fflate.min.js",
    "static/mv-studio.js", "static/mv-studio-native.js", "static/mv-studio-scene.js", "static/mv-studio.css",
    "static/mv-studio-lighting.js", "static/mv-studio-penlight.js",
    "static/mv-studio-props.js", "static/mv-studio-split.js",
    "static/mv-studio-stage-material.js", "static/mv-studio-stage-coloring.js", "static/mv-studio-physics.js",
    "static/mv-studio-stage-display.js", "static/mv-studio-stage-motion.js", "static/mv-studio-post.js",
    "static/mv-studio-dof-focus.js", "static/mv-studio-dof.js", "static/mv-studio-hdr.js",
    "static/mv-studio-flare.js", "static/mv-studio-stage-overlay.js", "static/mv-studio-shaft.js", "static/mv-studio-title.js",
    "static/mv-studio-display-camera.js", "static/mv-studio-member-ik.js",
    "static/mv-studio-view-target.js",
    "static/mv-studio-beats.js", "static/mv-studio-clip-group.js", "static/mv-studio-guide.js",
    "static/mv-studio-presets.js", "static/mv-studio-shots.js", "static/mv-studio-tools.css",
    "static/vendor/fflate-0.8.2/LICENSE")) + (
    "adminui/web/index.html", "adminui/web/ui/app.js", "adminui/web/ui/style.css",
    "adminui/web/ui/game-quality.js", "adminui/web/ui/game-quality.css", "adminui/web/ui/panel-settings.js",
    "adminui/web/ui/mv-remove.js") + (
    "webtools/web/static/vendor/three-r128/three.min.js",
    "webtools/core/resources/viewer_clip.json", "webtools/core/viewer_clip_node.js",
    "webtools/web/static/tool-form.css", "webtools/web/static/tool-form.js",
    "webtools/web/static/tool-game-costumes.js", "webtools/web/static/tool-in-viewer.js",
    "webtools/web/static/viewer-clip-check.js", "webtools/web/static/viewer-clip-core.js",
    "webtools/web/static/viewer-clip-moment.js", "webtools/web/static/viewer-clip-panel.js",
    "webtools/web/static/viewer-clip-state.js", "webtools/web/static/viewer-clip.css",
    "webtools/web/static/viewer-clip-pose.js", "webtools/web/static/viewer-clip-repair.js",
    "webtools/web/static/viewer-clip-texts.js", "webtools/web/static/viewer-clip-worker.js",
    "webtools/web/static/vendor/three-r128/GLTFLoader.js", "webtools/web/static/viewer-quality.js",
    "webtools/web/static/thumbnail-sdk/outer-border.png", "webtools/web/static/thumbnail-sdk/member-colors.json",
    "webtools/web/static/thumbnail-sdk/template.json", "webtools/web/static/thumbnail-sdk/gradient.png",
    "webtools/web/static/thumbnail-sdk/pattern.png", "webtools/web/static/thumbnail-sdk/profile.json",
    "webtools/web/static/thumbnail-sdk/inner-mask.png", "webtools/web/static/thumbnail-sdk/camera-provenance.json",
    "webtools/web/static/thumbnail-sdk/template-reference.png", "webtools/web/static/thumbnail-sdk/cross.png",
    "webtools/core/resources/waifu2x/scale2.0x_model.bin")
MODTOOLS_ROOT_MODULES = (
    "costume_part_transplant", "costume_transplant", "lower_body_swap",
    "graft_game_compat", "graft_texture_atlas", "graft_atlas_geometry",
    "graft_uv_reuse", "graft_uv_upscale", "transplant_bundle_io")
MODULES = (
    "webtools/server", "webtools/i18n", "webtools/core/viewer_texture_tools",
    "mv_studio_live", "mv_studio_manage", "mv_studio_native_assets", "webtools/core/mv_studio",
    "mv_song_pack", "mv_song_stage_review", "mv_song_ledger", "mv_song_remove",
    "webtools/core/mv_studio_game", "webtools/core/mv_studio_timeline", "webtools/core/mv_studio_quality",
    "webtools/core/mv_studio_props", "webtools/core/mv_studio_split",
    "webtools/core/mv_studio_stage_materials", "webtools/core/mv_studio_stage_coloring",
    "webtools/core/mv_studio_stage_display", "webtools/core/mv_studio_stage_motion", "webtools/core/mv_studio_stage_nodes",
    "webtools/core/mv_studio_stage_overlay", "webtools/core/mv_studio_shaft", "webtools/core/mv_studio_stage_title",
    "webtools/clipcheck", "webtools/core/both_games",
    "webtools/core/costume_pictures", "webtools/core/costume_render",
    "webtools/core/costume_zip", "webtools/core/game_suits",
    "webtools/core/input_facts", "webtools/core/live_costume",
    "webtools/core/member_names", "webtools/core/mod_install",
    "webtools/core/mv_studio_display_camera", "webtools/core/mv_studio_member_ik",
    "webtools/core/viewer_clip", "webtools/core/viewer_clip_panel", "webtools/i18n_tools",
    "webtools/tools/both", "webtools/tools/checks",
    "webtools/tools/forms", "webtools/tools/history",
    "webtools/tools/installing", "webtools/tools/live_costume",
    "webtools/tools/packing", "webtools/tools/results",
    "webtools/tools/run_models", "webtools/tools/words",
    "webtools/vendor/__init__", "webtools/vendor/addon_zip",
    "webtools/vendor/sifac_ios_pack", "webtools/vendor/sifas_asset_crypto",
    "webtools/vendor/unity_platforms",
    "webtools/core/mv_studio_presets", "webtools/core/viewer_session",
    "webtools/core/texture_image_io", "webtools/core/texture_project_io", "webtools/core/texture_resize",
    "webtools/core/model_edits", "webtools/core/model_viewer",
    "webtools/core/viewer_mesh_tools", "webtools/core/viewer_uv_move", "webtools/core/waifu2x_cpu", "webtools/core/viewer_transplants",
    "webtools/core/viewer_mod_flow", "webtools/core/viewer_mod_pair_edits", "webtools/tools/fbx",
    "webtools/core/costume_fbx", "webtools/core/viewer_fbx", "webtools/core/model_fbx", "webtools/core/model_fbx_export",
    "webtools/core/model_fbx_import", "webtools/core/model_fbx_places", "webtools/core/model_fbx_textures", "webtools/core/fbx_format",
    "webtools/core/fbx_scene", "webtools/core/fbx_space", "webtools/core/mesh_channels", "webtools/core/mesh_rebuild",
    "webtools/core/model_scene",
    "webtools/core/viewer_mod_package", "webtools/core/viewer_mod_sources",
    "costume_face_installer", "costume_scene_installer", "costume_scene_clones",
    "costume_scene_sources", "costume_management",
    "webtools/core/model_faces", "webtools/core/viewer_thumbnails",
    "game_quality_settings", "adminui/server", "adminui/i18n",
    "adminui/tools/registry", "adminui/tools/game_quality", "adminui/tools/mv_remove") + MODTOOLS_ROOT_MODULES + (
    "webtools/core/model_animation", "webtools/core/viewer_motion_i18n") + (
    "adminui/tools/installers", "adminui/tools/costume_thumbnail", "adminui/serverctl",
    "webtools/core/mod_thumbnail_replace", "webtools/core/viewer_thumbnail_roles",
    "webtools/core/viewer_archive", "webtools/core/viewer_scene_format",
    "costume_addon_installer", "costume_installer_defaults",
    "live_addon_installer", "card_addon_installer", "camera_live_timeline_replacer",
    "elichika_costume_transparency_tool")


def _entries(archive, label):
    result = {}
    for entry in archive.infolist():
        if entry.filename in result:
            raise ValueError(label + " has a duplicate archive entry: " + entry.filename)
        result[entry.filename] = entry
    return result


def _canonical(source, name):
    modtools = name.startswith("webtools/") or name.removesuffix(".py") in MODTOOLS_ROOT_MODULES
    return source / ("modtools" if modtools else "") / name


def _bytecode_optimization(raw, expected, name):
    if len(raw) <= 16 or raw[:4] != importlib.util.MAGIC_NUMBER:
        raise ValueError("Use the matching Python version to verify APK bytecode: " + name)
    if int.from_bytes(raw[4:8], "little") not in (0, 1, 3):
        raise ValueError("Invalid APK bytecode header: " + name)
    stream = io.BytesIO(raw[16:])
    try:
        actual = marshal.load(stream)
    except (EOFError, ValueError, TypeError) as error:
        raise ValueError("Invalid APK bytecode: " + name) from error
    if not isinstance(actual, types.CodeType) or stream.read():
        raise ValueError("Invalid APK bytecode payload: " + name)
    def normalized(code):
        return code.replace(co_filename="<reviewed-source>", co_consts=tuple(
            normalized(value) if isinstance(value, types.CodeType) else value
            for value in code.co_consts))
    actual = normalized(actual)
    # Compile without executing APK code. Chaquopy may use a different source
    # filename or optimization level; both still need identical executable code,
    # constants, names, line and exception tables, including nested functions.
    for optimization in (0, 1, 2):
        reviewed = compile(expected, actual.co_filename, "exec", dont_inherit=True,
                           optimize=optimization)
        if actual == normalized(reviewed):
            return optimization
    raise ValueError("APK bytecode differs from reviewed texture-editor source: " + name)


def verify(apk, source=SOURCE):
    source = Path(source)
    files, modules = {}, {}
    with zipfile.ZipFile(apk) as archive:
        outer = _entries(archive, "APK")
        if PYTHON_ASSET not in outer or not outer[PYTHON_ASSET].file_size:
            raise ValueError("The APK is missing its Chaquopy Python payload.")
        # Stream the nested archive; do not allocate or extract an entire APK.
        with archive.open(PYTHON_ASSET) as payload, zipfile.ZipFile(payload) as python:
            entries = _entries(python, "Chaquopy payload")
            for name in STATIC_FILES:
                expected = _canonical(source, name).read_bytes()
                if (not expected or name not in entries
                        or entries[name].file_size != len(expected)
                        or python.read(name) != expected):
                    raise ValueError("APK texture-editor resource differs or is missing: " + name)
                files[name] = {"bytes": len(expected),
                               "sha256": hashlib.sha256(expected).hexdigest()}
            for name in MODULES:
                expected = _canonical(source, name + ".py").read_bytes()
                if not expected:
                    raise ValueError("Reviewed texture-editor Python source is empty: " + name)
                found = [name + suffix for suffix in (".py", ".pyc") if name + suffix in entries]
                if not found:
                    raise ValueError("APK texture-editor Python module is missing: " + name)
                modules[name] = []
                for path in found:
                    if not 0 < entries[path].file_size <= 16 * 1024 * 1024:
                        raise ValueError("Invalid APK texture-editor Python module size: " + path)
                    raw = python.read(path)
                    row = {"path": path, "bytes": len(raw),
                           "sha256": hashlib.sha256(raw).hexdigest()}
                    if path.endswith(".py"):
                        if raw != expected:
                            raise ValueError("APK Python source differs from reviewed module: " + path)
                        row["source_bytes_equal"] = True
                    else:
                        row["optimization"] = _bytecode_optimization(raw, expected, path)
                        row["executable_code_equal"] = True
                    modules[name].append(row)
    with Path(apk).open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"status": "PASS", "apk_sha256": digest, "static_files": files,
            "python_modules": modules,
            "scope": "Actual signed APK resources and executable Python source/bytecode equal reviewed sources; no native UI execution claim."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("apk", type=Path)
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = verify(args.apk, args.source)
    except Exception as error:
        report = {"status": "FAIL", "error": str(error)}
    args.report.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    if report["status"] != "PASS":
        raise SystemExit("The APK texture editor differs from its reviewed sources.")


if __name__ == "__main__":
    main()
