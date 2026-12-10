"""Check that removing an inherited overlay leaves the real stage animator bound."""

from copy import deepcopy
from types import SimpleNamespace
import unittest

import patch_sifac_0540_post as post


class NativeObject:
    def __init__(self, name, native_class, **fields):
        self.type = SimpleNamespace(name="MonoBehaviour")
        self.tree = {"m_Name": name, **fields}
        self.script = SimpleNamespace(m_ClassName=native_class)

    def read(self):
        return SimpleNamespace(m_Script=SimpleNamespace(read=lambda: self.script))

    def read_typetree(self, *, check_read):
        return deepcopy(self.tree)

    def save_typetree(self, tree):
        self.tree = deepcopy(tree)


def donor():
    pointer = post._pointer
    control_track = 8837974936061373945
    control_group = -7610355299994275708
    return {
        post._EXPERT_GROUP: NativeObject("Expert", "GroupTrack", m_Parent=pointer(post._STAGE_EFFECT_GROUP),
                                         m_Children=[pointer(control_group), pointer(post._OVERLAY_GROUP)]),
        post._OVERLAY_GROUP: NativeObject("OverlayEffect", "GroupTrack", m_Parent=pointer(post._EXPERT_GROUP),
                                          m_Children=[pointer(post._OVERLAY_TRACK)], m_Clips=[]),
        post._OVERLAY_TRACK: NativeObject("Effect_root", "AnimationTrack", m_Parent=pointer(post._OVERLAY_GROUP),
                                          m_Children=[], m_Muted=False,
                                          m_Clips=[{"m_Asset": pointer(post._OVERLAY_PLAYABLE)}]),
        post._OVERLAY_PLAYABLE: NativeObject("AnimationPlayableAsset(Clone)", "AnimationPlayableAsset",
                                             m_Clip=pointer(post._OVERLAY_CLIP)),
        post._OVERLAY_CLIP: SimpleNamespace(type=SimpleNamespace(name="AnimationClip"),
                                            peek_name=lambda: "ac_ove_so2035_01"),
        post._BINDING_INFO: NativeObject("so2035_expert.bindings", "TimelineAssetBindingInfo", bindingInfos=[
            {"playableAssetPath": post._OVERLAY_TRACK_PATH, "bindObjectPath": f"{post._OVERLAY_ROOT_PATH}/Effect_root"},
            {"playableAssetPath": "/StageEffect/Expert/Control/fx_stg_so2035_02_root",
             "bindObjectPath": "/EntryPoint/Live/Stages/MainStage/Model/ElichikaStageRig"},
        ]),
        control_group: NativeObject("Control", "GroupTrack", m_Children=[pointer(control_track)]),
        control_track: NativeObject("fx_stg_so2035_02_root", "AnimationTrack", m_Muted=False),
    }


class DonorOverlayTests(unittest.TestCase):
    def test_detaches_only_the_overlay_group_and_retries_cleanly(self):
        objects = donor()
        before = {key: deepcopy(obj.tree) for key, obj in objects.items() if hasattr(obj, "tree")}
        self.assertTrue(post.remove_donor_overlay_track(objects))
        expected = {**before, post._OVERLAY_GROUP: {**before[post._OVERLAY_GROUP], "m_Children": []}}
        self.assertEqual({key: objects[key].tree for key in before}, expected)
        self.assertFalse(post.remove_donor_overlay_track(objects))
        self.assertEqual({key: objects[key].tree for key in before}, expected)

    def test_rejects_another_binding_to_the_same_overlay_prefab(self):
        objects = donor()
        objects[post._BINDING_INFO].tree["bindingInfos"].append({
            "playableAssetPath": "/StageEffect/Expert/Control/another_animator",
            "bindObjectPath": f"{post._OVERLAY_ROOT_PATH}/Other",
        })
        with self.assertRaisesRegex(ValueError, "unexpected overlay animation or binding"):
            post.remove_donor_overlay_track(objects)
        self.assertEqual(objects[post._OVERLAY_GROUP].tree["m_Children"], [post._pointer(post._OVERLAY_TRACK)])


if __name__ == "__main__":
    unittest.main()
