"""Write the face mesh of one unpacked member model as text, for render_test.cpp.

    python3 -I face_dump.py <plain bundle of the member's face> <out>/ch0001.face

Members 1 to 9 and 101, 102 are used. Private like the bundle itself.
"""
import sys

import UnityPy
from UnityPy.helpers.MeshHelper import MeshHandler

NAME = 'Eye_Around'     # the mesh behind a member's CombineFace


def numbers(rows):
    return ' '.join(format(value, '.9g') for row in rows for value in row)


def main(source, out):
    mesh = next(item for item in UnityPy.load(source).objects if item.type.name == 'Mesh' and item.peek_name() == NAME)
    handler = MeshHandler(mesh.read())
    handler.process()
    shapes = mesh.read_typetree()['m_Shapes']
    triangles = [index for part in handler.get_triangles() for face in part for index in face]
    lines = [f"{handler.m_VertexCount} {len(triangles)} {len(shapes['channels'])}",
             numbers(point[:3] for point in handler.m_Vertices), ' '.join(map(str, triangles))]
    for channel in shapes['channels']:
        if channel['frameCount'] != 1:
            raise ValueError('More than one frame in ' + channel['name'])
        shape = shapes['shapes'][channel['frameIndex']]
        moved = shapes['vertices'][shape['firstVertex']:shape['firstVertex'] + shape['vertexCount']]
        lines += [f"{channel['name']} {shapes['fullWeights'][channel['frameIndex']]:.9g} {len(moved)}",
                  ' '.join(f"{v['index']} {numbers([(v['vertex']['x'], v['vertex']['y'], v['vertex']['z'])])}" for v in moved)]
    with open(out, 'w') as file:
        file.write('\n'.join(lines) + '\n')


if __name__ == '__main__':
    main(*sys.argv[1:])
