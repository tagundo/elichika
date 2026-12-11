"""Read the performer light group from an original SIFAC stage PAC."""

from hashlib import sha256
import lzma
from pathlib import Path
import struct
import zlib

from webtools.core import sifac_stage_lighting, sifac_stage_source


SCHEMA = "elichika.sifac-member-light-source/1"
_MEMBER_GROUP = 2
EFFECTIVE_COLOR_RULE = (
    "a source light holds LUT[effectiveColor byte] = f32(byte / 255) per RGB channel (ANALYSIS2 A8, GfxScene push "
    "0x868dc..0x869af: byte = trunc(f32(LUT[color2] + B (LUT[color] - LUT[color2])) * 255) at the port's B = 1, "
    "ModTools sifac_stage_lighting.effective_color); the alpha byte is never uploaded, so it scales nothing")


def effective_bytes(light):
    """The RGB bytes a source light holds (``EFFECTIVE_COLOR_RULE``): its ``effectiveColor`` from the ModTools
    reader, which at B = 1 is 1 lower than the authored byte in 22 of the 164 stage light colours. byte / 255 rounds
    to exactly the f32 LUT value the engine uploads."""
    color = light.get("effectiveColor")
    if (not isinstance(color, (list, tuple)) or len(color) != 4
            or any(type(value) is not int or not 0 <= value <= 255 for value in color)):
        raise ValueError("A SIFAC light has no valid effective colour; read it with ModTools 130f3f5 or later.")
    return tuple(color[:3])


def read_member_light_profile(stage_pac, *, expected_sha256=None):
    """Return the source performer lights, or None if the stage has no LGT.

    Preserve the authored record order, both RGBA8 colors, and the raw table
    words. Direction is the native SIFAC +Z direction after pitch about X and
    yaw about Y. This profile does not change the light values or their basis.
    """
    path = Path(stage_pac)
    if path.suffix.casefold() != ".pac":
        raise ValueError("Choose the original SIFAC stage PAC.")
    raw, stage_digest = sifac_stage_source._read_pac(path, expected_sha256)
    native, *_ = sifac_stage_source.decoder_modules()
    try:
        controls = sifac_stage_source._arc(raw, native).get("data.pac")
        del raw
        if controls is None:
            return None
        lights = sifac_stage_source._arc(controls, native).get("light_data.lgt")
        if lights is None:
            return None
        if lights.startswith(b"cmp\0"):
            lights = sifac_stage_source._decompress(lights, native)
        table = sifac_stage_lighting.parse_stage_light_data(lights)
    except (IndexError, struct.error, lzma.LZMAError, zlib.error) as error:
        raise ValueError("The SIFAC stage light data is malformed or truncated.") from error

    records = []
    for row in table["records"]:
        if not row["words"][0] & _MEMBER_GROUP:
            continue
        light = row.get("light")
        if light is None:
            raise ValueError(f"SIFAC performer light record {row['index']} is invalid.")
        records.append({"index": row["index"], "words": row["words"], **light})
    return {"schema": SCHEMA, "stageSha256": stage_digest, "lightSha256": sha256(lights).hexdigest(),
            "directionBasis": "sifac-native-y-up", "records": records}
