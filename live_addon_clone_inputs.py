"""Read a Live Addon reuse ZIP without running its configuration as Python."""

import ast
from contextlib import contextmanager
import json
import math
import re
import stat
import struct
import zipfile
from zlib import error as ZlibError

from unity_platforms import NUMBERS, both


_MAX_ARCHIVE = 512 << 20
_MAX_DIRECTORY = 4 << 20
_MAX_MEMBERS = 4096
_MAX_CONFIG = 128 << 10
_MAX_CHART = 4 << 20
_MAX_CHARTS = 32
_MAX_CHART_PAYLOADS = 16 << 20
_MAX_PAYLOADS = 128 << 20
_INT32 = (1 << 31) - 1
_BASE = "base_live_id"
_CONFIG_NAME = "modinstall.txt"
_BASE_LINE = re.compile(r"(?m)^\s*base_live_id\s*(?::[^=\n]+)?=(?!=)")
_DIFFICULTIES = ("easy", "normal", "hard")
_PATHS = {"music_file", "music_awb_file", "music_sabi_file", "music_sabi_awb_file", "thumbnail_file"}
_LEGACY_DIFFICULTIES = {f"{name}_difficulty_file": name for name in _DIFFICULTIES}
_NUMBERS = {_BASE, "id_live", "member_group_live", "attribute_live"}
_LOCALIZED = {f"{field}_{lang}" for field in ("music_name", "music_copyright_name")
              for lang in ("en", "ko", "zh", "ja")}
_FIELDS = _PATHS | _LOCALIZED | _NUMBERS | set(_LEGACY_DIFFICULTIES) | {"region", "difficulty_files"}
_EOC = struct.Struct("<4s4H2LH")
_LOCAL_HEADER = struct.Struct("<4s5H3I2H")
_MAX_ZIP_TRAILER = 65535 + _EOC.size + 20
_REUSE_COMPRESSION = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
_PROBE_COMPRESSION = (*_REUSE_COMPRESSION, zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA)


def _check_reuse_directory(source, size):
    if size > _MAX_ARCHIVE:
        raise ValueError("The Live Addon reuse ZIP is too large.")
    source.seek(max(0, size - _MAX_ZIP_TRAILER))
    end = source.read(_MAX_ZIP_TRAILER)
    start = end.rfind(b"PK\x05\x06")
    if start < 0 or len(end) - start < _EOC.size:
        raise ValueError("Choose a readable Live Addon ZIP.")
    _, disk, first_disk, entries_disk, entries, directory, _, comment_size = _EOC.unpack_from(end, start)
    zip64 = start >= 20 and end[start - 20:start - 16] == b"PK\x06\x07"
    if (disk or first_disk or entries != entries_disk or entries > _MAX_MEMBERS or directory > _MAX_DIRECTORY
            or zip64 or start + _EOC.size + comment_size != len(end)):
        raise ValueError("The Live Addon reuse ZIP directory is too large or uses an unsupported format.")


@contextmanager
def _open_zip(path, *, forced=False):
    try:
        with open(path, "rb") as source:
            size = source.seek(0, 2)
            if forced:
                _check_reuse_directory(source, size)
            with zipfile.ZipFile(source) as archive:
                yield archive, source, size
    except (zipfile.BadZipFile, EOFError, NotImplementedError, ZlibError) as error:
        raise ValueError("Choose a readable Live Addon ZIP.") from error


def _number(value, field):
    if value is None or isinstance(value, str) and not value.strip():
        return None
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,10}", value.strip()):
        value = int(value)
    if type(value) is not int or not 0 < value <= _INT32:
        raise ValueError(f"{field} must be a positive integer.")
    return value


def _safe_name(name):
    return (bool(name) and len(name) <= 512 and not any(ord(char) < 32 or char in "\\:" for char in name)
            and not any(part in ("", ".", "..") for part in name.split("/")))


def _files(archive):
    files = {}
    seen = set()
    for info in archive.infolist():
        directory = info.is_dir()
        name = info.filename[:-1] if directory else info.filename
        mode = stat.S_IFMT(info.external_attr >> 16)
        if (info.filename != info.orig_filename or not _safe_name(name) or name.casefold() in seen
                or mode not in (0, stat.S_IFDIR if directory else stat.S_IFREG)
                or info.flag_bits & 1 or info.compress_type not in _REUSE_COMPRESSION):
            raise ValueError("The reuse ZIP contains an unsafe, unsupported, or duplicate member.")
        seen.add(name.casefold())
        if not directory:
            files[name] = info
    return files


def _read(archive, info, limit):
    if info is None or not 0 < info.file_size <= limit:
        raise ValueError("A configured reuse ZIP member is missing, empty, or too large.")
    if info.flag_bits & 1 or info.compress_type not in _REUSE_COMPRESSION:
        raise ValueError("The reuse ZIP contains an unsupported member.")
    with archive.open(info) as stream:
        data = stream.read(limit + 1)
    if len(data) != info.file_size:
        raise ValueError("A configured reuse ZIP member is incomplete.")
    return data


def _legacy_compressed_prefix(archive, info):
    """Probe the two legacy codecs whose ZipExtFile decoder has no output cap."""
    with archive.open(info):
        # Validate the ZIP entry before reading its packed range in bounded chunks.
        source = archive.fp
        source.seek(info.header_offset)
        header = source.read(_LOCAL_HEADER.size)
        if len(header) != _LOCAL_HEADER.size:
            raise ValueError("The Live Addon config entry is truncated.")
        name_size, extra_size = _LOCAL_HEADER.unpack(header)[-2:]
        source.seek(name_size + extra_size, 1)
        remaining = info.compress_size
        if source.tell() + remaining > archive.start_dir:
            raise ValueError("The Live Addon config entry exceeds the ZIP payload.")

        if info.compress_type == zipfile.ZIP_BZIP2:
            import bz2

            decoder = bz2.BZ2Decompressor()
        else:
            import lzma

            # ZIP method 14 stores a four-byte preamble and five LZMA1 properties.
            preamble = source.read(min(9, remaining))
            if len(preamble) != 9 or preamble[2:4] != b"\x05\x00" or preamble[4] >= 225:
                raise ValueError("The Live Addon config has invalid ZIP LZMA properties.")
            remaining -= len(preamble)
            quotient, lc = divmod(preamble[4], 9)
            pb, lp = divmod(quotient, 5)
            dictionary = int.from_bytes(preamble[5:9], "little")
            # The prefix cannot reference more than this much prior decoded data.
            decoder = lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=[
                {"id": lzma.FILTER_LZMA1, "dict_size": max(4096, min(dictionary, 1 << 20)),
                 "lc": lc, "lp": lp, "pb": pb}
            ])

        result = bytearray()
        limit = _MAX_CONFIG + 1
        while not decoder.eof and len(result) < limit:
            if decoder.needs_input:
                if not remaining:
                    break
                chunk = source.read(min(4096, remaining))
                if not chunk:
                    raise ValueError("The Live Addon config entry is truncated.")
                remaining -= len(chunk)
            else:
                chunk = b""
            result.extend(decoder.decompress(chunk, max_length=limit - len(result)))
    return result


def _probe(archive, info):
    """Identify clone mode without applying new config rules to legacy text."""
    if not info.file_size or info.flag_bits & 1 or info.compress_type not in _PROBE_COMPRESSION:
        return None, False
    if info.compress_type in _REUSE_COMPRESSION:
        with archive.open(info) as stream:
            raw = stream.read(_MAX_CONFIG + 1)
    else:
        raw = _legacy_compressed_prefix(archive, info)
    text = raw.decode("utf-8-sig", errors="replace")
    if _BASE not in text:
        return None, False
    if len(raw) > _MAX_CONFIG or "\ufffd" in text:
        return None, bool(_BASE_LINE.search(text))
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return None, bool(_BASE_LINE.search(text))
    selected = sum(isinstance(node, ast.Name) and node.id == _BASE and isinstance(node.ctx, ast.Store)
                   for node in ast.walk(tree))
    return tree, selected


def _literal(node, name):
    try:
        return ast.literal_eval(node)
    except (ValueError, TypeError, SyntaxError, RecursionError) as error:
        raise ValueError(f"{name} must be a literal value in the reuse ZIP config.") from error


def _path(value, field):
    if value is None or isinstance(value, str) and not value.strip():
        return None
    if not isinstance(value, str) or not _safe_name(value):
        raise ValueError(f"{field} must name a file inside the reuse ZIP.")
    return value


def _assignment_values(tree):
    values = {}
    for node in tree.body:
        if (not isinstance(node, ast.Assign) or len(node.targets) != 1
                or not isinstance(node.targets[0], ast.Name)):
            raise ValueError("The reuse ZIP config allows only literal assignments and comments.")
        name = node.targets[0].id
        if name not in _FIELDS or name in values:
            raise ValueError(f"Unsupported or duplicate reuse ZIP setting: {name}.")
        if name != "difficulty_files" or isinstance(node.value, ast.Constant) and node.value.value is None:
            values[name] = _literal(node.value, name)
            continue
        if not isinstance(node.value, ast.Dict) or len(node.value.keys) > _MAX_CHARTS:
            raise ValueError("difficulty_files must be a dictionary of base difficulty IDs and archive paths.")
        charts = {}
        for key, value in zip(node.value.keys, node.value.values):
            if key is None:
                raise ValueError("difficulty_files must list literal base difficulty IDs.")
            difficulty = _number(_literal(key, name), "Base difficulty ID")
            path = _path(_literal(value, name), name)
            if difficulty is None or path is None or difficulty in charts:
                raise ValueError("difficulty_files contains an empty or duplicate difficulty or path.")
            charts[difficulty] = path
        values[name] = charts
    return values


def _configuration(archive, source, size, base_live_id):
    root_text = [info for info in archive.infolist() if "/" not in info.filename
                 and info.filename.casefold().endswith(".txt")]
    canonical = [info for info in root_text if info.filename.casefold() == _CONFIG_NAME]
    candidates = canonical or root_text
    if base_live_id is None:
        if not candidates:
            return None
        if len(candidates) == 1:
            tree, selected = _probe(archive, candidates[0])
            if not selected:
                return None
        else:
            tree = None
            if not any(_probe(archive, info)[1] for info in candidates):
                return None
        if tree is not None and selected == 1:
            base_values = [node.value for node in tree.body if isinstance(node, ast.Assign)
                           and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
                           and node.targets[0].id == _BASE]
            if (len(base_values) == 1 and isinstance(base_values[0], ast.Constant)
                    and _number(base_values[0].value, _BASE) is None):
                return None
        _check_reuse_directory(source, size)
    if len(archive.infolist()) > _MAX_MEMBERS:
        raise ValueError("The Live Addon reuse ZIP contains too many entries.")
    _files(archive)
    if len(candidates) > 1:
        raise ValueError("Choose one root modinstall.txt or a single root text config for reuse.")
    values = {}
    if candidates and candidates[0].file_size:
        data = _read(archive, candidates[0], _MAX_CONFIG)
        try:
            tree = ast.parse(data.decode("utf-8-sig"))
        except (UnicodeDecodeError, SyntaxError, ValueError, RecursionError) as error:
            raise ValueError("The reuse ZIP config must contain UTF-8 literal assignments.") from error
        values = _assignment_values(tree)
    archive_base = _number(values.pop(_BASE, None), _BASE)
    if archive_base is not None and base_live_id is not None and archive_base != base_live_id:
        raise ValueError("The selected base live ID differs from the reuse ZIP config.")
    base = base_live_id if base_live_id is not None else archive_base
    if base is None:
        raise ValueError("Choose a base live ID for this reuse ZIP.")
    config = {_BASE: base}
    charts = dict(values.pop("difficulty_files", None) or {})
    for field, value in values.items():
        if field in _NUMBERS:
            value = _number(value, field)
        elif field in _PATHS or field in _LEGACY_DIFFICULTIES:
            value = _path(value, field)
        elif field == "region":
            if value not in (None, "", "gl", "jp"):
                raise ValueError("region must be gl or jp.")
            value = value or None
        elif value is not None and (not isinstance(value, str) or len(value) > 512 or "\0" in value):
            raise ValueError(f"{field} must be a short text value.")
        if value is not None:
            if field in _LEGACY_DIFFICULTIES:
                charts[_LEGACY_DIFFICULTIES[field]] = value
            else:
                config[field] = value
    if charts:
        config["difficulty_files"] = charts
    return config


def read_reuse_config(zip_path, *, base_live_id=None) -> dict | None:
    """Return normalized reuse settings, or None for a regular Live Addon ZIP."""
    selected = _number(base_live_id, _BASE)
    with _open_zip(zip_path, forced=selected is not None) as (archive, source, size):
        return _configuration(archive, source, size, selected)


def _json_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("A replacement rhythm chart repeats a JSON field.")
    return result


def _bad_number(value):
    raise ValueError(f"A replacement rhythm chart contains {value}.")


def _json_float(value):
    parsed = float(value)
    if not math.isfinite(parsed):
        _bad_number(value)
    return parsed


def load_reuse_payloads(zip_path, config) -> dict:
    """Read and validate only the assets named by the normalized reuse config.

    "thumbnail" is {game: file}, because a Unity file is for one game and the other one's is made from it.
    "notes" say what that means for the user (unity_platforms).
    """
    if not isinstance(config, dict) or _BASE not in config:
        raise ValueError("Load the reuse ZIP config before reading its assets.")
    import mv_studio_native_assets as native

    with _open_zip(zip_path, forced=True) as (archive, source, size):
        if _configuration(archive, source, size, _number(config[_BASE], _BASE)) != config:
            raise ValueError("The reuse ZIP config changed before its assets were read.")
        files = _files(archive)
        total = 0

        def read(path, limit):
            nonlocal total
            info = files.get(path)
            if info is not None:
                total += info.file_size
            if total > _MAX_PAYLOADS:
                raise ValueError("The selected reuse ZIP payloads are too large together.")
            return _read(archive, info, limit)

        def audio(acb_field, awb_field):
            acb_path, awb_path = config.get(acb_field), config.get(awb_field)
            if acb_path is None:
                if awb_path is not None:
                    raise ValueError(f"Choose the ACB cue sheet for {awb_field}.")
                return None
            from webtools.core import cri_audio_decode as cri

            acb = read(acb_path, cri.MAX_ACB_BYTES)
            awb = read(awb_path, min(cri.MAX_AWB_BYTES, native.MAX_TIMELINE_BYTES)) if awb_path is not None else None
            return {"sheet": native.audio_cue(acb, awb), "acb": acb, "awb": awb}

        music = audio("music_file", "music_awb_file")
        preview = audio("music_sabi_file", "music_sabi_awb_file")
        thumbnail, notes = None, []
        if config.get("thumbnail_file") is not None:
            thumbnail = read(config["thumbnail_file"], native.MAX_JACKET_BYTES)
            if thumbnail.startswith(b"UnityFS\0"):
                from webtools.core.model_viewer import _preflight_bundle

                _preflight_bundle(thumbnail)
                thumbnail, notes = both(thumbnail)
            else:
                native.jacket_format(thumbnail)
                thumbnail = dict.fromkeys(NUMBERS, thumbnail)
        charts = {}
        chart_bytes = sum(files[path].file_size for path in config.get("difficulty_files", {}).values() if path in files)
        if chart_bytes > _MAX_CHART_PAYLOADS:
            raise ValueError("The replacement rhythm charts are too large together.")
        for difficulty, path in config.get("difficulty_files", {}).items():
            raw = read(path, _MAX_CHART)
            try:
                chart = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_json_object,
                                   parse_constant=_bad_number, parse_float=_json_float)
            except (ValueError, RecursionError) as error:
                raise ValueError("A replacement rhythm chart must be a readable JSON object.") from error
            if not isinstance(chart, dict):
                raise ValueError("A replacement rhythm chart must be a JSON object.")
            charts[difficulty] = chart
    return {"music": music, "preview": preview, "thumbnail": thumbnail, "charts": charts, "notes": notes}
