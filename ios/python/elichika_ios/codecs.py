"""In-process adapters for the existing web viewer's executable codec seams."""
import ctypes
from pathlib import Path
import threading
import time

_texture65 = None
_decode_slot = threading.Lock()


def install(frameworks):
    global _texture65
    frameworks = Path(frameworks)
    from webtools.core import cri_audio_decode, decode, texture_block_splice
    hca = frameworks / "ElichikaHCA.framework/ElichikaHCA"
    crunch = frameworks / "ElichikaTexture65.framework/ElichikaTexture65"
    if not hca.is_file() or not crunch.is_file():
        raise RuntimeError("Signed in-process HCA and UnityCrunch codec frameworks are required")
    # cri_audio_decode was imported through our scoped os facade; this changes
    # its module-local configuration, never the game's process environment.
    cri_audio_decode.os.environ["ELICHIKA_HCA_LIBRARY"] = str(hca)
    if cri_audio_decode._native_library() is None:
        raise RuntimeError("The bundled iOS HCA codec could not be loaded")
    _texture65 = ctypes.CDLL(str(crunch))
    _texture65.elichika_texture65_decode.argtypes = [
        ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint,
        ctypes.c_void_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_size_t]
    _texture65.elichika_texture65_decode.restype = ctypes.c_int
    _texture65.elichika_texture65_decode_raw.argtypes = [
        ctypes.c_uint, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint, ctypes.c_uint,
        ctypes.c_void_p, ctypes.c_size_t]
    _texture65.elichika_texture65_decode_raw.restype = ctypes.c_int
    decode._android_image = image
    decode.thumbnail = thumbnail
    cri_audio_decode.decode_cue = decode_cue
    texture_block_splice.encode = encode_astc
    import unity_costumemod_packer as packer
    packer.extract_body_texture_with_unitypy = body_texture
    packer._decode_texture_via_subprocess = body_texture
    # Texture encoding uses UnityPy's real astc_encoder/etcpak extensions.
    # No CLI ASTC fallback is entered when that complete closure is present.
    return {"hca": str(hca.name), "adx": "elichika-adx", "texture65": str(crunch.name), "astc": "astc_encoder", "processes": False}


def decode_cue(acb, awb, cue, wav_output):
    """Keep the existing cue/AFS2 parser; replace only its external FFmpeg seam."""
    from webtools.core import cri_audio_decode as cri
    catalog = cri.inspect_cues(acb)
    choices = [item for item in catalog["cues"] if (isinstance(cue, str) and item["name"] == cue)
               or (type(cue) is int and item["id"] == cue)]
    if not choices and cue == catalog["sheet"] and len(catalog["cues"]) == 1:
        choices = catalog["cues"]
    if cue is None and len(catalog["cues"]) == 1:
        choices = catalog["cues"]
    if len(choices) != 1:
        cri._fail("The requested voice or music cue is missing or ambiguous in its cue sheet.")
    selected = choices[0]
    if len(selected["waveforms"]) != 1:
        cri._fail(selected.get("error") or "This cue uses several waveform layers; a single exact stream cannot be selected.")
    waveform = selected["waveforms"][0]
    root, _, _ = cri._acb(acb)
    bank = awb if waveform["streaming"] else root.get("AwbFile")
    if not isinstance(bank, bytes) or not bank:
        cri._fail("The selected cue requires its external audio bank.")
    matches = [entry for entry in cri.awb_entries(bank) if entry["id"] == waveform["awbId"]]
    if len(matches) != 1:
        cri._fail("The selected cue's waveform is missing from its audio bank.")
    entry = matches[0]
    stream = bank[entry["start"]:entry["end"]]
    signature = bytes(value & 0x7f for value in stream[:4])
    if signature == b"HCA\0":
        metadata = cri._decode_native(stream, Path(wav_output), entry["subkey"])
        if metadata is None:
            cri._fail("The signed in-process HCA decoder is missing.")
        metadata.update(sampleRate=metadata["rate"], decoder=metadata["backend"])
    elif stream.startswith(b"\x80\x00"):
        from elichika_ios.adx import decode
        metadata = decode(stream, wav_output)
    else:
        cri._fail("This waveform uses an unsupported audio codec.")
    return {**metadata, "cue": selected["name"], "cueId": selected["id"], "waveId": entry["id"]}


def encode_astc(image, block, deadline):
    import astc_encoder as astc
    from webtools.core import texture_block_splice as splice

    splice._remaining(deadline)
    width, height = image.size
    if image.mode != "RGBA" or block not in (4, 5, 6, 8, 10, 12):
        raise splice.SpliceUnavailable("The ASTC encoder received an unsupported image.")
    config = astc.ASTCConfig(astc.ASTCProfile.LDR, block, block, 1,
                             astc.ASTCQualityPreset.EXHAUSTIVE,
                             flags=astc.ASTCConfigFlags.USE_DECODE_UNORM8)
    source = astc.ASTCImage(astc.ASTCType.U8, width, height, 1, image.tobytes())
    try:
        result = astc.ASTCContext(config).compress(source, astc.ASTCSwizzle.from_str("RGBA"))
    except astc.ASTCError as error:
        raise splice.SpliceUnavailable("The ASTC encoder could not re-encode the baked blocks.") from error
    splice._remaining(deadline)
    if len(result) != ((width + block - 1) // block) * ((height + block - 1) // block) * 16:
        raise splice.SpliceUnavailable("The ASTC encoder returned unexpected data.")
    return result


def _stage_image(data, width, height, format_name):
    from PIL import Image

    if format_name == "etc1":
        code = 0
        w, h = (width + 3) // 4 * 4, (height + 3) // 4 * 4
    else:
        if width & (width - 1) or height & (height - 1):
            raise ValueError("PVRTC stage textures must have power-of-two dimensions.")
        code = 2 if format_name == "pvrtc4a" else 1
        w, h = max(8, width), max(8, height)
    size = w * h // 2
    if len(data) < size:
        raise ValueError("Truncated compressed stage texture data.")
    if _texture65 is None:
        raise RuntimeError("The in-process stage texture codec is not initialized.")
    if w * h * 4 > 26 * 1024 * 1024:
        raise ValueError("Raw texture exceeds the decoder memory budget.")
    pixels = ctypes.create_string_buffer(w * h * 4)
    source = ctypes.create_string_buffer(bytes(data[:size]))
    if _texture65.elichika_texture65_decode_raw(code, source, size, w, h, pixels, len(pixels)):
        raise ValueError("The compressed stage texture could not be decoded.")
    with Image.frombytes("RGBA", (w, h), pixels.raw) as padded:
        with padded.crop((0, 0, width, height)) as cropped:
            return cropped.transpose(Image.Transpose.FLIP_TOP_BOTTOM)


def image(texture, deadline, *, stage=False):
    from PIL import Image
    from UnityPy.enums import TextureFormat
    from UnityPy.export import Texture2DConverter
    from webtools.core import decode
    decode._remaining(deadline)
    width, height = texture.m_Width, texture.m_Height
    if (type(width) is not int or type(height) is not int or not 0 < width <= decode._MAX_DIMENSION
            or not 0 < height <= decode._MAX_DIMENSION or width * height > decode._MAX_PIXELS):
        raise ValueError("Texture dimensions exceed the preview limit")
    if getattr(texture, "m_ImageCount", 1) != 1 or getattr(texture, "m_TextureDimension", 2) != 2:
        raise ValueError("Only ordinary 2D textures can be previewed")
    reader = getattr(texture, "object_reader", None)
    platform = getattr(reader, "platform", None)
    if platform == 11 or (platform == 38 and getattr(texture, "m_PlatformBlob", None)):
        raise ValueError("Swizzled texture previews are unavailable")
    format_name = TextureFormat(texture.m_TextureFormat).name
    stage_format = decode._STAGE_BLOCK_FORMATS.get(format_name) if stage else None
    if format_name in decode._RAW_FORMATS or stage_format == "etc2a8":
        return decode._decode_android_image(texture, deadline, stage=stage)
    stream = getattr(texture, "m_StreamData", None)
    if getattr(stream, "size", 0) > decode._MAX_SOURCE_BYTES or len(getattr(texture, "image_data", b"") or b"") > decode._MAX_SOURCE_BYTES:
        raise ValueError("Texture data exceeds the preview limit")
    data = texture.get_image_data()
    if len(data) > decode._MAX_SOURCE_BYTES:
        raise ValueError("Texture data exceeds the preview limit")
    if stage_format:
        result = _stage_image(data, width, height, stage_format)
    elif format_name == "ETC2_RGBA8Crunched":
        original_width, original_height, mip = decode._texture65_profile(texture)
        pixels = ctypes.create_string_buffer(width * height * 4)
        failure = ctypes.create_string_buffer(512)
        source = ctypes.create_string_buffer(bytes(data))
        if _texture65 is None:
            raise RuntimeError("The in-process UnityCrunch codec is not initialized")
        code = _texture65.elichika_texture65_decode(source, len(data), original_width, original_height, mip,
                                                  pixels, len(pixels), failure, len(failure))
        if code:
            raise ValueError(failure.value.decode("utf-8", "replace"))
        with Image.frombytes("RGBA", (width, height), pixels.raw) as original:
            result = original.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    else:
        result = Texture2DConverter.parse_image_data(
            data, width, height, texture.m_TextureFormat, getattr(reader, "version", (0, 0, 0, 0)),
            getattr(reader, "platform", 0), getattr(texture, "m_PlatformBlob", None), True)
    decode._remaining(deadline)
    return result


def thumbnail(bundle_path, timeout=180):
    return body_texture(bundle_path, timeout=timeout)[1] or None


def body_texture(bundle_path, log=None, timeout=180):
    from webtools.core import decode
    deadline = time.monotonic() + max(0, float(timeout))
    if not _decode_slot.acquire(timeout=max(0, float(timeout))):
        raise TimeoutError("Another texture is still decoding")
    try:
        import unity_costumemod_packer as packer
        return packer._extract_body_texture_core(bundle_path, log=log, image_decoder=lambda texture: image(texture, deadline))
    finally:
        _decode_slot.release()
