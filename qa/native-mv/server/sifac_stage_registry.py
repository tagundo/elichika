"""The committed SIFAC stage registry (data/sifac_stage_registry.json) and the stage data root it is read against.

The registry names, per stage, the stage PAC, the picker stage, the stage ledger, the palette rule and the compose
options; and the shared inputs of the compose (character params, laser texture, PS4 shader archive, the SIFAS stock
templates, the skin template). Every path in it is relative to the stage data root and every file is pinned by sha256,
so the committed file holds no host path. The data root is the host file's "stageDataRoot", else the environment
variable SIFAC_STAGE_DATA_ROOT.

config_entry() turns one registry stage into the "stage" entry of a port_song config: absolute paths under the data
root (each checked against its pin), the song's controller palette from the palette rule, and the compose command
(sifac_stage_compose.py of this checkout) with its composeArgs.
"""

import json
import os
from hashlib import sha256
from pathlib import Path, PurePosixPath
import re

SCHEMA = "sifac-stage-registry/1"
REGISTRY = Path(__file__).resolve().parent / "data/sifac_stage_registry.json"
COMPOSE = Path(__file__).resolve().with_name("sifac_stage_compose.py")
DATA_ROOT_HOST_KEY = "stageDataRoot"
DATA_ROOT_ENV = "SIFAC_STAGE_DATA_ROOT"
FILE_ROLES = ("characterParams", "laserBeamTexture", "envPrograms", "stockStage", "stockStageShader", "stockStageCube",
              "stockLaserShader", "skinTemplate")
PALETTE_RULES = ("centre-member",)
NO_PALETTE = "none"
TAKE_STORAGE = ("auto", "unrolled", "stored")
PROFILES = ("r18c",)
# prepare_stage keywords that belong to one song, never to a stage entry's engineOptions (every song on the stage).
PER_SONG_ENGINE_KEYWORDS = frozenset({"engine_song"})
_SHA256 = re.compile(r"[0-9a-f]{64}")
_STAGE_ID = re.compile(r"st\d{3}")


class RegistryError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise RegistryError(message)


def file_sha256(path):
    digest = sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _check_file_entry(entry, label):
    require(isinstance(entry, dict) and isinstance(entry.get("path"), str) and _SHA256.fullmatch(entry.get("sha256", "")),
            f"stage registry: {label} needs a relative path and a sha256")
    path = PurePosixPath(entry["path"])
    require(not path.is_absolute() and ".." not in path.parts and "\\" not in entry["path"],
            f"stage registry: {label} path {entry['path']!r} must stay inside the data root")


def load(path=None):
    """The registry document, checked: schema, relative pinned paths, known rules and profiles."""
    path = REGISTRY if path is None else Path(path)
    registry = json.loads(Path(path).read_text(encoding="utf-8"))
    require(registry.get("schema") == SCHEMA, f"{path}: not a {SCHEMA} stage registry")
    files = registry.get("files", {})
    require(set(files) == set(FILE_ROLES), f"stage registry: files must be exactly {list(FILE_ROLES)}")
    for role, entry in files.items():
        _check_file_entry(entry, role)
    for stage_id, entry in registry.get("stages", {}).items():
        require(_STAGE_ID.fullmatch(stage_id), f"stage registry: stage id {stage_id!r} is not stNNN")
        _check_file_entry(entry.get("pac"), f"{stage_id} pac")
        if entry.get("ledger") is not None:
            _check_file_entry(entry["ledger"], f"{stage_id} ledger")
        else:
            require(entry.get("ledgerMissing"), f"stage registry: {stage_id} has no ledger and no ledgerMissing reason")
        require(type(entry.get("pickerStage")) is int, f"stage registry: {stage_id} pickerStage must be an int")
        require(entry.get("palette") in PALETTE_RULES, f"stage registry: {stage_id} palette rule must be one of "
                                                        f"{PALETTE_RULES}")
        compose = entry.get("compose", {})
        require(compose.get("profile") in PROFILES, f"stage registry: {stage_id} compose profile must be one of "
                                                    f"{PROFILES}")
        require(compose.get("takeStorage", "auto") in TAKE_STORAGE,
                f"stage registry: {stage_id} takeStorage must be one of {TAKE_STORAGE}")
        cube = compose.get("cubeLookup")
        require(cube is None or set(cube) == {"probeMaterial", "sourceCube"},
                f"stage registry: {stage_id} cubeLookup needs probeMaterial and sourceCube")
        engine = compose.get("engineOptions", {})
        require(isinstance(engine, dict) and set(engine) <= {"prepareStage"}
                and all(isinstance(item, dict) for item in engine.values()),
                f"stage registry: {stage_id} engineOptions must be an object with a prepareStage object")
        per_song = sorted(set(engine.get("prepareStage", {})) & PER_SONG_ENGINE_KEYWORDS)
        require(not per_song, f"stage registry: {stage_id} engineOptions {per_song} are per-song prepare_stage "
                              "keywords (engine_song checks the song's own scene BTL and score PAC sha256), so they "
                              "cannot apply to every song on a stage; see sifac_stage_compose.py, Engine options")
    for group, stage_id in registry.get("groupDefaults", {}).items():
        require(group == "about" or stage_id in registry.get("stages", {}),
                f"stage registry: the {group} default {stage_id} is not registered")
    return registry


def data_root(host=None, environ=None):
    """The stage data root: the host file's stageDataRoot, else $SIFAC_STAGE_DATA_ROOT."""
    environ = os.environ if environ is None else environ
    value = (host or {}).get(DATA_ROOT_HOST_KEY) or environ.get(DATA_ROOT_ENV)
    require(value, f"no stage data root: set the host file's {DATA_ROOT_HOST_KEY!r} or ${DATA_ROOT_ENV}")
    root = Path(value).resolve()
    require(root.is_dir(), f"the stage data root {root} is not a directory")
    return root


def resolve_file(root, entry, label):
    """The absolute path of a registry file entry under the data root, checked against its pin."""
    path = Path(root) / entry["path"]
    require(path.is_file(), f"stage data root {root}: {label} {entry['path']} is missing")
    found = file_sha256(path)
    require(found == entry["sha256"], f"stage data root {root}: {label} {entry['path']} has sha256 {found}, not the "
                                      f"registry pin {entry['sha256']}")
    return path


def stage(registry, stage_id):
    require(stage_id in registry["stages"], f"stage {stage_id} is not in the stage registry")
    return registry["stages"][stage_id]


def default_stage(registry, group):
    """The registry's default stage of a song group (inventory music_row.group: "mu's", "Aqours", "Saint Snow")."""
    defaults = {key: value for key, value in registry.get("groupDefaults", {}).items() if key != "about"}
    require(group in defaults, f"the stage registry has no default stage for the group {group!r}")
    return defaults[group]


CONTROLLER_STAND_IN_RULE = (
    "controller palette stand-in (decision made for the user 2026-12-12, recorded as a stand-in, not a source value): "
    "a SIFAS MV has no SIFAC player / controller member, so a cue that reads the gameplay controller palette (colour "
    "code 1: an op 2xx activation's commanded code on st101-st112, the record's authored materialPalette selectorMode "
    "on st001-st019) reads the song's centre member: the source's centre position where the port has one (solo: the "
    "singer; odd member count: the middle slot, D07 / D09 (ga), the centre of the formation rule), else slot 1 (an "
    "even member count has no centre: s_music_datas holds no decoded centre field). The palette index is that "
    "member's SIFAC chara id (character_params.bin: mu's 1-9, Aqours 11-19, Saint Snow 21-22). So no song is "
    "refused for a controller cue; port_song P1 records the reads and P12 ledgers them as this stand-in")


def palette(rule, slots):
    """(palette, receipt) of a palette rule for a song's slots (SIFAC chara ids in slot order).

    centre-member (D07 ga, D09 ga, CONTROLLER_STAND_IN_RULE): the centre member's chara id twice; solo = the singer,
    odd count = the middle slot, even count = no centre, so slot 1 stands in (receipt "standIn": True)."""
    require(rule in PALETTE_RULES, f"unknown palette rule {rule!r}")
    require(slots and all(type(chara) is int and chara > 0 for chara in slots), f"bad member slots {slots!r}")
    if len(slots) % 2 == 0:
        return [slots[0], slots[0]], {"rule": rule, "centre": slots[0], "slot": 1, "standIn": True,
                                      "reason": "even member count: no centre, slot 1 stands in "
                                                "(CONTROLLER_STAND_IN_RULE)"}
    slot = len(slots) // 2
    return [slots[slot], slots[slot]], {"rule": rule, "centre": slots[slot], "slot": slot + 1}


def config_entry(registry, stage_id, *, root, slots, tools, python, registry_path=None, take_storage=None,
                 engine_options=None):
    """The port_song config "stage" entry of one registry stage for one song.

    tools: the verified tool trees (sifac_port_tools.resolve); python: the interpreter the compose runs under.
    A stage without a ledger is refused: port_song P1 (the controller palette cues) and P12 (the stage library rows)
    read it. The compose itself (sifac_stage_compose.py) needs no ledger, so it can still run on such a stage, e.g.
    for the prepare_stage receipt the ledger generator needs."""
    entry = stage(registry, stage_id)
    require(entry.get("ledger") is not None,
            f"{stage_id} has no stage ledger, which port_song P1 and P12 read: {entry.get('ledgerMissing')}")
    compose = entry["compose"]
    pac = resolve_file(root, entry["pac"], f"{stage_id} stage PAC")
    stock = resolve_file(root, registry["files"]["stockStage"], "stock stage")
    for role in FILE_ROLES:
        resolve_file(root, registry["files"][role], role)
    ledger = resolve_file(root, entry["ledger"], f"{stage_id} stage ledger")
    values, palette_receipt = palette(entry["palette"], slots)
    storage = take_storage or compose.get("takeStorage", "auto")
    engine = compose.get("engineOptions", {}) if engine_options is None else engine_options
    args = ["--stage", stage_id, "--registry", str(Path(registry_path or REGISTRY).resolve()), "--data-root", str(root),
            "--modtools", tools["modtools"], "--noesis-tools", tools["noesisTools"], "--python", str(python),
            "--take-storage", storage]
    if engine:
        args += ["--engine-options", json.dumps(engine, sort_keys=True, separators=(",", ":"))]
    return {"id": stage_id, "pac": str(pac), "pacSha256": entry["pac"]["sha256"], "compose": str(COMPOSE),
            "composeArgs": args, "palette": values, "paletteRule": palette_receipt,
            "pickerStage": entry["pickerStage"], "stockStage": str(stock), "ledger": str(ledger),
            "ledgerSha256": entry["ledger"]["sha256"]}
