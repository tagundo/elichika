import struct
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from member_prop_fur import _shell_vertex_data


class MemberPropFurTests(unittest.TestCase):
    def _mesh(self, shells, alpha=1.):
        channels = [{"stream": 0, "offset": 0, "format": 0, "dimension": 0} for _ in range(14)]
        channels[3].update(dimension=4)
        channels[6].update(offset=16, dimension=2)
        vertices = b"".join(struct.pack("<6f", .2, .3, .4, alpha, shell, 0.) for shell in shells)
        data = {"m_VertexCount": len(shells), "m_Channels": channels, "m_DataSize": vertices}
        native = SimpleNamespace(m_VertexData=SimpleNamespace(m_Channels=channels))
        return SimpleNamespace(read=lambda: native), {"m_VertexData": data}

    def test_copy_shell_coordinates_without_touching_rgb_or_uv(self):
        mesh, tree = self._mesh((0., 0., .5, .5, 1., 1.))
        with patch("member_prop_fur.MeshHandler") as handler:
            handler.return_value.get_streams.return_value = [SimpleNamespace(offset=0, stride=24)]
            data, _, vertices_per_layer = _shell_vertex_data(mesh, tree, 3)
        self.assertEqual(vertices_per_layer, 2)
        expected = bytearray(tree["m_VertexData"]["m_DataSize"])
        for index, shell in enumerate((0., 0., .5, .5, 1., 1.)):
            struct.pack_into("<f", expected, index * 24 + 12, shell)
        self.assertEqual(data, bytes(expected))

    def test_reject_incomplete_shells_and_authored_color_alpha_override(self):
        with patch("member_prop_fur.MeshHandler") as handler:
            handler.return_value.get_streams.return_value = [SimpleNamespace(offset=0, stride=24)]
            mesh, tree = self._mesh((0., 0., 1., 1.))
            with self.assertRaisesRegex(ValueError, "complete authored fur shell set"):
                _shell_vertex_data(mesh, tree, 3)
            mesh, tree = self._mesh((0., .5, 1.), alpha=.75)
            with self.assertRaisesRegex(ValueError, "color alpha"):
                _shell_vertex_data(mesh, tree, 3)


if __name__ == "__main__":
    unittest.main()
