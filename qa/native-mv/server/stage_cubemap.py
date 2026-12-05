"""Import a native-storage, face-major RGBA Cubemap from an authored mip chain."""

from copy import copy

from UnityPy.enums import TextureFormat
from UnityPy.files.ObjectReader import ObjectReader
from UnityPy.helpers.Tpk import get_typetree_node

from stage_scene_mesh import require


_CLASS_ID = 89
_MAX_EDGE = 1024
_RGBA = int(TextureFormat.RGBA32)
_ETC1 = int(TextureFormat.ETC_RGB4)


def _layout(side, encoding):
    require(type(side) is int and 1 <= side <= _MAX_EDGE and not side & (side - 1),
            "Choose a power-of-two cubemap side within the preview limit.")
    require(encoding in {_RGBA, _ETC1}, "The native cubemap format is outside the verified ABI.")
    mips = side.bit_length()
    levels = [side >> level for level in range(mips)]
    face_bytes = sum(4 * size * size if encoding == _RGBA else ((size + 3) // 4) ** 2 * 8 for size in levels)
    return mips, face_bytes


def _schema(node):
    return [(entry.m_Level, entry.m_Type, entry.m_Name, entry.m_ByteSize, entry.m_Version, entry.m_MetaFlag & 0x4000)
            for entry in node.traverse()]


def _file_abi(file):
    return (int(file.target_platform), file.version[:2], file.header.version, file.header.endian, file._enable_type_tree)


def _destination_type(template, target):
    source_type = template.serialized_type
    known = (13, (2018, 4), 17, "<", True)
    require(_file_abi(template.assets_file) == _file_abi(target) == known,
            "Use a verified Unity 2018.4 Android serialized cubemap template and destination.")
    require(source_type is not None and not source_type.is_stripped_type and source_type.script_type_index == -1
            and source_type.node is not None, "The native cubemap type tree is incomplete.")
    wire = _schema(source_type.node)
    require(wire == _schema(get_typetree_node(_CLASS_ID, template.assets_file.version))
            and wire == _schema(get_typetree_node(_CLASS_ID, target.version)),
            "The stock and destination native Cubemap layouts do not agree.")
    present = [(index, entry) for index, entry in enumerate(target.types) if entry.class_id == _CLASS_ID]
    if present:
        require(len(present) == 1, "The destination has ambiguous Cubemap type slots.")
        index, entry = present[0]
        require(entry.node is not None and entry.old_type_hash == source_type.old_type_hash
                and _schema(entry.node) == wire, "The destination Cubemap type does not match the original.")
        return index, entry
    entry = copy(source_type)
    target.types.append(entry)
    return len(target.types) - 1, entry


def _template_data(template):
    require(template.type.name == "Cubemap" and template.class_id == _CLASS_ID,
            "Choose an original Android Cubemap object as the type template.")
    data = template.read_typetree()
    width, encoding = data["m_Width"], data["m_TextureFormat"]
    mips, face_bytes = _layout(width, encoding)
    settings = data["m_TextureSettings"]
    require(data["m_Height"] == width and data["m_MipCount"] == mips and data["m_ImageCount"] == 6
            and data["m_TextureDimension"] == 2 and data["m_CompleteImageSize"] == face_bytes
            and data["m_ColorSpace"] == 1 and data["m_LightmapFormat"] == 0
            and settings["m_FilterMode"] == 2 and settings["m_MipBias"] == 0
            and all(settings["m_Wrap" + axis] == 1 for axis in "UVW")
            and len(template.read().get_image_data()) == 6 * face_bytes,
            "The original Android Cubemap does not match the verified face and mip layout.")
    return data


def clone_rgba_cube(template, side, rgba, *, name, target=None):
    """Append a Cubemap object to a private Android serialized file.

    ``rgba`` is native-storage +X, -X, +Y, -Y, +Z, -Z. For each face, provide
    every square RGBA8 level in descending size through 1×1, with native row
    order. The caller handles the environment sampling basis. This function
    assigns no material or scene references and transforms no pixels.
    """
    mips, face_bytes = _layout(side, _RGBA)
    require(isinstance(rgba, bytes) and len(rgba) == 6 * face_bytes,
            "Provide all six RGBA8 faces with complete authored mip chains.")
    require(isinstance(name, str) and 0 < len(name) <= 128 and name.isprintable(), "Choose a valid native cubemap name.")
    data = _template_data(template)
    file = template.assets_file if target is None else target
    identity = max((0, *file.objects)) + 1
    require(identity < 2**63, "The destination has no native cubemap path ID available.")
    type_id, serialized_type = _destination_type(template, file)
    data.update(m_Name=name, m_Width=side, m_Height=side, m_MipCount=mips, m_TextureFormat=_RGBA,
                m_CompleteImageSize=face_bytes, m_StreamingMipmaps=False, m_StreamingMipmapsPriority=0)
    data["image data"] = rgba
    data["m_StreamData"] = {"offset": 0, "size": 0, "path": ""}
    data["m_SourceTextures"] = []
    cube = ObjectReader(assets_file=file, reader=template.reader, path_id=identity, type_id=type_id,
                        serialized_type=serialized_type, class_id=template.class_id, type=template.type,
                        byte_start=template.byte_start, byte_size=template.byte_size,
                        is_destroyed=template.is_destroyed, is_stripped=template.is_stripped)
    cube.save_typetree(data)
    file.objects[identity] = cube
    return cube


def verify_rgba_cube(cube, side, rgba):
    """Verify a native Cubemap after saving and reopening its enclosing bundle."""
    data = _template_data(cube)
    require(data["m_TextureFormat"] == _RGBA and data["m_Width"] == side
            and cube.read().get_image_data() == rgba,
            "The native Cubemap did not preserve its original RGBA faces and mip bytes.")
