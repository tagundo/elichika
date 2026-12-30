"""Write the object tree of one unpacked stage body as text, for render_test.cpp.

    python3 -I stage_dump.py <folder with the body's files, or its plain bundle> <out>/st003.scene
    python3 -I stage_dump.py <runtime>/sf59-ios.unity <out>/sf59.shaders

Names, transforms, materials and small meshes only; no pixels. The result is
private like the body itself: it is a test input, not something to commit.
"""
import re
import sys

import UnityPy
from UnityPy.helpers.MeshHelper import MeshHandler

LARGE = 4096    # vertices; the renderer edits only its own small meshes


def clean(text):
    return str(text).replace('\t', ' ').replace('\n', ' ')


def numbers(rows):
    return ' '.join(format(value, '.9g') for row in rows for value in row)


class Dump:
    def __init__(self, source):
        self.objects, self.lines, self.seen = {}, [], {}
        self.environment = UnityPy.load(source)
        for item in self.environment.objects:
            self.objects[item.assets_file.name.lower(), item.path_id] = item

    def find(self, owner, pointer):
        if not pointer['m_PathID']:
            return None
        file = owner.assets_file
        name = file.externals[pointer['m_FileID'] - 1].name if pointer['m_FileID'] else file.name
        return self.objects.get((name.lower(), pointer['m_PathID']), (name, pointer['m_PathID']))

    def number(self, item, write):
        if item is None:
            return -1
        key = item if isinstance(item, tuple) else (item.assets_file.name, item.path_id)
        if key not in self.seen:
            self.seen[key] = len(self.seen)
            write(item, self.seen[key])
        return self.seen[key]

    def line(self, *fields):
        self.lines.append('\t'.join(clean(field) for field in fields))

    def shader(self, item, number):
        if isinstance(item, tuple):   # in another pack, so not one of ours
            self.line('S', number, 'external', 2000, '', '')
            return
        form = item.read_typetree()['m_ParsedForm']
        first = form['m_SubShaders'][0]
        passes = [entry['m_UseName'].rsplit('/', 1)[-1] or entry['m_State']['m_Name'] for entry in first['m_Passes']]
        tags = {key.upper(): value for key, value in first['m_Tags']['tags']}
        queues = {'BACKGROUND': 1000, 'GEOMETRY': 2000, 'ALPHATEST': 2450, 'TRANSPARENT': 3000, 'OVERLAY': 4000}
        name, extra = re.fullmatch(r'(\w+)([+-]\d+)?', tags.get('QUEUE', 'Geometry')).groups()
        self.line('S', number, form['m_Name'], queues[name.upper()] + int(extra or 0), ';'.join(passes),
                  ';'.join(entry['m_Name'] for entry in form['m_PropInfo']['m_Props']))

    def texture(self, item, number):
        tree = {} if isinstance(item, tuple) else item.read_typetree()
        self.line('X', number, tree.get('m_Name', 'external'), tree.get('m_Width', 1), tree.get('m_Height', 1))

    def material(self, item, number):
        if isinstance(item, tuple):
            self.line('M', number, 'external', self.number(item + ('shader',), self.shader), -1, '')
            return
        tree = item.read_typetree()
        saved = tree['m_SavedProperties']
        shader = self.number(self.find(item, tree['m_Shader']), self.shader)
        textures = [(name, self.number(self.find(item, value['m_Texture']), self.texture), value)
                    for name, value in saved['m_TexEnvs']]
        self.line('M', number, tree['m_Name'], shader, tree['m_CustomRenderQueue'], tree['m_ShaderKeywords'])
        for name, texture, value in textures:
            self.line('T', number, name, texture, value['m_Scale']['x'], value['m_Scale']['y'],
                      value['m_Offset']['x'], value['m_Offset']['y'])
        for name, value in saved['m_Colors']:
            self.line('V', number, name, value['r'], value['g'], value['b'], value['a'])
        for name, value in saved['m_Floats']:
            self.line('N', number, name, value)

    def mesh(self, item, number):
        if isinstance(item, tuple):
            self.line('G', number, 'external', 0, 0)
            return
        mesh = item.read()
        count = mesh.m_VertexData.m_VertexCount
        small = count <= LARGE
        self.line('G', number, mesh.m_Name, int(mesh.m_IsReadable), int(small))
        if not small:
            return
        handler = MeshHandler(mesh)
        handler.process()
        self.line('P', number, numbers(vertex[:3] for vertex in handler.m_Vertices or ()))
        if handler.m_UV0:
            self.line('U', number, numbers(vertex[:2] for vertex in handler.m_UV0))
        if handler.m_Colors:
            # Unity hands Color32 back; UnityPy scales the stored bytes to 0..1.
            self.line('C', number, ' '.join(str(round(max(0, min(1, value)) * 255)) for row in handler.m_Colors
                                            for value in row))

    def node(self, item, parent=-1):
        tree = item.read_typetree()
        owner = self.find(item, tree['m_GameObject'])
        go = owner.read_typetree()
        number = len(self.seen)
        self.seen['node', number] = number
        position, rotation, scale = (tree[key] for key in ('m_LocalPosition', 'm_LocalRotation', 'm_LocalScale'))
        self.line('O', number, parent, go['m_Name'], int(go['m_IsActive']), go['m_Layer'],
                  numbers([[position[k] for k in 'xyz'], [rotation[k] for k in 'xyzw'], [scale[k] for k in 'xyz']]))
        for entry in go['m_Component']:
            part = self.find(owner, entry['component'])
            if isinstance(part, tuple) or part.type.name not in ('MeshRenderer', 'SkinnedMeshRenderer', 'MeshFilter'):
                continue
            value = part.read_typetree()
            if part.type.name != 'MeshRenderer':
                mesh = self.number(self.find(part, value['m_Mesh']), self.mesh)
            if part.type.name == 'MeshFilter':
                self.line('F', number, mesh)
                continue
            materials = [self.number(self.find(part, pointer), self.material) for pointer in value['m_Materials']]
            self.line('R', number, part.type.name, int(value['m_Enabled']),
                      mesh if part.type.name == 'SkinnedMeshRenderer' else -1, ' '.join(map(str, materials)))
        for child in tree['m_Children']:
            self.node(self.find(item, child), number)

    def write(self, target):
        for item in self.environment.objects:
            if item.type.name == 'Transform' and not item.read_typetree()['m_Father']['m_PathID']:
                self.node(item)
        if not self.lines:      # the shader bank
            for item in self.environment.objects:
                if item.type.name == 'Shader':
                    self.number(item, self.shader)
        with open(target, 'w', encoding='utf-8') as out:
            out.write('\n'.join(self.lines) + '\n')


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    Dump(sys.argv[1]).write(sys.argv[2])
