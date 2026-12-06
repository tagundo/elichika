"""Read the performer light group from an original SIFAC stage PAC."""

from hashlib import sha256
import lzma
from pathlib import Path
import struct
import zlib

from webtools.core import sifac_stage_lighting, sifac_stage_source


SCHEMA = "elichika.sifac-member-light-source/1"
_MEMBER_GROUP = 2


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
