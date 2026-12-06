import struct
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from member_prop_fur import _shell_vertex_data


class MemberPropFurTests(unittest.TestCase):
    def _mesh(self, shells, alpha=1., u=-.25):
        channels = [{"stream": 0, "offset": 0, "format": 0, "dimension": 0} for _ in range(14)]
        channels[3].update(dimension=4)
        channels[4].update(offset=16, dimension=2)
        channels[6].update(offset=24, dimension=2)
        vertices = b"".join(struct.pack("<8f", .2, .3, .4, alpha, u, .75, shell, 0.) for shell in shells)
        data = {"m_VertexCount": len(shells), "m_Channels": channels, "m_DataSize": vertices}
        native = SimpleNamespace(m_VertexData=SimpleNamespace(m_Channels=channels))
        return SimpleNamespace(read=lambda: native), {"m_VertexData": data}

    def test_pack_shell_in_primary_u_and_keep_other_vertex_channels(self):
        shells = (0., 0., .5, .5, 1., 1.)
        mesh, tree = self._mesh(shells)
        with patch("member_prop_fur.MeshHandler") as handler:
            handler.return_value.get_streams.return_value = [SimpleNamespace(offset=0, stride=32)]
            data, _, vertices_per_layer, max_uv_error = _shell_vertex_data(mesh, tree, 3, 8.)
        self.assertEqual(vertices_per_layer, 2)
        self.assertEqual(max_uv_error, 0.)
        expected = bytearray(tree["m_VertexData"]["m_DataSize"])
        for index, shell in enumerate(shells):
            struct.pack_into("<f", expected, index * 32 + 16, -.25 + 16 * shell)
        self.assertEqual(data, bytes(expected))

    def test_reject_incomplete_shells_and_authored_color_alpha_override(self):
        with patch("member_prop_fur.MeshHandler") as handler:
            handler.return_value.get_streams.return_value = [SimpleNamespace(offset=0, stride=32)]
            mesh, tree = self._mesh((0., 0., 1., 1.))
            with self.assertRaisesRegex(ValueError, "complete authored fur shell set"):
                _shell_vertex_data(mesh, tree, 3, 8.)
            mesh, tree = self._mesh((0., .5, 1.), alpha=.75)
            with self.assertRaisesRegex(ValueError, "color alpha"):
                _shell_vertex_data(mesh, tree, 3, 8.)

    def test_reject_u_outside_shell_packing_range(self):
        with patch("member_prop_fur.MeshHandler") as handler:
            handler.return_value.get_streams.return_value = [SimpleNamespace(offset=0, stride=32)]
            mesh, tree = self._mesh((0., .5, 1.), u=4.)
            with self.assertRaisesRegex(ValueError, "packing range"):
                _shell_vertex_data(mesh, tree, 3, 8.)


if __name__ == "__main__":
    unittest.main()
