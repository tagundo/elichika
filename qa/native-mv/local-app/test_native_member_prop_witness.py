"""Check render observation against an authored native hand accessory receipt."""

import unittest

from native_member_prop_witness import verify_live_member_prop


_SOCKET = "Reference/Move/LeftHand"
_RECEIPT = {
    "assetId": 9300001, "memberId": 9, "propKey": "local-prop",
    "coverage": {"binding": {"bone": _SOCKET}},
    "draws": [
        {"path": "Marker", "vertices": 12, "triangles": 8, "skinBones": ["Wrist"], "materials": [{"size": [8, 8]}]},
        {"path": "Lens", "vertices": 6, "triangles": 2, "skinBones": ["Wrist", "Tip"], "materials": [{"size": [16, 4]}]},
    ],
}
_DRAWS = "Lens:6:2:2:1:0:16x4,Marker:12:8:1:1:1:8x8"


def _line(draws=_DRAWS, *, socket=_SOCKET, member=9, time=320, hand="10,-20,30"):
    key = _RECEIPT["propKey"].encode("ascii").hex()
    return (f"Original member prop asset=9300001 member={member} keyHex={key} timeMS={time} "
            f"handMM={hand} socket={socket} draws={draws}")


class NativeMemberPropWitnessTests(unittest.TestCase):
    def test_requires_all_exact_enabled_draws_on_the_live_hand(self):
        log = _line() + "\n" + _line(_DRAWS.replace("2:1:0:16x4", "2:1:1:16x4"), time=1000, hand="31,-10,6")
        witness = verify_live_member_prop(log, _RECEIPT)
        self.assertEqual(witness, {"nativeRendererCount": 2, "nativeHandAttachmentVerified": True,
                                   "nativeHandTransformSamples": 2, "nativeHandMoved": True,
                                   "allRenderersUnityVisibleSamples": 1})

    def test_rejects_missing_renderer_wrong_shape_other_hand_and_disabled_draws(self):
        for line in (_line("Marker:12:8:1:1:1:8x8"), _line(_DRAWS.replace("Lens:6", "Lens:7")),
                     _line(socket="Reference/Move/RightHand"), _line(member=5),
                     _line(_DRAWS.replace("Marker:12:8:1:1", "Marker:12:8:1:0"))):
            with self.subTest(line=line), self.assertRaisesRegex(RuntimeError, "calibrated live hand"):
                verify_live_member_prop(line, _RECEIPT)
