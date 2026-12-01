"""Read only the admitted original Camera1 executable profile and fixed text spans."""
from hashlib import sha256
from io import BytesIO
import json
import os
import struct

PREFIX = "STOCK_CAMERA1_IMAGE "
PREFERRED_TEXT = 0x100000000
TEXT_SIZE = 78315520
CATALYST_BUILD = (6, 0x000B0000, 0x000E0000, 0)
MAX_COMMAND_BYTES = 16 * 1024
EXPECTED_UUID = bytes.fromhex("10dff3f5cfc33be8aaaa3c38a99d1717")
PROFILES = {
    'camera1_reference': (94745664, '071607a0b7e4d4e080af68ce9ce7c84cf279bf8e73e70ec9dc8cf1f3be1cd4dd', 7008, '1348c9af9145b0263f64643003739134f3f7019b758526619b99f596fa583103'),
    'known_variant': (93141616, '0bfe3cdaf0357cf83d4c3e5179498530ec09ab3a2555cf052ec3056de76d7f3a', 7384, '14f94c9065e0491e5ff1d4f9093ffc39635785b54713d61a09e2e8d6e3ebadd4'),
}
WINDOWS = (
    (0x5e7f60, 32, '4fd655aa7acf8e8e218086ba854035902352804bd28541d90bfa04817f75244a'),
    (0x6fa65c, 8, 'c38937bcb2beb7c09e9c53044bde4b4117eb76bf52df427b991ba1432392624f'),
    (0x716238, 16, 'a8a4b6d5769ff1da73ee424c71335dffdf6970425f6f21d967da587af93fe386'),
    (0x716974, 80, '1066db97b3ccef3d1bae712679b5c9de104b524d3c6c4069111d25f2fc2f126e'),
    (0x776704, 72, '7a3154882b725d18bfa23963ecb234ef16b86d0045bdb93388454efe77e20ea1'),
    (0x776c9c, 20, '2a237a3fd02bf7b11e9c99d45d2ba57179ef967b17f4da8cdc7c9314e7e919b7'),
    (0x81498c, 24, '175476bb1c341a2e738f1dd81eb360af4dc5d0446b46f5b50895c07df763b552'),
    (0x840994, 16, '7aec28146108fe6957c583bd5cda3a8465198e202a66f695da6ec17f6f76eebe'),
    (0x862f78, 140, 'afcbb3d2b637a11ebe958b64e7540f172d4a5bb6f09b1b5f1d9738f90d620da6'),
    (0x863494, 212, 'd431741679384f660aa7be2b24a59506559815fbcdd11af710ea7d8a50d1db78'),
    (0x86aea0, 20, '602a3970a2227c1d78743fe3900440b0bf262e07380803b94eb600adc0955b0e'),
    (0x8ac15c, 76, 'c5a5120ba1a57945e9102987c05015068d25e0c3dc18a17d4e79a30d427b1aa7'),
    (0x8af25c, 80, '2a033601741c557483ce9dd2c7a6a2ad8db5354db6684b05f1a458e5e97a5f4b'),
    (0x8b0790, 56, '5ca91494e1e90dc86b1ec80eecf12020747ddaae09935595bbf2bf1d5bca3a64'),
    (0x8b0c48, 280, 'e7604a93eec575c8a8cb9b18ea90651fe8fe096e8a33ce130f2e4a6956ad8a3f'),
    (0x8b0e7c, 24, '84e3ad25b94da78180813725c16d0a5c8c780011cc606cfb35f5f69a54fa554c'),
    (0x8b1040, 260, '90a3e03ad2c51ee277edcc0a000266a96ae0b7dc18e74da463c1726db67bbcd9'),
    (0x8b1260, 164, 'c79e63d92ee24100cb1d9de1f27ccc5b05e07da5bbd256d6f770458f82aafa7c'),
    (0x8b9bd0, 12, '248cf97b5b299bc4cbb61ffb6b8745dff0cb201f07b7f0b25302151956a947b7'),
    (0x8b9ecc, 68, '335f9e5b206ebeb4ccdc8112b6e64020dba580e3ae2b1917efb5c913a85dce0a'),
    (0x8b9fa4, 40, '24806a907b079e60bc2d853ccf9d67f9f11cc77ff6582ac42cf3be8b42e39c45'),
    (0x8b9fa4, 40, '24806a907b079e60bc2d853ccf9d67f9f11cc77ff6582ac42cf3be8b42e39c45'),
    (0x8ba810, 112, 'ae319f320d8100daaa07f27f3ba77f11ccc211c0185c2ebdecb64082454283b5'),
    (0x8bac60, 136, '819bad40abdd8d090b9dd9ec9a91830bea7ddf8c64649f0e0823be7ff68bc856'),
    (0x8bac88, 96, '50b78831301076ebf270d8ff1d5f68e62d78439feac0bcdbaf30535c02f9ce39'),
    (0x8baccc, 28, '00e3912c023376b1b5da5f00bf49c53b58c3b610a3ea6a52dad6fdb7363b0225'),
    (0x8c0654, 52, '320ffdb6c7f394e2e79cc6758b5f5728ad1aa0c5087b0149bee1c28235cd7f63'),
    (0x8c0c4c, 668, '1bfc38cdfb98ac048098e0a4dcda101cfc05dc03c8fde3caea52690f90c5a5dc'),
    (0xa4ed60, 16, '56a27f88b7f95955234425fa11af4b0fa8e9e78e24fbae18195c0dab4a5cd1d0'),
    (0xa9ec00, 24, 'c4c9d4577c4d067456ca54f3249438e3621ed8cacb7afddf15f85503ce90b73c'),
    (0xa9ece8, 20, '479eaedc3f1b83b8c2dd953e5e3546cc98f5a65db9d8b8cd535e3a11715c86a9'),
    (0xaa2dac, 56, 'c9d7be4ca241e9a28c333cd708e5de12841bb4331c2981a188025a111fe1be46'),
    (0xaa4a5c, 20, 'fbca041ed5a50f9dd6a4782099b8710b0ab08769b5ea9b1e01b230bea0db74ae'),
    (0x397c744, 108, 'ff55fa0ad312a2e7648bc7a77d047511925722f71500712b98cc86ffbdc5a0f1'),
)

SOURCE_FIELDS = {"header_match", "code_windows_match", "whole_executable_match"}
LOADED_FIELDS = {"header_match", "code_windows_match", "stopped_identity_stable", "camera1_profile_supported"}
SOURCE_STATES = {"not_reached", "source_unavailable", "source_layout_unrecognized",
                 "source_size_unrecognized", "source_header_unrecognized", "source_code_differs",
                 "source_digest_unrecognized", *PROFILES}
LOADED_STATES = {"not_reached", "source_profile_unrecognized", "wrong_stopped_game", "known_text_range_unverified",
                 "read_unavailable", "loaded_header_unrecognized", "loaded_code_differs", *PROFILES}
CONVERTED_SUCCESS = "converted_image_verified"
CONVERTED_DRIFT = "converted_image_verified_launch_drift"
CONVERTED_STATES = (LOADED_STATES - PROFILES.keys()) | {CONVERTED_SUCCESS, CONVERTED_DRIFT, "converted_receipt_unverified"}


def status(name, fields, **values):
    return {"status": name, **{key: values.get(key) is True for key in fields}}


def sanitize(value, states, fields):
    keys = {*fields, "status"}
    if (not isinstance(value, dict) or set(value) != keys or not isinstance(value["status"], str)
            or value["status"] not in states or not all(type(value[key]) is bool for key in fields)):
        return status("not_reached", fields)
    return {key: value[key] for key in keys}


def public_source(value):
    row = sanitize(value, SOURCE_STATES, SOURCE_FIELDS)
    name = row["status"]
    header = row["header_match"]
    windows = row["code_windows_match"]
    whole = row["whole_executable_match"]
    if name in PROFILES:
        valid = header and windows and whole
    elif name == "source_header_unrecognized":
        valid = not header and not whole
    elif name == "source_code_differs":
        valid = header and not windows and not whole
    elif name == "source_digest_unrecognized":
        valid = header and windows and not whole
    elif name == "source_size_unrecognized":
        valid = not whole
    else:
        valid = not (header or windows or whole)
    if not valid:
        return status("not_reached", SOURCE_FIELDS)
    return row


def public_loaded(value):
    row = sanitize(value, LOADED_STATES, LOADED_FIELDS)
    exact = row["status"] in PROFILES
    core = row["header_match"] and row["code_windows_match"] and row["stopped_identity_stable"]
    if exact != core or row["camera1_profile_supported"] != (row["status"] == "camera1_reference"):
        return status("not_reached", LOADED_FIELDS)
    return row


def mapped_source_header(stream, file_size, *, catalyst=False):
    """Read a bounded thin ARM64 header and check the original UUID and file-backed text map."""
    stream.seek(0)
    fixed = stream.read(32)
    if len(fixed) != 32 or file_size < TEXT_SIZE:
        return None
    magic, cpu, subtype, file_type, count, length, *_ = struct.unpack("<8I", fixed)
    if ((magic, cpu, subtype, file_type) != (0xFEEDFACF, 0x100000C, 0, 2)
            or not 0 < count <= 512 or not 8 * count <= length <= MAX_COMMAND_BYTES):
        return None
    commands = stream.read(length)
    if len(commands) != length:
        return None
    offset = 0
    uuids = []
    text = []
    builds = []
    for _ in range(count):
        if offset + 8 > length:
            return None
        command, size = struct.unpack_from("<II", commands, offset)
        if size < 8 or size % 8 or offset + size > length:
            return None
        if command == 0x1B:
            if size != 24:
                return None
            uuids.append(commands[offset + 8:offset + size])
        elif catalyst and command == 0x32:
            if size != 24:
                return None
            builds.append(struct.unpack_from("<4I", commands, offset + 8))
        elif command == 0x19:
            if size < 72 or size != 72 + 80 * struct.unpack_from("<I", commands, offset + 64)[0]:
                return None
            if commands[offset + 8:offset + 24].rstrip(b"\0") == b"__TEXT":
                text.append(struct.unpack_from("<4Q2I", commands, offset + 24))
        offset += size
    if (offset != length or uuids != [EXPECTED_UUID]
            or text != [(PREFERRED_TEXT, TEXT_SIZE, 0, TEXT_SIZE, 5, 5)]
            or (catalyst and builds != [CATALYST_BUILD])):
        return None
    return fixed + commands


def inspect_source(stream, file_size, extracted_sha):
    """Measure fixed Camera1 windows even if this authenticated original lacks a strict profile."""
    header = mapped_source_header(stream, file_size)
    if header is None or any(not len(header) <= offset < offset + length <= TEXT_SIZE
                             for offset, length, _ in WINDOWS):
        return status("source_layout_unrecognized", SOURCE_FIELDS)

    windows_match = True
    for offset, length, expected in WINDOWS:
        stream.seek(offset)
        window_matches = sha256(stream.read(length)).hexdigest() == expected
        windows_match = windows_match and window_matches

    header_key = (len(header), sha256(header).hexdigest())
    candidates = {name: pins for name, pins in PROFILES.items() if pins[0] == file_size}
    header_matches = {name for name, pins in PROFILES.items() if pins[2:] == header_key}
    found = next((name for name in candidates if name in header_matches), None)
    if found is None:
        why = "source_header_unrecognized" if candidates else "source_size_unrecognized"
        return status(why, SOURCE_FIELDS, header_match=bool(header_matches) and not candidates,
                      code_windows_match=windows_match)
    if not windows_match:
        return status("source_code_differs", SOURCE_FIELDS, header_match=True)
    match = extracted_sha == candidates[found][1]
    return status(found if match else "source_digest_unrecognized", SOURCE_FIELDS,
                  header_match=True, code_windows_match=True, whole_executable_match=match)


def verified_main(verification, candidate_sha):
    with (verification / "playcover-install-verification.json").open("rb") as receipt:
        raw = receipt.read(4 * 1024 * 1024 + 1)
    if len(raw) > 4 * 1024 * 1024:
        raise ValueError("oversized bundle verification receipt")
    verified = json.loads(raw)
    main = verified["macho_files"]["global"]
    if (verified["status"] != "PASS_PLAYCOVER_READONLY_VERIFICATION"
            or verified["candidate_sha256"] != candidate_sha
            or verified["original_source_control"] is not True
            or main["original_code_data_preserved"] is not True):
        raise ValueError("original main verification unavailable")
    return verified, main


def valid_sha(value):
    return isinstance(value, str) and len(value) == 64 and all(x in "0123456789abcdef" for x in value)


def prelaunch_source_report(verification, candidate_sha):
    unavailable = status("source_unavailable", SOURCE_FIELDS)
    try:
        _, original_main = verified_main(verification, candidate_sha)
        extracted_sha = original_main["camera1_original_sha256"]
        if not valid_sha(extracted_sha):
            return unavailable
        with (verification / "candidate-macho" / "global").open("rb") as stream:
            original = os.fstat(stream.fileno())
            result = inspect_source(stream, original.st_size, extracted_sha)
            latest = os.fstat(stream.fileno())
            if (original.st_size, original.st_mtime_ns) != (latest.st_size, latest.st_mtime_ns):
                return unavailable
            return result
    except (KeyError, OSError, ValueError, TypeError):
        return unavailable


def descriptor_stamp(st):
    return [st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns]


def converted_installed_digest(installed, command_end, verified_identity):
    """Compute the verifier's ordinary installed SHA and capped header from the same open file."""
    requested = command_end if type(command_end) is int and 32 <= command_end <= 32 + MAX_COMMAND_BYTES else 0
    with installed.open("rb") as stream:
        initial = descriptor_stamp(os.fstat(stream.fileno()))
        prefix = stream.read(requested)
        digest = sha256(prefix)
        while block := stream.read(1024 * 1024):
            digest.update(block)
        stable = initial == verified_identity == descriptor_stamp(os.fstat(stream.fileno()))
    value = digest.hexdigest()
    if not stable or not requested or len(prefix) != requested:
        return value, {}
    header = mapped_source_header(BytesIO(prefix), initial[2], catalyst=True)
    if header is None or len(header) != requested:
        return value, {}
    return value, {"camera1_converted_header": {"length": requested, "sha256": sha256(header).hexdigest(),
                                               "installed_sha256": value, "file_identity": initial}}


def pin_shape(length, sha):
    return type(length) is int and 32 <= length <= 32 + MAX_COMMAND_BYTES and valid_sha(sha)


def same_run_converted_pin(folder, candidate_sha, app):
    """Only the private original-control pre/post receipts can nominate a converted header."""
    try:
        if not valid_sha(candidate_sha) or folder is None:
            return None
        canonical = app.resolve(strict=True)
        executable = canonical / "global"
        if executable.resolve(strict=True) != executable:
            return None
        observations = []
        for phase in ("install-verification", "post-gui-install-verification"):
            verified, main = verified_main(folder / phase, candidate_sha)
            item = main["camera1_converted_header"]
            length, sha = item["length"], item["sha256"]
            digest = main["installed_sha256"]
            if (verified["installed_app"] != str(canonical) or main["platform"] != "Mac Catalyst"
                    or not valid_sha(digest) or digest != item["installed_sha256"]
                    or not pin_shape(length, sha) or not isinstance(item["file_identity"], list)
                    or len(item["file_identity"]) != 5 or any(type(value) is not int for value in item["file_identity"])):
                return None
            observations.append((digest, item))
        if item["file_identity"] != descriptor_stamp(executable.stat()):
            return None
        return length, sha, observations[0] != observations[1]
    except (AttributeError, KeyError, OSError, TypeError, ValueError):
        return None


def public_converted(value):
    row = sanitize(value, CONVERTED_STATES, LOADED_FIELDS)
    complete = row["header_match"] and row["code_windows_match"] and row["stopped_identity_stable"]
    if (row["camera1_profile_supported"] or complete != (row["status"] in {CONVERTED_SUCCESS, CONVERTED_DRIFT})
            or (row["code_windows_match"] and not complete)
            or (row["status"] in {"not_reached", "source_profile_unrecognized", "converted_receipt_unverified"}
                and (row["header_match"] or row["stopped_identity_stable"]))):
        return status("not_reached", LOADED_FIELDS)
    return row


def stopped_converted_report(lldb, process, expected_pid, source, pin, base, text_size):
    if not public_source(source)["code_windows_match"]:
        return status("source_profile_unrecognized", LOADED_FIELDS)
    if (not isinstance(pin, (list, tuple)) or len(pin) != 3 or not pin_shape(*pin[:2])
            or type(pin[2]) is not bool):
        return status("converted_receipt_unverified", LOADED_FIELDS)
    name = CONVERTED_DRIFT if pin[2] else CONVERTED_SUCCESS
    return stopped_image(lldb, process, expected_pid, name, *pin[:2], base, text_size)


def stopped_loaded_report(lldb, process, expected_pid, source, base, text_size):
    """Only called inside the original same-user attach, with its verified module."""
    source = public_source(source)
    name = source["status"]
    if name not in PROFILES or not all(source[key] for key in SOURCE_FIELDS):
        return status("source_profile_unrecognized", LOADED_FIELDS)
    _, _, header_length, header_sha = PROFILES[name]
    return stopped_image(lldb, process, expected_pid, name, header_length, header_sha, base, text_size)


def stopped_image(lldb, process, expected_pid, name, header_length, header_sha, base, text_size):
    if (type(base) is not int or base <= 0 or base % 4096 or type(text_size) is not int or text_size != TEXT_SIZE
            or base + text_size >= 1 << 48
            or any(not header_length <= offset < offset + length <= text_size for offset, length, _ in WINDOWS)):
        return status("known_text_range_unverified", LOADED_FIELDS)

    def stop():
        if (not process.IsValid() or process.GetProcessID() != expected_pid or process.GetState() != lldb.eStateStopped):
            return None
        value = process.GetStopID()
        return value if type(value) is int and value > 0 else None

    class ChangedStop(Exception):
        pass

    try:
        initial = stop()
        if initial is None:
            return status("wrong_stopped_game", LOADED_FIELDS)

        def read(offset, length):
            if stop() != initial:
                raise ChangedStop()
            error = lldb.SBError()
            data = process.ReadMemory(base + offset, length, error)
            if stop() != initial:
                raise ChangedStop()
            if not error.Success() or not isinstance(data, (bytes, bytearray)) or len(data) != length:
                raise OSError("bounded read unavailable")
            return data

        if sha256(read(0, header_length)).hexdigest() != header_sha:
            return status("loaded_header_unrecognized", LOADED_FIELDS, stopped_identity_stable=True)
        for offset, length, expected in WINDOWS:
            if sha256(read(offset, length)).hexdigest() != expected:
                return status("loaded_code_differs", LOADED_FIELDS, header_match=True, stopped_identity_stable=True)
        return status(name, LOADED_FIELDS, header_match=True, code_windows_match=True, stopped_identity_stable=True,
                      camera1_profile_supported=name == "camera1_reference")
    except ChangedStop:
        return status("wrong_stopped_game", LOADED_FIELDS)
    except (AttributeError, OSError, TypeError, ValueError, RuntimeError):
        return status("read_unavailable", LOADED_FIELDS)
