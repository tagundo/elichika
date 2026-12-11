"""A1: source skinned multi-joint stage draws as SkinnedMeshRenderers (stage_scene_skin, prepare_stage option)."""

from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
from struct import pack, unpack
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import MagicMock, patch

import numpy as np
from PIL import Image
import UnityPy
from UnityPy.helpers.MeshHelper import MeshHandler

import sifac_0540_stage
import stage_scene_skin
import stage_timeline_materials
from sifac_0540_stage import prepare_stage, write_standalone_stage
from stage_scene_skin import add_skinned_draws
from webtools.core import sifac_actor_motion as actor_motion
from webtools.core import sifac_native_laser, sifac_native_stage, sifac_stage_emission, sifac_stage_geometry
from webtools.core import sifac_stage_material_motion, sifac_stage_program, sifac_stage_source


AXIS = np.diag([1., 1., -1., 1.])
BASIS = {"translation": (1, 1, -1), "rotation": (-1, -1, 1, 1), "scale": (1, 1, 1)}
FIELDS = {"translation": "m_LocalPosition", "rotation": "m_LocalRotation", "scale": "m_LocalScale"}
PROPERTIES = {"localPosition": "translation", "localRotation": "rotation", "localScale": "scale"}
IDENTITY_BIND = {f"e{r}{c}": float(r == c) for r in range(4) for c in range(4)}


def f32(value):
    return unpack("<f", pack("<f", value))[0]


def quaternion_matrix(q):
    x, y, z, w = np.asarray(q, dtype=float) / np.linalg.norm(q)
    return np.asarray([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                       [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                       [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def trs(translation, rotation, scale):
    matrix = np.eye(4)
    matrix[:3, :3] = quaternion_matrix(rotation) * np.asarray(scale, dtype=float)
    matrix[:3, 3] = translation
    return matrix


def bind_matrix(row):
    return np.asarray([[row[f"e{r}{c}"] for c in range(4)] for r in range(4)], dtype=float)


def read_skins(raw):
    """{carrier path: the Unity data of its SkinnedMeshRenderer}: float32 vertices, bone paths, bind poses, the
    (vertices, 4) joint and weight lanes, the raw bone stream, and the float32 rest TRS of every rig transform
    (path below the rig root)."""
    env = UnityPy.load(raw)
    _, _, rig = stage_scene_skin._rig_objects(env)
    by_id = {transform.path_id: path for path, (transform, _) in rig.items()}
    rest = {}
    for path, (transform, _) in rig.items():
        tree = transform.read_typetree()
        rest[path] = {prop: [float(tree[field][axis]) for axis in ("xyzw" if prop == "rotation" else "xyz")]
                      for prop, field in FIELDS.items()}
    skins = {}
    for obj in env.objects:
        if obj.class_id != 137:
            continue
        renderer = obj.read()
        mesh = renderer.m_Mesh.deref()
        handler = MeshHandler(mesh.read())
        handler.process()
        tree = mesh.read_typetree()
        vertex = tree["m_VertexData"]
        count = vertex["m_VertexCount"]
        root = by_id[renderer.m_RootBone.m_PathID]
        assert root not in skins, root
        skins[root] = NS(vertices=np.asarray(handler.m_Vertices, dtype=float).reshape(-1, 3),
                         joints=np.asarray(handler.m_BoneIndices), weights=np.asarray(handler.m_BoneWeights),
                         stream=bytes(vertex["m_DataSize"][-32 * count:]),
                         bones=[by_id[bone.m_PathID] for bone in renderer.m_Bones],
                         binds=[bind_matrix(row) for row in tree["m_BindPose"]],
                         root=root, rest=rest, renderer=obj.read_typetree(), game=renderer.m_GameObject.read())
    return skins


def read_skin(raw):
    """The one SkinnedMeshRenderer of a one-full-weight-joint draw, with its joints as one index per vertex."""
    skins = read_skins(raw)
    assert len(skins) == 1, len(skins)
    skin, = skins.values()
    assert (skin.weights == [1, 0, 0, 0]).all() and not skin.joints[:, 1:].any()
    skin.joints = skin.joints[:, 0]
    return skin


def unity_worlds(paths, local_of):
    worlds = {}

    def world(path):
        if path not in worlds:
            parent, _, _ = path.rpartition("/")
            local = trs(*(local_of(path, prop) for prop in ("translation", "rotation", "scale")))
            worlds[path] = local if not parent else world(parent) @ local
        return worlds[path]

    return {path: world(path) for path in paths}


def cpu_skin(skin, worlds):
    """bone.localToWorld * bindpose * v for each vertex (one full-weight joint: ``joints`` one index per vertex), or
    the linear blend sum_k weight_k * bone_k.localToWorld * bindpose_k * v (``joints`` and ``weights`` lanes)."""
    matrices = np.asarray([worlds[bone] @ bind for bone, bind in zip(skin.bones, skin.binds)])
    homogeneous = np.column_stack((skin.vertices, np.ones(len(skin.vertices))))
    if skin.joints.ndim == 1:
        return np.einsum("vij,vj->vi", matrices[skin.joints][:, :3, :], homogeneous)
    return np.einsum("vk,vkij,vj->vi", skin.weights, matrices[skin.joints][:, :, :3, :], homogeneous)


# --------------------------------------------------------------------------------------------------------------
# Always-run unit tests
# --------------------------------------------------------------------------------------------------------------

def _node(name, parent=None, **trs_values):
    return {"name": name, "parent": parent, "translation": trs_values.get("translation", [0., 0., 0.]),
            "rotation": trs_values.get("rotation", [0., 0., 0., 1.]), "scale": trs_values.get("scale", [1., 1., 1.])}


def _row(**changes):
    row = {"node": 2, "submesh": {"material": 0, "positions": [[0., 0., 0.], [1., 0., 0.], [0., 1., 0.]],
                                  "triangles": [[0, 1, 2]]},
           "bones": [1], "bindPoses": [dict(IDENTITY_BIND)], "joints": [[0, 0, 0, 0]] * 3,
           "weights": [[1., 0., 0., 0.]] * 3}
    row.update(changes)
    return row


def _stage(row, nodes=None):
    nodes = nodes or [_node("Root"), _node("A", 0), _node("StageSkin0")]
    return {"hierarchy": {"nodes": nodes, "materials": [{"name": "flag_mt"}]}, "skinnedDraws": [row]}


class SkinnedRowValidationTest(unittest.TestCase):
    """Rows are refused before any Unity data is read."""

    def refuse(self, stage, message):
        with self.assertRaisesRegex(ValueError, message):
            add_skinned_draws(b"", stage, b"")

    def test_rows_need_an_identity_carrier_weighted_joints_and_affine_binds(self):
        self.refuse({"hierarchy": {"nodes": [], "materials": []}}, "Choose a stage with skinned draws")
        self.refuse({"hierarchy": {"nodes": [], "materials": []}, "skinnedDraws": []},
                    "Choose a stage with skinned draws")
        self.refuse(_stage({**_row(), "extra": 1}), "unsupported fields")
        self.refuse(_stage(_row(node=1)), "identity root carrier")
        self.refuse(_stage(_row(), [_node("Root"), _node("A", 0), _node("StageSkin0", 0)]), "identity root carrier")
        self.refuse(_stage(_row(), [_node("Root"), _node("A", 0), _node("StageSkin0", translation=[0., 1., 0.])]),
                    "identity root carrier")
        self.refuse(_stage(_row(), [_node("Root"), _node("A", 0), {**_node("StageSkin0"), "submeshes": [{}]}]),
                    "identity root carrier")
        self.refuse(_stage(_row(bones=[2])), "invalid bone bindings")
        self.refuse(_stage(_row(bones=[1, 1], bindPoses=[IDENTITY_BIND] * 2)), "invalid bone bindings")
        self.refuse(_stage(_row(bindPoses=[{**IDENTITY_BIND, "e30": .5}])), "finite affine bind")
        self.refuse(_stage(_row(bindPoses=[])), "finite affine bind")
        self.refuse(_stage(_row(weights=[[.5, .4, 0., 0.]] * 3)), WEIGHTS)
        self.refuse(_stage(_row(joints=[[0, 1, 0, 0]] * 3)), WEIGHTS)
        self.refuse(_stage(_row(joints=[[1, 0, 0, 0]] * 3)), WEIGHTS)
        self.refuse(_stage(_row(joints=[[0, 0, 0, 0]] * 2, weights=[[1., 0., 0., 0.]] * 2)), WEIGHTS)
        self.refuse({**_stage(_row()), "skinnedDraws": [_row(), _row()]}, "share one carrier")

    def test_port_weight_reductions_name_one_skinned_draw_each(self):
        record = {"draw": "flag", "carrier": "StageSkin0", "material": "flag_mt", "weightCount": 5}
        for reductions in ({}, [record, record], [{**record, "carrier": "A"}], [{**record, "carrier": ["x"]}],
                           [None]):
            self.refuse({**_stage(_row()), "skinWeightReductions": reductions}, "ambiguous port weight reduction")


WEIGHTS = "one to four weighted joints per vertex, weights summing to 1"
# Root, two joints and a second-level joint, then the carrier: bones [1, 0, 3, 2] are A, Root, B/C, B.
BLEND_NODES = [_node("Root"), _node("A", 0), _node("B", 0), _node("C", 2), _node("StageSkin0")]


def _blend(joints, weights, bones=(1, 0, 3, 2)):
    count = len(joints)
    return {"node": len(BLEND_NODES) - 1,
            "submesh": {"material": 0, "positions": [[float(i), 0., 0.] for i in range(count)],
                        "triangles": [[0, 1, 2]]},
            "bones": list(bones), "bindPoses": [dict(IDENTITY_BIND)] * len(bones), "joints": joints,
            "weights": weights}


def _skin(row, nodes=BLEND_NODES):
    return stage_scene_skin._skin(row, nodes, stage_scene_skin._node_paths(nodes))


class BlendedRowTest(unittest.TestCase):
    """Rows with two to four weighted joints per vertex: accepted as ModTools gives them, written strongest first."""

    def test_two_to_four_influences_are_ordered_strongest_first_and_ties_by_joint(self):
        joints = [[0, 0, 0, 0], [0, 1, 0, 0], [0, 1, 2, 0], [0, 1, 2, 3], [1, 2, 0, 0], [0, 3, 0, 0]]
        weights = [[1, 0, 0, 0], [.25, .75, 0, 0], [.2, .5, .3, 0], [.1, .2, .3, .4], [.5, .5, 0, 0],
                   [.4, .6, -0., 0]]
        carrier, bones, submesh, binds, written, lanes = _skin(_blend(joints, weights))
        self.assertEqual((carrier, bones), ("StageSkin0", ["Root/A", "Root", "Root/B/C", "Root/B"]))
        self.assertEqual((written.dtype, lanes.dtype), (np.uint32, np.float32))
        np.testing.assert_array_equal(written, [[0, 0, 0, 0], [1, 0, 0, 0], [1, 2, 0, 0], [3, 2, 1, 0],
                                                [1, 2, 0, 0], [3, 0, 0, 0]])
        np.testing.assert_array_equal(lanes, np.float32([[1, 0, 0, 0], [.75, .25, 0, 0], [.5, .3, .2, 0],
                                                         [.4, .3, .2, .1], [.5, .5, 0, 0], [.6, .4, 0, 0]]))
        self.assertFalse(np.signbit(lanes).any())  # the -0. slot is written as +0.
        # The order changes no blended position: the same (joint, weight) pairs per vertex.
        for vertex in range(len(joints)):
            self.assertEqual(sorted(zip(written[vertex].tolist(), lanes[vertex].tolist())),
                             sorted(zip(joints[vertex], np.float32(weights[vertex]).tolist())))

    def test_a_rigid_row_keeps_its_lanes(self):
        joints = [[2, 0, 0, 0], [0, 0, 0, 0], [3, 0, 0, 0]]
        *_, written, lanes = _skin(_blend(joints, [[1., 0., 0., 0.]] * 3))
        np.testing.assert_array_equal(written, joints)
        np.testing.assert_array_equal(lanes, [[1, 0, 0, 0]] * 3)

    def test_a_sum_within_the_tolerance_and_a_repeated_joint_are_accepted(self):
        *_, written, lanes = _skin(_blend([[0, 1, 0, 0], [0, 0, 0, 0]] + [[0, 0, 0, 0]],
                                          [[.5, .4999995, 0, 0], [.5, .5, 0, 0], [1, 0, 0, 0]]))
        np.testing.assert_array_equal(written[:2], [[0, 1, 0, 0], [0, 0, 0, 0]])
        np.testing.assert_array_equal(lanes[:2], np.float32([[.5, .4999995, 0, 0], [.5, .5, 0, 0]]))

    def test_invalid_weights_are_refused(self):
        def refuse(joints, weights, **row):
            with self.assertRaisesRegex(ValueError, WEIGHTS):
                _skin({**_blend(joints, weights), **row})

        good = [[0, 1, 0, 0]] * 3
        refuse(good, [[.5, .4, 0, 0]] * 3)                              # sum off
        refuse(good, [[.5, .499998, 0, 0]] * 3)                         # sum off by more than 1e-6
        refuse(good, [[1.1, -.1, 0, 0]] * 3)                            # negative
        refuse(good, [[float("nan"), 0, 0, 0]] * 3)                     # not finite
        refuse(good, [[float("inf"), 0, 0, 0]] * 3)
        refuse([[0, 1, 2, 0]] * 3, [[.5, .5, 0, 0]] * 3)                # padded slot with a non-zero joint
        refuse(good, [[1 - 1e-50, 1e-50, 0, 0]] * 3)                    # a weight that is 0 in float32
        refuse(good, [[0, 0, 0, 0]] * 3)                                # no weighted joint
        refuse([[0, 1, 2, 3, 0]] * 3, [[.2] * 5] * 3)                   # more than four influences
        refuse([[0, 1, 0]] * 3, [[.5, .5, 0]] * 3)                      # fewer than four lanes
        refuse([[0, 4, 0, 0]] * 3, [[.5, .5, 0, 0]] * 3)                # joint past the bone list
        refuse([[0, -1, 0, 0]] * 3, [[.5, .5, 0, 0]] * 3)               # negative joint
        refuse([[0., 1., 0., 0.]] * 3, [[.5, .5, 0, 0]] * 3)            # joints are not integers
        refuse([[0, 1, 0, 0]] * 2, [[.5, .5, 0, 0]] * 2,                # not one lane row per vertex
               submesh=_blend(good, [[.5, .5, 0, 0]] * 3)["submesh"])

    def test_the_bone_limit_is_a_stock_member_skin(self):
        nodes = [_node("Root")] + [_node(f"J{i}", 0) for i in range(117)] + [_node("StageSkin0")]
        row = {**_blend([[0, 115, 0, 0]] * 3, [[.5, .5, 0, 0]] * 3, bones=list(range(1, 117))), "node": 118}
        self.assertEqual(stage_scene_skin.MAX_BONES, 116)
        self.assertEqual(len(_skin(row, nodes)[1]), 116)
        with self.assertRaisesRegex(ValueError, "invalid bone bindings"):
            _skin({**row, "bones": list(range(1, 118)), "bindPoses": [IDENTITY_BIND] * 117}, nodes)


class PrepareStageSkinnedDrawsTest(unittest.TestCase):
    """prepare_stage with stand-ins: the skinned pass runs only with the option, after the rigid stage and before
    the render-state and draw-order passes, on the editor and the standalone stage."""

    def run_prepare(self, *, standalone=False, **options):
        stage = {"sha256": "0" * 64, "hierarchy": {"nodes": [_node("Root")], "materials": []}, "textures": [],
                 "sourceCues": [], "motionTakes": [], "materialTakes": [], "sourceMaterialEmission": {}}
        self.loads, self.skins, self.events = [], [], []
        with TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder)
            (root / "common").mkdir()
            for name in ("common/character_params.bin", "stage.btlb", "stock.unity3d", "skin.unity3d"):
                (root / name).write_bytes(name.encode())

            def stub(owner, name, value=None, **kwargs):
                return stack.enter_context(patch.object(owner, name, MagicMock(return_value=value, **kwargs)))

            def load(pac, **kwargs):
                self.loads.append(kwargs)
                return {**stage, **({"skinnedDraws": [_row()]} if kwargs.get("skinned_draws") else {})}

            def replace(stock, stage, **kwargs):
                self.events.append("replace")
                return b"UnityFS\0stage", {"draws": 1, "vertices": 3, "triangles": 1, "neutralLightmap": 1}

            def skin(data, source, template, *, neutral_lightmap):
                self.events.append("skin")
                self.skins.append((data, source["skinnedDraws"], template, neutral_lightmap))
                return data + b"+skin", {"skinnedDraws": [{"path": "StageSkin0"}]}

            def standalone_stage(*args, **kwargs):
                self.events.append(("standalone", sorted(kwargs), args[4].get("skinnedDraws")))

            stub(sifac_stage_source, "load_native", side_effect=load)
            stub(sifac_stage_source, "_read_pac", (b"", None))
            stub(sifac_stage_source, "decoder_modules", [None])
            stub(sifac_stage_source, "_arc", {"data.pac": b"", "gimmick_data.gmk": b"gmk", "laser_data.lsb": b"lsb"})
            stub(sifac_stage_source, "read_motion_entries", [])  # CLIP_LOOKUP_DEFAULT_RULE
            stub(sifac_stage_program, "score_clock", (3750, []))
            stub(sifac_stage_program, "compile_cues", [])
            stub(sifac_stage_emission, "parse_image_color_palette", [])
            stub(sifac_stage_emission, "compile_program", {"events": [], "takes": {}})
            stub(sifac_native_stage, "build_motion_curves", [])
            stub(sifac_stage_material_motion, "compile_native_material_curves", [])
            stub(sifac_native_laser, "compile_schedule", {"fps": 60, "presets": {}, "emitters": []})
            stub(sifac_0540_stage, "_template", side_effect=lambda path, type_, name=None: (path.name, type_, name))
            stub(sifac_0540_stage, "replace_sifac_stage", side_effect=replace)
            stub(sifac_0540_stage, "describe_effects", {})
            stub(sifac_0540_stage, "check_stage_brightness", 0)  # the stand-in timeline bytes are no BTLB
            stub(sifac_0540_stage, "write_standalone_stage", side_effect=standalone_stage)
            stub(stage_scene_skin, "add_skinned_draws", side_effect=skin)
            if options.pop("template", False):
                options["skin_template"] = root / "skin.unity3d"
            return prepare_stage(root, root / "stock.unity3d", root / "stage-shader.unity3d",
                                 root / "stock-cube.unity3d", root / "laser-shader.unity3d",
                                 stage_pac=root / "st.pac", stage_timeline_path=root / "stage.btlb",
                                 score_path=root / "score.scd", duration=8., skip_empty_laser_rig=True,
                                 **({"standalone_output": root / "standalone"} if standalone else {}), **options)

    def test_default_loads_and_writes_the_rigid_stage_as_before(self):
        data, _, receipt = self.run_prepare()
        self.assertEqual((self.loads, self.events, data), ([{}], ["replace"], b"UnityFS\0stage"))
        self.assertNotIn("skinnedDraws", receipt)
        self.run_prepare(standalone=True)
        self.assertEqual(self.events, ["replace", ("standalone", ["blend", "order", "shafts"], None)])

    def test_the_option_needs_exactly_one_template(self):
        with self.assertRaisesRegex(ValueError, "exactly one Android skin template"):
            self.run_prepare(skinned_draws=True)
        with self.assertRaisesRegex(ValueError, "exactly one Android skin template"):
            self.run_prepare(template=True)

    def test_the_option_installs_the_skinned_draws_after_the_rigid_stage(self):
        data, _, receipt = self.run_prepare(skinned_draws=True, template=True)
        self.assertEqual((self.loads, self.events, data), ([{"skinned_draws": True}], ["replace", "skin"],
                                                           b"UnityFS\0stage+skin"))
        self.assertEqual(self.skins, [(b"UnityFS\0stage", [_row()], b"skin.unity3d", 1)])
        self.assertEqual((receipt["skinnedDraws"], receipt["draws"], receipt["vertices"]),
                         ([{"path": "StageSkin0"}], 1, 3))
        self.run_prepare(skinned_draws=True, template=True, standalone=True)
        self.assertEqual(self.events, ["replace", "skin", ("standalone", ["blend", "order", "shafts", "skin"],
                                                           [{"path": "StageSkin0"}])])

    def test_a_stage_without_skinned_draws_is_refused(self):
        def load(pac, **kwargs):
            return {"sha256": "0" * 64, "skinnedDraws": []}

        with patch.object(sifac_stage_source, "load_native", MagicMock(side_effect=load)), \
                TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "skin.unity3d").write_bytes(b"x")
            with self.assertRaisesRegex(ValueError, "no skinned multi-joint draw"):
                prepare_stage(root, root, root, root, root, stage_pac=root / "st.pac", skinned_draws=True,
                              skin_template=root / "skin.unity3d")


class StandaloneSkinnedDrawsTest(unittest.TestCase):
    def write(self, standalone_receipt):
        geometry = {"draws": 1, "vertices": 3, "triangles": 1}
        seen = []

        def skin(data, receipt):
            seen.append((data, receipt))
            return data + b"+skin", {"skinnedDraws": standalone_receipt}

        with TemporaryDirectory() as folder, \
                patch.object(stage_timeline_materials, "split_material_renderers", MagicMock(return_value=({}, {}))), \
                patch.object(sifac_0540_stage, "replace_sifac_stage",
                             MagicMock(return_value=(b"UnityFS", {**geometry, "neutralLightmap": 1}))):
            output = Path(folder) / "standalone"
            write_standalone_stage(output, b"", {"hierarchy": {}}, [], {**geometry, "skinnedDraws": [{"path": "A"}]},
                                   {}, skin=skin)
            written = (output / "stage.unity3d").read_bytes()
            descriptor = json.loads((output / "material-targets.json").read_text())
        return seen, written, descriptor

    def test_the_standalone_stage_gets_the_same_skinned_draws(self):
        seen, written, descriptor = self.write([{"path": "A"}])
        self.assertEqual(seen, [(b"UnityFS", {"draws": 1, "vertices": 3, "triangles": 1, "neutralLightmap": 1})])
        self.assertEqual((written, descriptor["stageSha256"]), (b"UnityFS+skin", sha256(b"UnityFS+skin").hexdigest()))
        self.assertEqual(descriptor["geometry"], {"draws": 1, "vertices": 3, "triangles": 1})
        with self.assertRaisesRegex(ValueError, "skinned draws diverged"):
            self.write([{"path": "B"}])


# --------------------------------------------------------------------------------------------------------------
# Stock Android stage + stock skin template (synthetic source draw)
# --------------------------------------------------------------------------------------------------------------

_STOCK = os.environ.get("ELICHIKA_TEST_STAGE_BLEND_STOCK")
_SKIN = os.environ.get("ELICHIKA_TEST_STAGE_SKIN_TEMPLATE")


def _unit(values):
    values = np.asarray(values, dtype=float)
    return values / np.linalg.norm(values)


RIGID_SKIN = [[(1, 1.)], [(1, 1.)], [(2, 1.)], [(2, 1.)]]
# Source (joint, weight) influences of six vertices: one to four joints, an equal pair (2, 3) and Root weighted.
BLENDED_SKIN = [[(1, 1.)], [(1, .25), (2, .75)], [(1, .2), (2, .3), (3, .5)], [(0, .1), (1, .2), (2, .3), (3, .4)],
                [(2, .5), (3, .5)], [(3, .6), (0, .4)]]


def synthetic_source(skin=RIGID_SKIN):
    """A noesis-like model: Root -> A -> B (and Root -> C unless rigid), a static panel and a flag-like draw
    (RIGID_SKIN: two vertices on A, two on B; BLENDED_SKIN: up to four weighted joints per vertex) with arbitrary
    affine MTXP matrices F_k (world_k(t) = W_k(t) F_k v_raw; Noesis bakes with P = W_A F_A)."""
    root = trs((2., 3., -4.), _unit((0, .3, 0, 1)), (1., 1., 1.))
    a = trs((1., 2., 3.), _unit((0, 0, .4, 1)), (1., 1., 1.))
    b = trs((0., 1.5, 0.), _unit((.2, .1, 0, 1)), (1., 1., 1.))
    c = trs((-1., .5, 2.), _unit((.1, -.3, .2, 1)), (1., 1., 1.))
    bones = [NS(index=0, parent_index=-1, name="Root", local_matrix=NS(m=root.T)),
             NS(index=1, parent_index=0, name="A", local_matrix=NS(m=a.T)),
             NS(index=2, parent_index=1, name="B", local_matrix=NS(m=b.T)),
             NS(index=3, parent_index=0, name="C", local_matrix=NS(m=c.T))][:3 + (skin is not RIGID_SKIN)]
    worlds = {0: root, 1: root @ a, 2: root @ a @ b, 3: root @ c}
    files = {}
    for joint, seed in ((1, 3), (2, 4), (3, 5), (0, 6)):
        rng = np.random.default_rng(seed)
        files[joint] = trs(rng.normal(size=3), _unit(rng.normal(size=4)), (1.2, .9, 1.1))
    raw = np.asarray([[.1, .2, .3], [1., .2, -.4], [.3, 1.1, .2], [-.5, .4, .9], [.7, -.3, .5], [-.2, .9, -.6]])
    raw = raw[:len(skin)]
    pre = worlds[1] @ files[1]
    count = len(raw)
    flag = NS(positions=raw @ pre[:3, :3].T + pre[:3, 3], triangles=[(0, 1, 2), (1, 3, 2), (2, 3, 4), (3, 5, 4)][
              :count - 2], skin=skin, material_name="flag_mt", normals=[(0., 1., 0.)] * count,
              tangents=[], binormals=[], colors=[(255, 255, 255, 255)] * count,
              uvs=[(0, 0), (1, 0), (0, 1), (1, 1), (.5, 0), (0, .5)][:count], uvs2=[], bind_transform=NS(m=pre.T))
    panel = NS(positions=[(0., 0., 0.), (1., 0., 0.), (0., 1., 0.)], triangles=[(0, 1, 2)], skin=[],
               material_name="panel_mt", normals=[], tangents=[], binormals=[], colors=[], uvs=[], uvs2=[])
    model = NS(bones=bones, submeshes=[panel, flag],
               materials=[NS(name=name, diffuse_tex="", ambient=(1., 1., 1., 1.)) for name in ("panel_mt", "flag_mt")])
    weighted = {joint for row in skin for joint, _ in row}
    # The ModTools palette entry: the draw, {joint: MTXP}, the BML MESH weight count and the vertices with
    # decoded weights the engine does not read.
    palettes = {id(flag): (flag, {joint: NS(m=files[joint].T) for joint in weighted}, 4, 0)}
    stage = sifac_native_stage.build_hierarchy(model, {}, skinned_draws=True, bind_palettes=palettes)
    return stage, raw, worlds, files


@unittest.skipUnless(_STOCK and _SKIN, "Set ELICHIKA_TEST_STAGE_BLEND_STOCK (the Android stage.unity3d) and "
                     "ELICHIKA_TEST_STAGE_SKIN_TEMPLATE (an Android bundle with a SkinnedMeshRenderer).")
class StockSkinnedDrawTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from stage_scene_hierarchy import replace_hierarchy

        cls.stage, cls.raw_vertices, cls.worlds, cls.files = synthetic_source()
        cls.template = Path(_SKIN).read_bytes()
        image = Image.new("RGBA", (1, 1), (255, 255, 255, 255))
        cls.rigid, cls.receipt = replace_hierarchy((Path(_STOCK) / "stage.unity3d").read_bytes(),
                                                   cls.stage["hierarchy"], [image], neutral_lightmap=True)
        cls.written, cls.skin_receipt = add_skinned_draws(cls.rigid, cls.stage, cls.template,
                                                          neutral_lightmap=cls.receipt["neutralLightmap"])

    def test_receipt_and_renderer_binding(self):
        self.assertEqual(self.skin_receipt, {"skinnedDraws": [
            {"path": "StageSkin0", "material": "flag_mt", "vertices": 4, "triangles": 2,
             "bones": ["Root/A", "Root/A/B"],
             "lightmapIndex": self.receipt["neutralLightmap"], "verticesPerBone": [2, 2], "maxInfluences": 1}]})
        self.assertEqual((self.receipt["draws"], self.receipt["vertices"]), (1, 3))  # rigid counts stay rigid-only
        skin = read_skin(self.written)
        self.assertEqual((skin.root, skin.game.m_Name, skin.game.m_IsActive), ("StageSkin0", "StageSkin0", True))
        draw = skin.renderer
        self.assertEqual((draw["m_Enabled"], draw["m_UpdateWhenOffscreen"], draw["m_LightmapIndex"],
                          draw["m_LightmapTilingOffset"]),
                         (1, True, self.receipt["neutralLightmap"], {"x": 1., "y": 1., "z": 0., "w": 0.}))
        material = UnityPy.load(self.written)
        names = {obj.path_id: obj.read_typetree()["m_Name"] for obj in material.objects if obj.type.name == "Material"}
        self.assertEqual(names[draw["m_Materials"][0]["m_PathID"]], "flag_mt")

    def test_only_the_carrier_changes_and_two_objects_are_added(self):
        def objects(raw):
            return {(obj.assets_file.name, obj.path_id): (obj.type.name, sha256(obj.get_raw_data()).digest())
                    for obj in UnityPy.load(raw).objects}

        before, after = objects(self.rigid), objects(self.written)
        changed = sorted(before[key][0] for key in before if before[key] != after.get(key))
        added = sorted(after[key][0] for key in after.keys() - before.keys())
        self.assertEqual((changed, added), (["GameObject"], ["Mesh", "SkinnedMeshRenderer"]))

    def test_cpu_skin_equals_the_engine_formula_at_rest_and_in_motion(self):
        skin = read_skin(self.written)
        names = {"Root": 0, "Root/A": 1, "Root/A/B": 2}
        bend = trs((.1, -.2, .3), _unit((.3, -.2, .1, 1.)), (1., 1., 1.))
        for moved in (False, True):
            def local(path, prop):
                value = skin.rest[path][prop]
                if moved and path == "Root/A":
                    unity = trs(*(skin.rest[path][key] for key in ("translation", "rotation", "scale"))) @ bend
                    return sifac_stage_geometry._trs(unity)[prop]
                return value

            worlds = unity_worlds(names, local)
            source = {index: AXIS @ worlds[path] @ AXIS for path, index in names.items()}
            expected = np.asarray([(source[joint] @ self.files[joint] @ np.append(vertex, 1.))[:3]
                                   for vertex, joint in zip(self.raw_vertices, (1, 1, 2, 2))]) * [1, 1, -1]
            self.assertLess(np.abs(cpu_skin(skin, worlds) - expected).max(), 1e-5, moved)

    def test_a_rigid_row_writes_the_full_weight_bone_stream_as_before(self):
        skin = read_skin(self.written)
        np.testing.assert_array_equal(skin.joints, [0, 0, 1, 1])
        self.assertEqual(skin.stream, b"".join(pack("<4f4I", 1, 0, 0, 0, joint, 0, 0, 0) for joint in (0, 0, 1, 1)))

    def test_refusals(self):
        with self.assertRaisesRegex(ValueError, "Android skin template"):
            add_skinned_draws(self.rigid, self.stage, (Path(_STOCK) / "stage.unity3d").read_bytes())
        nodes = self.stage["hierarchy"]["nodes"]
        moved = {**self.stage, "hierarchy": {**self.stage["hierarchy"],
                                             "nodes": nodes[:-1] + [{**nodes[-1], "name": "Elsewhere"}]}}
        with self.assertRaisesRegex(ValueError, "not in the written rig"):
            add_skinned_draws(self.rigid, moved, self.template)
        with self.assertRaisesRegex(ValueError, "Transform-only node"):
            add_skinned_draws(self.written, self.stage, self.template)


def strongest_first(joints, weights):
    """The expected written lanes of a row: each vertex's weighted (joint, float32 weight) pairs, larger weight
    first, then the lower joint, padded with (0, 0)."""
    lanes = []
    for row_joints, row_weights in zip(joints, weights):
        pairs = sorted(((-np.float32(weight), joint) for joint, weight in zip(row_joints, row_weights) if weight > 0))
        lanes.append([(joint, -weight) for weight, joint in pairs] + [(0, np.float32(0))] * (4 - len(pairs)))
    lanes = np.asarray(lanes, dtype=object)
    return lanes[:, :, 0].astype(np.uint32), lanes[:, :, 1].astype(np.float32)


def bone_stream(joints, weights):
    return b"".join(pack("<4f4I", *map(float, lane_weights), *map(int, lane_joints))
                    for lane_joints, lane_weights in zip(joints, weights))


def bent_worlds(skin, paths, seed, extent):
    """Unity worlds of ``paths`` with every one of them bent by its own small rotation and translation."""
    rng = np.random.default_rng(seed)
    bends = {path: trs(rng.normal(size=3) * .05 * extent, _unit(np.append(rng.normal(size=3) * .1, 1.)),
                       (1., 1., 1.)) for path in paths}

    def local(path, prop):
        if path not in bends:
            return skin.rest[path][prop]
        unity = trs(*(skin.rest[path][key] for key in ("translation", "rotation", "scale"))) @ bends[path]
        return sifac_stage_geometry._trs(unity)[prop]

    return unity_worlds(paths, local)


def rest_worlds(skin, paths):
    return unity_worlds(paths, lambda path, prop: skin.rest[path][prop])


@unittest.skipUnless(_STOCK and _SKIN, "Set ELICHIKA_TEST_STAGE_BLEND_STOCK (the Android stage.unity3d) and "
                     "ELICHIKA_TEST_STAGE_SKIN_TEMPLATE (an Android bundle with a SkinnedMeshRenderer).")
class StockBlendedDrawTest(unittest.TestCase):
    """The synthetic flag with one to four weighted joints per vertex (BLENDED_SKIN) through the stock pass."""

    @classmethod
    def setUpClass(cls):
        from stage_scene_hierarchy import replace_hierarchy

        cls.stage, cls.raw_vertices, cls.worlds, cls.files = synthetic_source(BLENDED_SKIN)
        image = Image.new("RGBA", (1, 1), (255, 255, 255, 255))
        cls.rigid, cls.receipt = replace_hierarchy((Path(_STOCK) / "stage.unity3d").read_bytes(),
                                                   cls.stage["hierarchy"], [image], neutral_lightmap=True)
        cls.written, cls.skin_receipt = add_skinned_draws(cls.rigid, cls.stage, Path(_SKIN).read_bytes(),
                                                          neutral_lightmap=cls.receipt["neutralLightmap"])
        cls.skin, = read_skins(cls.written).values()

    def test_a_port_reduction_is_disclosed_on_its_draw_and_writes_the_same_bytes(self):
        record = {"draw": "flag", "carrier": "StageSkin0", "material": "flag_mt", "weightCount": 5,
                  "reducedVertices": 1, "maxDroppedWeight": .05}
        template = Path(_SKIN).read_bytes()
        written, receipt = add_skinned_draws(self.rigid, {**self.stage, "skinWeightReductions": [record]}, template,
                                             neutral_lightmap=self.receipt["neutralLightmap"])
        self.assertEqual(written, self.written)
        expected = {key: value for key, value in record.items() if key != "carrier"}
        self.assertEqual(receipt, {"skinnedDraws": [{**self.skin_receipt["skinnedDraws"][0],
                                                     "skinWeightReduction": expected}]})
        with self.assertRaisesRegex(ValueError, "another material"):
            add_skinned_draws(self.rigid, {**self.stage, "skinWeightReductions": [{**record, "material": "panel_mt"}]},
                              template, neutral_lightmap=self.receipt["neutralLightmap"])

    def test_receipt_counts_every_weighted_vertex_of_a_bone(self):
        self.assertEqual(self.skin_receipt, {"skinnedDraws": [
            {"path": "StageSkin0", "material": "flag_mt", "vertices": 6, "triangles": 4,
             "bones": ["Root", "Root/A", "Root/C", "Root/A/B"], "lightmapIndex": self.receipt["neutralLightmap"],
             "verticesPerBone": [2, 4, 4, 4], "maxInfluences": 4}]})

    def test_lanes_are_written_strongest_first_with_the_authored_binds(self):
        # Bone lanes in hierarchy order: Root 0, A 1, C 2, B 3. The equal B/C pair keeps the lower lane first.
        joints = [[1, 0, 0, 0], [3, 1, 0, 0], [2, 3, 1, 0], [2, 3, 1, 0], [2, 3, 0, 0], [2, 0, 0, 0]]
        weights = np.float32([[1, 0, 0, 0], [.75, .25, 0, 0], [.5, .3, .2, 0], [.4, .3, .2, .1], [.5, .5, 0, 0],
                              [.6, .4, 0, 0]])
        np.testing.assert_array_equal(self.skin.joints, joints)
        np.testing.assert_array_equal(self.skin.weights, weights)
        self.assertEqual(self.skin.stream, bone_stream(joints, weights))
        row, = self.stage["skinnedDraws"]
        self.assertTrue(np.allclose(self.skin.binds, [bind_matrix(bind) for bind in row["bindPoses"]],
                                    rtol=1e-6, atol=1e-6))

    def test_cpu_skin_equals_the_engine_formula_at_rest_and_in_motion(self):
        names = {"Root": 0, "Root/A": 1, "Root/A/B": 2, "Root/C": 3}
        for moved in (False, True):
            worlds = bent_worlds(self.skin, names, 7, 1.) if moved else rest_worlds(self.skin, names)
            source = {index: AXIS @ worlds[path] @ AXIS for path, index in names.items()}
            expected = np.asarray([sum(weight * (source[joint] @ self.files[joint] @ np.append(vertex, 1.))[:3]
                                       for joint, weight in influences)
                                   for vertex, influences in zip(self.raw_vertices, BLENDED_SKIN)]) * [1, 1, -1]
            self.assertLess(np.abs(cpu_skin(self.skin, worlds) - expected).max(), 1e-5, moved)


# --------------------------------------------------------------------------------------------------------------
# Original blended stage flags: st014 (two joints per vertex) and st003 (seagull, four after the port reduction)
# --------------------------------------------------------------------------------------------------------------

_STAGE_PACS = os.environ.get("SIFAC_TEST_STAGE_PAC_DIR")
# stage: [(carrier, material, vertices, bones, vertices by weighted-joint count)] of its skinned draws
BLENDED_STAGES = {"st014": [("StageSkin0", "flags_mt", 479, 8, [0, 446, 33]),
                            ("StageSkin1", "flags_mt", 479, 8, [0, 446, 33])],
                  "st003": [("StageSkin0", "kamome_mt", 2880, 90, [0, 212, 648, 1644, 376])]}


@unittest.skipUnless(_STAGE_PACS and _STOCK and _SKIN and os.environ.get("SIFAC_TOOLS_DIR"),
                     "Set SIFAC_TEST_STAGE_PAC_DIR (the SIFAC stage PACs), ELICHIKA_TEST_STAGE_BLEND_STOCK, "
                     "ELICHIKA_TEST_STAGE_SKIN_TEMPLATE and SIFAC_TOOLS_DIR.")
class BlendedStageSkinTest(unittest.TestCase):
    """The st014 flags and the st003 seagull (load_native(skinned_draws=True)) through replace_hierarchy and
    add_skinned_draws: the written meshes keep each row's bones, binds and weighted joints (strongest first), and
    their CPU skin is the linear blend of the row at rest and with every bone of the draw moved.

    The rigid stage gets 1x1 stand-in textures to keep this test fast: the skinned pass reads no texture.
    test_stage_texture_limits.LargeStageTextureTest builds these stages with their original textures."""

    @classmethod
    def setUpClass(cls):
        from stage_scene_hierarchy import replace_hierarchy

        stock, template = (Path(_STOCK) / "stage.unity3d").read_bytes(), Path(_SKIN).read_bytes()
        image = Image.new("RGBA", (1, 1), (255, 255, 255, 255))
        cls.built = {}
        for name in BLENDED_STAGES:
            stage = sifac_stage_source.load_native(Path(_STAGE_PACS) / f"{name}.pac", skinned_draws=True)
            rigid, receipt = replace_hierarchy(stock, stage["hierarchy"], [image] * len(stage["textures"]),
                                               neutral_lightmap=True)
            written, skin_receipt = add_skinned_draws(rigid, stage, template,
                                                      neutral_lightmap=receipt["neutralLightmap"])
            cls.built[name] = NS(stage=stage, receipt=receipt, skin_receipt=skin_receipt, skins=read_skins(written),
                                 paths=stage_scene_skin._node_paths(stage["hierarchy"]["nodes"]))

    def draws(self):
        for name, expected in BLENDED_STAGES.items():
            built = self.built[name]
            rows = built.stage["skinnedDraws"]
            self.assertEqual(len(rows), len(expected), name)
            for row, receipt, draw in zip(rows, built.skin_receipt["skinnedDraws"], expected):
                yield name, built, row, receipt, draw, built.skins[draw[0]]

    def test_the_seagull_is_the_port_reduction_and_the_flags_are_authored(self):
        self.assertNotIn("skinWeightReductions", self.built["st014"].stage)
        reduction, = self.built["st003"].stage["skinWeightReductions"]
        self.assertEqual((reduction["material"], reduction["maxSourceInfluences"], reduction["reducedVertices"]),
                         ("kamome_mt", 5, 339))

    def test_receipt_counts_every_weighted_vertex_of_a_bone(self):
        for name, built, row, receipt, (carrier, material, vertices, bones, histogram), _ in self.draws():
            per_bone = [sum(any(joint == bone and weight > 0 for joint, weight in zip(joints, weights))
                            for joints, weights in zip(row["joints"], row["weights"])) for bone in range(bones)]
            # The port reduction of the seagull stays disclosed on its installed draw (ModTools record, no carrier).
            reduction = {key: value for record in built.stage.get("skinWeightReductions", ())
                         if record["carrier"] == carrier for key, value in record.items() if key != "carrier"}
            self.assertEqual(bool(reduction), name == "st003", name)
            self.assertEqual(receipt, {"path": carrier, "material": material, "vertices": vertices,
                                       "triangles": len(row["submesh"]["triangles"]),
                                       "bones": [built.paths[bone] for bone in row["bones"]],
                                       "lightmapIndex": built.receipt["neutralLightmap"],
                                       "verticesPerBone": per_bone, "maxInfluences": len(histogram) - 1,
                                       **({"skinWeightReduction": reduction} if reduction else {})}, name)

    def test_written_mesh_round_trips_joints_weights_and_binds(self):
        for name, built, row, _, (carrier, _, vertices, bones, histogram), skin in self.draws():
            self.assertEqual((skin.root, skin.game.m_IsActive, len(skin.vertices)), (carrier, True, vertices), name)
            self.assertEqual(skin.bones, [built.paths[bone] for bone in row["bones"]], name)
            self.assertEqual(len(skin.binds), bones)
            self.assertTrue(np.allclose(skin.binds, [bind_matrix(bind) for bind in row["bindPoses"]],
                                        rtol=1e-6, atol=1e-6), name)
            self.assertTrue(np.allclose(skin.vertices, row["submesh"]["positions"], rtol=1e-6, atol=1e-5), name)
            joints, weights = strongest_first(row["joints"], row["weights"])
            np.testing.assert_array_equal(skin.joints, joints, name)
            np.testing.assert_array_equal(skin.weights, weights, name)
            self.assertEqual(skin.stream, bone_stream(joints, weights), name)
            self.assertEqual(np.bincount((skin.weights > 0).sum(axis=1)).tolist(), histogram, name)

    def test_cpu_skin_equals_the_linear_blend_formula_at_rest_and_in_motion(self):
        for index, (name, built, row, _, draw, skin) in enumerate(self.draws()):
            positions = np.column_stack((np.asarray(row["submesh"]["positions"]), np.ones(len(skin.vertices))))
            extent = float(np.ptp(positions[:, :3], axis=0).max())
            binds = [bind_matrix(bind) for bind in row["bindPoses"]]
            for moved in (False, True):
                worlds = (bent_worlds(skin, skin.bones, index, extent) if moved
                          else rest_worlds(skin, skin.bones))
                matrices = [worlds[path] @ bind for path, bind in zip(skin.bones, binds)]
                # The row as ModTools gives it (float64, authored lane order): sum_k w_k * W_k * B_k * v.
                expected = np.asarray([sum(weight * (matrices[joint] @ vertex)[:3]
                                           for joint, weight in zip(joints, weights) if weight > 0)
                                       for vertex, joints, weights in zip(positions, row["joints"], row["weights"])])
                delta = np.abs(cpu_skin(skin, worlds) - expected).max() / max(1., np.abs(expected).max())
                self.assertLess(delta, 2e-6, (name, draw[0], moved))


# --------------------------------------------------------------------------------------------------------------
# st011 x 0510 (PLAN A1 test)
# --------------------------------------------------------------------------------------------------------------

_ST011 = os.environ.get("ELICHIKA_TEST_ST011_INPUTS")
FLAG_TAKES = ("flagmove_max", "flagmove_min")


@unittest.skipUnless(_ST011 and _STOCK and _SKIN, "Set ELICHIKA_TEST_ST011_INPUTS (st011.pac, the 0510 btlb/scd, "
                     "character_params.bin), ELICHIKA_TEST_STAGE_BLEND_STOCK, ELICHIKA_TEST_STAGE_SKIN_TEMPLATE "
                     "and SIFAC_TOOLS_DIR.")
class St011FlagSkinTest(unittest.TestCase):
    """The st011 BML flag through prepare_stage (R18 take and material options): CPU-skin the Unity data at rest and
    on every source frame of flagmove_max and flagmove_min against the ModTools source skinning."""

    @classmethod
    def setUpClass(cls):
        inputs, stock = Path(_ST011), Path(_STOCK)
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "common").mkdir()
            (root / "common/character_params.bin").write_bytes((inputs / "character_params.bin").read_bytes())
            cls.data, cls.motion, cls.receipt = prepare_stage(
                root, stock / "stage.unity3d", stock / "stage-shader.unity3d", stock / "stage-cube.unity3d",
                stock / "laser-shader.unity3d", standalone_output=root / "standalone", stage_pac=inputs / "st011.pac",
                stage_timeline_path=inputs / "scene_stage_0510_00.btlb",
                score_path=inputs / "score_0510_00_daring_ch1.scd", duration=97.5, controller_palette=(6, 6),
                skip_empty_laser_rig=True, source_render_states=True, source_draw_order=True,
                byte_quantized_ramps=True, time_varying_takes=True, l0_lane_ends=True, loop2="finish_cycle_hold",
                material_lane_ends=True, skinned_draws=True, skin_template=Path(_SKIN))
            cls.standalone = (root / "standalone/stage.unity3d").read_bytes()
            cls.targets = json.loads((root / "standalone/material-targets.json").read_text())
        raw, _ = sifac_stage_source._read_pac(inputs / "st011.pac", None)
        native, bmarc, *_ = sifac_stage_source.decoder_modules()
        cls.model = sifac_stage_source._stage_model(sifac_stage_source._arc(raw, native), native, bmarc)
        loaded = sifac_stage_source.load_native(inputs / "st011.pac", skinned_draws=True)
        cls.takes = {take.name: take for take in loaded["motionTakes"] if take.name in FLAG_TAKES}
        cls.results = {}

    # -- the ModTools source skinning (sifac_stage_geometry glTF preview: world = parent @ local, inverse binds =
    #    inverse(rest world), node TRS replaced by the LINEAR / slerp track samples), in the source basis ----------

    def source(self):
        bones = {bone.index: bone for bone in self.model.bones}
        flag, = [mesh for mesh in self.model.submeshes if mesh.material_name == "flag_mt"]
        joints = []
        for influences in flag.skin:
            positive = [joint for joint, weight in influences if weight > 0]
            self.assertEqual(len(positive), 1)
            joints.append(positive[0])
        rest_local = {index: sifac_stage_geometry._matrix(bone.local_matrix) for index, bone in bones.items()}
        return bones, flag, np.asarray(joints), rest_local

    @staticmethod
    def source_worlds(bones, locals_):
        worlds = {}

        def world(index):
            if index not in worlds:
                parent = bones[index].parent_index
                worlds[index] = locals_[index] if parent == -1 else world(parent) @ locals_[index]
            return worlds[index]

        return {index: world(index) for index in bones}

    @staticmethod
    def samples(take, unity):
        """{(bone, prop): (frames + 1, width)} every source frame 0..end of the take, as ``source_pose`` samples
        them (linear; slerp for rotations), in the source basis or converted to the Unity basis."""
        frames = np.arange(take.end_frame + 1, dtype=float)
        result = {}
        for track in take.tracks:
            for prop in ("translation", "rotation", "scale"):
                keys = getattr(track, prop)
                if not keys:
                    continue
                sign = BASIS[prop] if unity else (1,) * len(BASIS[prop])
                values = np.asarray([[axis * s for axis, s in zip(value, sign)] for _, value in keys], dtype=float)
                if prop == "rotation":
                    values = actor_motion._continuous(values / np.linalg.norm(values, axis=1, keepdims=True))
                times = np.asarray([frame for frame, _ in keys], dtype=float)
                result[track.bone_name, prop] = np.asarray(actor_motion._sample((times, values), frames,
                                                                                angular=prop == "rotation"))
        return result

    def evaluate(self, raw):
        """max |Unity - source| (stage units) and the Bone006 rows, per take, for one written stage bundle."""
        skin = read_skin(raw)
        bones, flag, joints, rest_local = self.source()
        path_of = {path.rsplit("/", 1)[-1]: path for path in skin.rest}
        index_of = {bone.name: index for index, bone in bones.items()}
        compiled = {(curve["path"], PROPERTIES[curve["property"].split(".")[0]], "xyzw".index(curve["property"][-1]))
                    for curve in self.motion["curves"]}
        positions = np.asarray([tuple(vertex) for vertex in flag.positions], dtype=float)
        rest_worlds = self.source_worlds(bones, rest_local)
        inverse = {index: np.linalg.inv(world) for index, world in rest_worlds.items()}
        static = joints == index_of["Bone006"]

        homogeneous = np.column_stack((positions, np.ones(len(positions))))

        def source_skin(worlds):
            matrices = {joint: worlds[joint] @ inverse[joint] for joint in set(joints.tolist())}
            chosen = np.asarray([matrices[joint] for joint in joints.tolist()])
            return np.einsum("vij,vj->vi", chosen[:, :3, :], homogeneous) * [1, 1, -1]

        def unity_rest(path, prop):
            return [f32(value) for value in skin.rest[path][prop]]

        rest_unity = cpu_skin(skin, unity_worlds(skin.bones, unity_rest))
        rest_source = source_skin(rest_worlds)
        result = {"rest": float(np.abs(rest_unity - rest_source).max())}
        for name in FLAG_TAKES:
            take = self.takes[name]
            unity_samples, source_samples = self.samples(take, True), self.samples(take, False)
            rest_trs = {index: sifac_stage_geometry._trs(local) for index, local in rest_local.items()}
            worst, static_moves, source_static = 0., 0, 0.
            for frame in range(take.end_frame + 1):
                def unity_local(path, prop):
                    value = unity_rest(path, prop)
                    sampled = unity_samples.get((path.rsplit("/", 1)[-1], prop))
                    if sampled is not None:
                        value = [f32(sampled[frame][axis]) if (path, prop, axis) in compiled else value[axis]
                                 for axis in range(len(value))]
                    return value  # trs() normalizes the quaternion, as Unity does

                locals_ = dict(rest_local)
                for bone in {bone for bone, _ in source_samples}:
                    index = index_of[bone]
                    parts = [source_samples[bone, prop][frame] if (bone, prop) in source_samples
                             else rest_trs[index][prop] for prop in ("translation", "rotation", "scale")]
                    locals_[index] = trs(*parts)
                unity = cpu_skin(skin, unity_worlds(skin.bones, unity_local))
                source = source_skin(self.source_worlds(bones, locals_))
                worst = max(worst, float(np.abs(unity - source).max()))
                static_moves += not np.array_equal(unity[static], rest_unity[static])
                source_static = max(source_static, float(np.abs(source[static] - rest_source[static]).max()))
            result[name] = {"frames": take.end_frame + 1, "maxDelta": worst, "bone006FramesMoved": static_moves,
                            "bone006SourceMaxMove": source_static}
        result["bone006Vertices"] = int(static.sum())
        result["paths"] = {name: path_of[name] for name in ("Bone006", "st011_grandcastle_mesh", "bml_axisNode")}
        return result

    def test_flag_is_one_skinned_draw_on_the_editor_and_standalone_stage(self):
        expected = [{"path": "StageSkin0", "material": "flag_mt", "vertices": 350, "triangles": 448,
                     "bones": [f"bml_axisNode/st011_grandcastle_mesh/{chain}" for chain in (
                         "Bone001", "Bone006", "Bone008", "Bone001/Bone002", "Bone008/Bone009",
                         "Bone001/Bone002/Bone003", "Bone008/Bone009/Bone010", "Bone001/Bone002/Bone003/Bone004",
                         "Bone008/Bone009/Bone010/Bone011")],
                     "lightmapIndex": self.receipt["neutralLightmap"],
                     "verticesPerBone": [5, 310, 5, 5, 5, 5, 5, 5, 5], "maxInfluences": 1}]
        self.assertEqual(self.receipt["skinnedDraws"], expected)
        # The rigid inventory excludes the flag (85 of the 86 source draws), on both stages.
        self.assertEqual((self.receipt["draws"], self.receipt["vertices"], self.receipt["triangles"]),
                         (85, 58703 - 350, 45360 - 448))
        self.assertEqual(self.targets["geometry"], {"draws": 85, "vertices": 58353, "triangles": 44912})
        for raw in (self.data, self.standalone):
            skin = read_skin(raw)
            self.assertEqual((skin.root, len(skin.vertices), skin.bones), ("StageSkin0", 350, expected[0]["bones"]))

    def test_cpu_skin_matches_the_source_skinning_on_every_flag_frame(self):
        for label, raw in (("editor", self.data), ("standalone", self.standalone)):
            result = self.evaluate(raw)
            print(f"\n  A1 {label}: " + json.dumps(result), flush=True)
            self.assertLessEqual(result["rest"], 1e-4)
            for name in FLAG_TAKES:
                self.assertEqual(result[name]["frames"], {"flagmove_max": 601, "flagmove_min": 751}[name])
                self.assertLessEqual(result[name]["maxDelta"], 1e-4, (label, name))
                self.assertEqual(result[name]["bone006FramesMoved"], 0, (label, name))  # bit-identical
                self.assertLessEqual(result[name]["bone006SourceMaxMove"], 1e-5, (label, name))
            self.assertEqual(result["bone006Vertices"], 310)

    def test_the_compiled_takes_move_the_banner_rows_and_never_bone006_or_its_ancestors(self):
        targeted = {curve["path"].rsplit("/", 1)[-1] for curve in self.motion["curves"]}
        rotated = {curve["path"].rsplit("/", 1)[-1] for curve in self.motion["curves"]
                   if curve["property"].startswith("localRotation")}
        self.assertTrue({f"Bone{index:03d}" for index in (1, 2, 3, 4, 8, 9, 10, 11)} <= rotated)
        self.assertFalse(targeted & {"Bone006", "st011_grandcastle_mesh", "bml_axisNode", "StageSkin0"})
        # The source agrees: every flag-take track on Bone006's chain is one constant at the BML rest.
        bones, _, _, rest_local = self.source()
        index_of = {bone.name: index for index, bone in bones.items()}
        for take in self.takes.values():
            for track in take.tracks:
                if track.bone_name not in ("Bone006", "st011_grandcastle_mesh", "bml_axisNode"):
                    continue
                rest = sifac_stage_geometry._trs(rest_local[index_of[track.bone_name]])
                for prop in ("translation", "rotation", "scale"):
                    values = {tuple(value) for _, value in getattr(track, prop)}
                    self.assertLessEqual(len(values), 1)
                    for value in values:
                        value, expected = np.asarray(value), np.asarray(rest[prop])
                        delta = np.abs(value - expected).max()
                        if prop == "rotation":  # q and -q are one rotation
                            delta = min(delta, np.abs(value + expected).max())
                        self.assertLess(delta, 1e-5, (track.bone_name, prop))


if __name__ == "__main__":
    unittest.main()
