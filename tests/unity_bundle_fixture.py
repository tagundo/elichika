"""Small made-up UnityFS bundles with type trees, for the tests of both games' files."""
import io
from pathlib import Path
import struct
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import sifac_ios_pack as packs  # noqa: E402
from test_sifac_ios_pack import unityfs  # noqa: E402

UNITY = b"2018.4.23f1\0"
COMMON = {name: place | 1 << 31 for place, name in packs.COMMON_NAMES.items()}


def field(name, size=-1, *children, array=False, align=False):
    return name, size, array, align, children


def number(name, size=4, align=False):
    return field(name, size, align=align)


def array(item, name="Array", align=True):
    return field(name, -1, number("size"), item, array=True, align=align)


def string(name):
    return field(name, -1, array(number("data", 1)))


def pointer(name):
    return field(name, 12, number("m_FileID"), number("m_PathID", 8))


STREAM = field("m_StreamData", -1, number("offset"), number("size"), string("path"))
PIXELS = array(number("data", 1), "image data")
SETTINGS = field("m_TextureSettings", 24, number("m_FilterMode"), number("m_Aniso"))
TEXTURE = (string("m_Name"), number("m_DownscaleFallback", 1, True), number("m_Width"), number("m_Height"), number("m_CompleteImageSize"),
           number("m_TextureFormat"), number("m_MipCount"), number("m_IsReadable", 1), number("m_StreamingMipmaps", 1, True),
           number("m_ImageCount"), SETTINGS, PIXELS, STREAM)
LAYOUTS = {
    1: field("Base", -1, string("m_Name"), number("m_IsActive", 1)),
    4: field("Base", -1, field("m_LocalPosition", 12, number("x"), number("y"), number("z"))),
    28: field("Base", -1, *TEXTURE),
    43: field("Base", -1, string("m_Name"), field("m_IndexBuffer", -1, array(number("data", 1))), STREAM),
    48: field("Base", -1, field("m_ParsedForm", -1, field("m_Props", -1, array(field("data", -1, string("m_Name"), number("m_Type")))), string("m_Name")),
              field("platforms", -1, array(number("data"))), field("compressedBlob", -1, array(number("data", 1)))),
    89: field("Base", -1, *TEXTURE, field("m_SourceTextures", -1, array(pointer("data")))),
    114: field("Base", -1, string("m_Name"), number("stiffness")),
    137: field("Base", -1, pointer("m_GameObject"), pointer("m_Mesh"), field("m_Bones", -1, array(pointer("data")))),
    142: field("Base", -1, string("m_Name")),
    187: field("Base", -1, string("m_Name"), number("m_Width"), number("m_Height"), number("m_Depth"), number("m_Format"), number("m_MipCount"),
               number("m_DataSize"), SETTINGS, number("m_IsReadable", 1, True), PIXELS, STREAM),
}


def tree_blob(layout):
    nodes, strings = [], bytearray()

    def visit(node, level):
        name, size, is_array, align, children = node
        if name in COMMON:
            place = COMMON[name]
        else:
            place = len(strings)
            strings.extend(name.encode() + b"\0")
        nodes.append(struct.pack("<HBBIIiiI", 1, level, is_array, 0, place, size, len(nodes), 0x4000 if align else 0))
        for child in children:
            visit(child, level + 1)
    visit(layout, 0)
    return struct.pack("<ii", len(nodes), len(strings)) + b"".join(nodes) + bytes(strings)


def body(layout, value):
    """An object from plain values, as Unity writes it."""
    out = bytearray()

    def put(node, value):
        name, size, is_array, align, children = node
        if is_array:
            out.extend(struct.pack("<i", len(value)))
            if isinstance(value, (bytes, bytearray)):
                out.extend(value)
            else:
                for item in value:
                    put(children[1], item)
        elif children:
            if isinstance(value, dict):
                for child in children:
                    put(child, value.get(child[0], 0 if not child[4] and not child[2] else b"" if child[2] else {}))
            else:  # a string or a vector holds one array
                put(children[0], value.encode() if isinstance(value, str) else value or b"")
        else:
            out.extend((value or 0).to_bytes(size, "little"))
        if align:
            out.extend(bytes(-len(out) % 4))
    put(layout, value)
    return bytes(out)


def serialized(objects, platform=packs.ANDROID, externals=("archive:/cab-1/cab-1",), trees=True):
    """A version 17 file from path -> (class, values or finished body)."""
    kinds = sorted({kind for kind, _ in objects.values()})
    meta = bytearray(UNITY + struct.pack("<iBi", platform, trees, len(kinds)))
    for kind in kinds:
        meta += struct.pack("<iBh", kind, 0, -1) + (bytes(16) if kind == 114 else b"") + bytes([kind]) * 16
        meta += tree_blob(LAYOUTS[kind]) if trees else b""
    meta += struct.pack("<i", len(objects))
    data = bytearray()
    for path, (kind, value) in objects.items():
        value = value if isinstance(value, bytes) else body(LAYOUTS[kind], value)
        data += bytes(-len(data) % 8)
        meta += bytes(-len(meta) % 4) + struct.pack("<qIIi", path, len(data), len(value), kinds.index(kind))
        data += value
    meta += struct.pack("<ii", 0, len(externals))
    for name in externals:
        meta += b"\0" + bytes(20) + name.encode() + b"\0"
    meta += b"\0"
    start = 20 + len(meta) + (-(20 + len(meta)) % 16)
    head = struct.pack(">IIIIB3x", len(meta), start + len(data), 17, start, 0)
    return (head + meta).ljust(start, b"\0") + bytes(data)


def texture(name, form, data, width=8, height=None, mips=1, images=1, stream=None):
    height = height or width
    values = dict(m_Name=name, m_Width=width, m_Height=height, m_CompleteImageSize=len(data) // images, m_TextureFormat=form, m_MipCount=mips,
                  m_IsReadable=1, m_ImageCount=images, m_TextureSettings=dict(m_FilterMode=1, m_Aniso=1))
    values["m_StreamData"] = dict(offset=stream, size=len(data), path="archive:/CAB-a/CAB-a.resS") if stream is not None else {}
    values["image data"] = b"" if stream is not None else data
    return values


def shader(name, programs, blob=b"blob"):
    return dict(m_ParsedForm=dict(m_Name=name, m_Props=[dict(m_Name="_Color", m_Type=1), dict(m_Name="_MainTex", m_Type=4)]),
                platforms=programs, compressedBlob=blob)


def bundle(objects, platform=packs.ANDROID, kind=1, stream=b"", cab="CAB-a", **options):
    files = {cab: serialized(objects, platform, **options)}
    if stream:
        files[cab + ".resS"] = stream
    return unityfs(files, kind)


def model(name="A", platform=packs.ANDROID, textures=b"0123" * 16, **options):
    """A small costume model. Models with other names or textures are other models."""
    return bundle({1: (1, {"m_Name": name}), 2: (4, {"m_LocalPosition": {"x": 1}}), 3: (28, texture("body_rim", 4, textures, 4))},
                  platform, **options)


def costume_zip(files=None, **settings):
    """A costume ZIP. Without `files` it has one model for Android."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, data in (files or {"body.unity": model()}).items():
            archive.writestr(name, data)
        archive.writestr("modinstall.txt", "".join(f"{key} = {value!r}\n" for key, value in (
            settings or {"costume_file": "body.unity", "chara_id": 1}).items()))
    return out.getvalue()
