"""Prepare a private Android hand accessory bundle from pinned local source inputs."""

import argparse
from hashlib import sha256
from io import BytesIO
import json
import math
import os
from pathlib import Path
import re

from PIL import Image
import UnityPy

from member_prop_hierarchy import MAX_PROP_TEXTURE_EDGE, _children, _component, _prefab, _single, _tree, graft
from stage_scene_mesh import require


_PROFILE = "elichika.native-member-prop-input/1"
_COVERAGE = "elichika.native-member-prop-coverage/1"
_PROFILE_FIELDS = {"schema", "sourceSha256", "textureSha256", "dynamicsSha256", "stockPropSha256",
                   "stockMemberSha256", "avatar", "member", "socket", "socketRestSha256", "grip"}
_HEX = re.compile(r"[a-f0-9]{64}\Z")
_PART = re.compile(r"[A-Za-z0-9_.-]{1,64}\Z")
_MAX_STOCK_BYTES = 64 << 20


def _json_bytes(value):
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True, allow_nan=False).encode()


def _digest(value):
    return sha256(value).hexdigest()


def _sha256(value):
    return isinstance(value, str) and _HEX.fullmatch(value) is not None


def _read(path, limit):
    with path.open("rb") as handle:
        data = handle.read(limit + 1)
    require(0 < len(data) <= limit, "A hand prop input has an unsupported size.")
    return data


def _pinned(path, expected):
    require(_sha256(expected), "Choose a pinned SHA-256 for the stock Android bundle.")
    raw = _read(path, _MAX_STOCK_BYTES)
    require(raw.startswith(b"UnityFS\0") and _digest(raw) == expected,
            "The Android Unity bundle differs from its pinned stock input.")
    return raw


def _profile(path):
    settings = json.loads(_read(path, 64 << 10))
    require(isinstance(settings, dict) and set(settings) == _PROFILE_FIELDS and settings["schema"] == _PROFILE,
            "Choose an exact hand prop calibration profile.")
    for field in ("sourceSha256", "stockPropSha256", "stockMemberSha256", "socketRestSha256"):
        require(_sha256(settings[field]), "A hand prop calibration profile is missing a required SHA-256.")
    dynamics = settings["dynamicsSha256"]
    require(dynamics is None or _sha256(dynamics), "The pinned dynamics SHA-256 is invalid.")
    textures = settings["textureSha256"]
    require(isinstance(textures, dict) and all(isinstance(name, str) and name and _sha256(pin)
                                              for name, pin in textures.items()),
            "The pinned hand prop texture checksums are invalid.")
    require(type(settings["member"]) is int and 1 <= settings["member"] <= 12,
            "The hand prop profile needs a valid native member slot.")
    require(isinstance(settings["avatar"], str) and 0 < len(settings["avatar"]) <= 128,
            "The hand prop profile needs an exact stock Avatar name.")
    return settings


def _rest_values(tree, field, keys):
    lanes = [float(tree[field][key]) + 0. for key in keys]
    require(all(math.isfinite(value) for value in lanes), "The stock hand has an invalid rest transform.")
    if field == "m_LocalRotation":
        require(abs(sum(value * value for value in lanes) - 1) <= .001, "The stock hand has an invalid rest rotation.")
        if next((value for value in reversed(lanes) if value), 1) < 0:
            lanes = [-value + 0. for value in lanes]
    return lanes


def stock_socket(raw, avatar_name, socket):
    """Resolve the exact stock Android Avatar and actual body Transform that it skins."""
    elements = socket.split("/") if isinstance(socket, str) else []
    require(0 < len(elements) <= 32 and all(_PART.fullmatch(name) and name not in {".", ".."} for name in elements),
            "Choose an exact member-relative stock hand path.")
    env = UnityPy.load(raw)
    objects = env.objects
    avatar = _single([obj for obj in objects if obj.type.name == "Avatar" and _tree(obj)["m_Name"] == avatar_name],
                     "The stock member model does not contain the selected unique Avatar.")
    file = avatar.assets_file
    require(int(file.target_platform) == 13, "The selected stock member model is not an Android bundle.")
    animator = _single([obj for obj in file.objects.values() if obj.type.name == "Animator"
                        and _tree(obj)["m_Avatar"] == {"m_FileID": 0, "m_PathID": avatar.path_id}],
                       "The selected stock Avatar needs one local Animator.")
    node = _component(animator.read().m_GameObject.deref(), "Transform")
    avatar_paths = {name for _, name in _tree(avatar)["m_TOS"]}
    rest, paths = [], []
    for i, name in enumerate(elements):
        path = "/".join(elements[:i + 1])
        require(path in avatar_paths, "The original Avatar does not declare the selected hand path.")
        node = _children(node).get(name)
        require(node is not None, "The stock member skeleton does not contain the selected Avatar hand path.")
        tree = _tree(node)
        paths.append(path)
        rest.append({"path": path,
                     "translation": _rest_values(tree, "m_LocalPosition", "xyz"),
                     "rotation": _rest_values(tree, "m_LocalRotation", "xyzw"),
                     "scale": _rest_values(tree, "m_LocalScale", "xyz")})
    hand = {"m_FileID": 0, "m_PathID": node.path_id}
    renderer = _single([obj for obj in file.objects.values() if obj.type.name == "SkinnedMeshRenderer"
                        and hand in _tree(obj)["m_Bones"]],
                       "The verified hand must be bound by one stock body SkinnedMeshRenderer.")
    return {"avatar": avatar_name, "socket": socket, "paths": paths, "rest": rest,
            "socketRestSha256": _digest(_json_bytes(rest))}, renderer


def prepare(stock_prop, stock_member, settings, source):
    """Prepare native data from an already checked local source. The caller owns I/O."""
    require(_digest(stock_prop) == settings["stockPropSha256"] and _digest(stock_member) == settings["stockMemberSha256"],
            "A stock hand prop bundle differs from its pinned content.")
    prefab, *_ = _prefab(UnityPy.load(stock_prop), settings["member"])
    require(int(prefab.assets_file.target_platform) == 13, "The selected stock hand prop is not an Android bundle.")
    resolved, renderer = stock_socket(stock_member, settings["avatar"], settings["socket"])
    require(resolved["socketRestSha256"] == settings["socketRestSha256"],
            "The stock hand rest rig differs from the calibrated grip profile.")
    identity = source["propSource"]
    require(identity["sha256"] == settings["sourceSha256"] and identity["textureSha256"] == settings["textureSha256"]
            and identity.get("dynamicsSha256") == settings["dynamicsSha256"],
            "The hand prop source differs from its pinned content.")
    require(not source["coverage"]["unresolvedDiffuseTextures"],
            "The original hand prop has unresolved diffuse textures.")
    textures = []
    for blob in source["textures"]:
        with Image.open(BytesIO(blob), formats=("PNG",)) as image:
            require(0 < image.width <= MAX_PROP_TEXTURE_EDGE and 0 < image.height <= MAX_PROP_TEXTURE_EDGE,
                    "An original hand prop texture exceeds supported native dimensions.")
            textures.append(image.convert("RGBA"))
    native, binding = graft(stock_prop, source["hierarchy"], textures, member=settings["member"],
                            socket=settings["socket"], target_paths=resolved["paths"], grip=settings["grip"],
                            skin_template=renderer)
    coverage = {"schema": _COVERAGE, "nativeBundleSha256": _digest(native), "stockPropSha256": settings["stockPropSha256"],
                "stockMemberSha256": settings["stockMemberSha256"], "avatar": resolved["avatar"],
                "socketRestSha256": resolved["socketRestSha256"], "sourceSha256": settings["sourceSha256"],
                "textureSha256": settings["textureSha256"], "dynamicsSha256": settings["dynamicsSha256"],
                "binding": binding, "grip": settings["grip"], "coverage": source["coverage"],
                "sourceDynamics": source["dynamics"],
                "runtimeSupport": {"nativeMaterial": "stock Android member prop shader, diffuse and tint",
                                   "sourceMaterialShaders": False, "sourceDynamics": False}}
    return native, coverage


def _source_path(path, root):
    if path is None:
        return None
    resolved = path.resolve(strict=True)
    require(not path.is_symlink() and resolved.is_relative_to(root), "Source inputs must be inside the given local root.")
    return resolved


def _prepare(args):
    from webtools.core.sifac_native_prop import load_accessory

    settings = _profile(args.profile)
    prop = _pinned(args.stock_prop, settings["stockPropSha256"])
    member = _pinned(args.stock_member, settings["stockMemberSha256"])
    expected = settings["dynamicsSha256"]
    require((args.dynamics is None) == (expected is None), "Supply the original local dynamics source when it is pinned.")
    root = args.source_root.resolve(strict=True)
    require(root.is_dir(), "Choose a local accessory source directory.")
    os.environ["SUKUSTA_DIR"] = str(root)
    source = load_accessory(_source_path(args.source, root), texture_root=_source_path(args.texture_root, root),
                            dynamics_path=_source_path(args.dynamics, root), expected_sha256=settings["sourceSha256"],
                            expected_textures=settings["textureSha256"], expected_dynamics_sha256=expected)
    native, coverage = prepare(prop, member, settings, source)
    payload = _json_bytes(coverage) + b"\n"
    args.output_dir.mkdir(mode=0o700)
    bundle = args.output_dir / "member-prop.unity3d"
    receipt = args.output_dir / "coverage.json"
    try:
        for destination, data in ((bundle, native), (receipt, payload)):
            with os.fdopen(os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as handle:
                handle.write(data)
    except BaseException:
        bundle.unlink(missing_ok=True)
        receipt.unlink(missing_ok=True)
        args.output_dir.rmdir()
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    inspect = commands.add_parser("inspect-socket", help="Check a pinned Android model and report the hand rest witness.")
    inspect.add_argument("--stock-member", type=Path, required=True)
    for option in ("stock-member-sha256", "avatar", "socket"):
        inspect.add_argument("--" + option, required=True)
    build = commands.add_parser("prepare", help="Create a private native hand prop and a separate coverage receipt.")
    for option in ("profile", "stock-prop", "stock-member", "source-root", "source", "output-dir"):
        build.add_argument("--" + option, type=Path, required=True)
    for option in ("texture-root", "dynamics"):
        build.add_argument("--" + option, type=Path)
    args = parser.parse_args()
    if args.command == "inspect-socket":
        resolved, _ = stock_socket(_pinned(args.stock_member, args.stock_member_sha256), args.avatar, args.socket)
        print(_json_bytes(resolved).decode())
    else:
        _prepare(args)


if __name__ == "__main__":
    main()
