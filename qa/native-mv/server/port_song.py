"""port_song: build one SIFAC song as a SIFAS MV base port (.sifasmv), end to end, from source bytes only.

usage: python3 -I -B port_song.py --song ID --stage stNNN --host HOST.json [--stages STAGES.json] WORK_DIR [options]
       python3 -I -B port_song.py CONFIG.json WORK_DIR [options]
options: [--until STEP] [--force STEP ...] [--repro-against OTHER_WORK] [--neighbour-pack PACK ...]
         [--face-profile base|qa|off (with --song)]

With --song the config is derived from the source inventory (sifac_port_config.derive: every song value comes from the
inventory or the source tables, host paths from HOST.json, the stage entry from the stage registry, default the
committed sifac_stage_registry.json read against the host's stage data root, the tools from sifac_port_tools: this
checkout, its gitlinked ModTools and the pinned noesis tools) and written to WORK/config.json; the inputs are streamed
out of the supplied ZIPs into the fresh directory <host dataRoot>/<ID>/<WORK name> (step PI).

Steps (PLAN.txt section 2; each writes WORK/steps/<step>.json and one line of WORK/timing.jsonl with start/end UTC):
  PI  intake      (derived configs) the song PACs from live.zip, the audio and rest models from the research ZIP, each
                  checked against the inventory sha256 where it has one; a cue of ACB port 'MUSIC' instead has its
                  entry cut unchanged out of the base sound/music.awb (sifac_port_config.music_awb_entry)
  P0  source      s_music_datas row (cast, clock, group), refusals, song PAC hashes against the inventory, flatten the
                  song PACs into WORK/src (untrusted bytes: parsed only, never executed); the chart SCD is found
                  by the eboot's name rule with the port's choice of variant 00 and channel 1 (the retail default;
                  the eboot reads both at run time): sifac_port_source.chart_score, score_<id>_00 and _ch1 in
                  score.pac. A config that names "score" must name that one. A group 1/2 song (Aqours / Saint Snow)
                  then gets the cheap unit compile check on the stage PAC (stage_static.UNIT_CHECK_RULE): a song
                  whose stage cue program does not compile is refused here, before the heavy steps
  P2  stock       template rule (sifac_port_stock.template_for; a group song: rule A-2, sifac_port_template_pick, see
                  group_template), default suit per slot member, verified stock packs (template Timeline, template
                  bodies, suit models), retarget skeleton per member
  P6  audio       prepare_sifac_song_audio (template cue = the matched SIFAS song's sheet, else the template live's)
                  and the chorus sheet music_<id>_SABI (PREVIEW_RULE: the same live's stock chorus sheet is the format
                  and length template; the start is the source preview window candidate s_music_datas +0x114, gap
                  G7, ledgered approximated). P9 registers it as chorus_bgm_path with its packs in main, as stock
                  lives and every device-proven pack have it: the MV screen plays it before the song is downloaded
  P3  motion      per member: Blender sifac_anim_retarget (--start = clock, audio extent, source stage placement,
                  --drop-unbound-tracks: a track whose bone the slot's rest model lacks is skipped and named in the
                  result, bodies[].droppedTracks; P12 ledgers each as dropped, sifac_port_motion_rows) then
                  sifac_anim_to_bundle (the converter's node-scaling gate); the 250 MB .anim is hashed and deleted
  P7  timeline    solo: prepare_sifac_solo_timeline (camera, lips, duration), then the MemberScale detach; group (more
                  than one slot): sifac_port_group_timeline on the template with the same member count (camera, one
                  lip lane per slot, every donor muted, the stage slot kept for P1, MemberScale detached). A template
                  without exactly one /StageEffect/Expert/Control/ stage slot is refused (NoStageSlotError); 10015
                  first gets its stage slot (sifac_port_template_pick.ready_template, decision D13 (나)). Both
                  forms need the noesis tools of the codex/sifac-group-stage-placement lineage (NOESIS_LINEAGE or
                  later): require_noesis_lineage refuses any other tools tree before P7 runs.
                  Lips (LIP_RULE, on unless config "lipContext": false): every slot's cues are calibrated with the
                  committed context profile data/sifac_lip_context.json (sifac_port_lips; previous / next phoneme
                  cells learned once from the SIFAS MVs of the shared songs) -> WORK/p7-lips.json; a slot whose
                  calibration fails gets the plain cues and a ledger row. Face (FACE_RULE, sifac_port_face, profile
                  "base" unless config "face" or --face-profile says otherwise): F0 zeroes every template Eye and
                  spare mouth clip (the client ignores their mute), then the chara BTLB blinks, timer blinks, op 10
                  eye expressions (data/sifac_face_map.json carriers) and gaze go on the Member<k> Eye/Gaze lanes,
                  each lane grown by copies of its own clip until every cue has a clip (GROW_RULE; the MV install
                  check's face copy rule) -> WORK/p7-face.json; a slot whose face fails gets no face cue and a
                  ledger row. Then, for solo and group ports
                  (sifac_port_effects.P7_RULE): every direct child of a StageEffect / MemberEffect / PropEffect
                  quality category group the port does not fill is detached (the client's LiveQualityOperator
                  overrides their mutes), and the root gets FixedLength = the song length (p7-effects.json)
  P1  stage       the op 60 stage brightness gate (every played value 100), then the selected stage library's compose
                  command on this song's BTLB / score / Timeline / camera / clock; the controller palette reads are
                  recorded (CONTROLLER_RULE: colour code 1 reads the centre member, a stand-in P12 ledgers)
  P9  register    a fresh GL fixture with the song registered (sifac_port_register.build_fixture); member rows from
                  the template's live_member_mapping_id, formation by sifac_port_formation (the middle slot is the
                  centre, the other slots take the template rows on the side of their P3 source median X,
                  card_position = position; warnings are ledgered); the neutral stage-effect shell of every hand-made
                  pack replaces the template song's effect under a per-song key (sifac_port_effects.SHELL_RULE)
  P10 pack        build_mv_song_pack.build_package (--stage-pac --shared-directional, node-scaling proof required)
  P12 ledger      sifac_port_rows + sifac_port_ledger (every enumerated source record has one state and a reason),
                  with the rows of sifac_port_effects (detached donors, length, stage effect, the scene flare
                  and focus ranges) and of FOLDER_TIMELINE_RULE (D16, 1370)
  P11 gates       G-NS (pinned fixed gate), G-SM, G-LIGHT, G-LEDGER, G-SIZE, G-FX, G-INSTALL, G-LIPS (when P7
                  calibrated the lips), G-FACE -> WORK/gates.json; the MV install check (mv_studio_native_assets.
                  _validate_timeline of the shipped Timeline against WORK/cache/timeline.unity3d) runs once and feeds
                  G-INSTALL's "timeline" scenario and G-FACE (f);
                  G-INSTALL first installs every --neighbour-pack (other songs' ports on the same stage; the bulk
                  driver passes its latest ones), so a pack that cannot sit beside them fails here
A step whose receipt matches its inputs digest and whose outputs still hash the same is skipped (resume).
--repro-against OTHER_WORK (G-REPRO) compares this run's pack and ledger with another clean run of the same config
and writes WORK/repro.json.
A group song's P1 compose must run under stage_compose_slot.py (the stage registry's compose script does that), so
the stage clip goes to the template's own stage slot instead of the 12035 pins. P1 refuses a group song whose registry
compose script does not name stage_compose_slot.py, and, after the compose, one whose logs (p1.log, p1/compose.log)
hold no stage slot line from it or a slot other than P7's. The registry's compose is sifac_stage_compose.py (it sets the
slot with stage_compose_slot.set_stage_slot); P1 runs it with the registry entry's composeArgs before the song's
arguments.
Temporary files (WORK_TMP_RULE): while the steps run, TMPDIR and tempfile's directory are WORK/tmp, and run_trusted
passes that TMPDIR on, so every temporary file of a step (the P9 audio decode check, P6's decoded and resampled
soundtrack, the P1 compose) lands on the disk the step disk guard checks, not on the host's TMPDIR.
"""

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

SCHEMA = "sifac-port-song/1"
STEPS = ("PI", "P0", "P2", "P6", "P3", "P7", "P1", "P9", "P10", "P12", "P11")
SOURCE_NAMES = ("lyrics", "camera", "stageBtlb")  # named by the config; the chart SCD is found by P0
# Rule versions in the step inputs: a WORK whose receipt was made under an older rule runs the step again.
P0_RULE = ("chart: sifac_port_source.chart_score (score_<id>_00 + _ch1 in score.pac), receipt 'score'; group 1/2: "
           "the unit compile check on the stage PAC (stage_static.UNIT_CHECK_RULE), receipt 'unitCheck'")
P9_RULE = ("rows: template m_live.live_member_mapping_id; formation: sifac_port_formation "
           "sifac-port-formation/1; menu row: the stage registry's picker stage; deck: sifac-port-deck/1 (the "
           "template's three-row stock m_live_mv deck, picker first); profile: sifac-port-profile/2 (unit, deck "
           "name and credit from the song's cast, not the template); stage key: sifac-port-stage-key/2 (one "
           "mvstage_ key per song); audio: sifac-port-preview/1 (a music_<id>_SABI chorus sheet in main); display: "
           "sifac-port-display/1 (one m_live.display_order per song), donor-cleanup/1")
# P2's rule version is in a group song's inputs only: the solo template rule is unchanged, so a solo WORK resumes.
P2_RULE = "template: group rule A-2 (sifac_port_template_pick/1), debug lives excluded (D12), 10015 stage slot (D13)"
# P12: a WORK ledgered before the compose rule rows (0200 and 0220 of bulk 2026-12-12 composed stored takes) gets them
# when P12 runs again. A song whose compose took neither decision gets the same ledger bytes, so its P11 resumes.
P12_RULE = ("rows: sifac_port_compose_rows (song:<id>/stage/takeStorage when the takes were stored, "
            "song:<id>/stage/nearFade/<node>/preroll per PREROLL_RULE node, song:<id>/stage/engine/* engine rule "
            "rows); sifac_port_rows SUCCESS_ENDING_ROWS; sifac_port_unit_rows engine latch states and gap rows")
# The chorus (preview) sheet. Every stock MV live and every device-proven pack (0540 R29, 0550 R6, Susume R19, Daring
# R18c) has chorus_bgm_path = '<sheet>_SABI' with its packs in main; the first port_song packs had chorus_bgm_path =
# bgm_path, whose packs are only in music:<live> (not downloaded when the MV screen opens).
# P7 lips and face (1212): rule versions in the P7 inputs, so a WORK made before them runs P7 (and every later step)
# again. The rule texts live with their modules (sifac_port_lips.RULE, sifac_port_face.RULE).
LIP_RULE = "sifac_port_lips (context-calibrated lips per slot, plain-cue fallback per slot)"
FACE_RULE = ("Eye variants 99/101 via standard carriers and release-only tails v1. "
             "sifac_port_face (F0 donor eye/lip zero, blinks, timer blinks, op 10 expressions, gaze; Eye/Gaze lanes "
             "grown by copies of their own clip, trim only where a lane cannot grow; per-slot fallback)")
# P11: the MV install check of the shipped Timeline (G-INSTALL "timeline", G-FACE (f)); registration (P9) allows 60 s.
INSTALL_CHECK_SECONDS = 120
PREVIEW_RULE = ("sifac-port-preview/1: music_<id>_SABI cut from the song at the source preview window candidate "
                "(s_music_datas +0x114 start, microseconds; gap G7), stock _SABI of the audio template live as the "
                "format and length template; chorus_bgm_path = that sheet, packs in main")


class PortError(RuntimeError):
    pass


def check(condition, message):
    if not condition:
        raise PortError(message)


def utc():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def file_sha256(path):
    digest = sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)


class Run:
    def __init__(self, config, work, force=(), neighbours=(), *, bulk_inputs=None):
        self.bulk_inputs = bulk_inputs
        self.config, self.work, self.force = config, Path(work), set(force)
        self.neighbours = [Path(path).resolve(strict=True) for path in neighbours]  # G-INSTALL neighbour packs
        self.work.mkdir(parents=True, exist_ok=True)
        (self.work / "steps").mkdir(exist_ok=True)
        self.timing = self.work / "timing.jsonl"
        self.state = {}

    def path(self, *parts):
        return self.work.joinpath(*parts)

    def disk_guard(self):
        free = shutil.disk_usage(self.work).free
        floor = int(self.config.get("diskFloorBytes", 3 << 30))
        check(free >= floor, f"Free disk {free >> 20} MiB is below the floor {floor >> 20} MiB; clean up first.")
        return free

    def step(self, name, inputs, outputs, function):
        """Run (or resume) one step. inputs: {label: path or value}; outputs: [paths relative to WORK]."""
        digest_inputs = {key: (file_sha256(value) if isinstance(value, Path) and value.is_file() else
                               str(value)) for key, value in sorted(inputs.items())}
        if self.bulk_inputs is not None:
            digest_inputs["bulkInputsSha256"] = self.bulk_inputs
        inputs_sha = sha256(canonical(digest_inputs).encode()).hexdigest()
        receipt_path = self.path("steps", f"{name}.json")
        if name not in self.force and receipt_path.is_file():
            receipt = json.loads(receipt_path.read_text())
            # Older P10 receipts have no declared outputs. Check the actual archive as well
            # as the inputs so a deleted, truncated or replaced file forces a fresh pack.
            valid_pack = True
            if name == "P10":
                pack = receipt.get("result") or {}
                path = self.path(pack.get("pack", ""))
                valid_pack = (path.is_file() and path.stat().st_size == pack.get("bytes")
                              and file_sha256(path) == pack.get("sha256"))
            if valid_pack and receipt.get("inputsSha256") == inputs_sha and all(
                    self.path(rel).is_file() and file_sha256(self.path(rel)) == sha
                    for rel, sha in receipt.get("outputs", {}).items()):
                self.state[name] = receipt.get("result")
                self._log(name, None, None, 0, "resumed", inputs_sha, receipt.get("outputs"))
                return receipt.get("result")
        free = self.disk_guard()
        start, clock = utc(), time.monotonic()
        try:
            result = function()
            rc = 0
        except Exception as error:
            self._log(name, start, utc(), time.monotonic() - clock, f"failed: {type(error).__name__}: {error}",
                      inputs_sha, None)
            raise
        end, seconds = utc(), time.monotonic() - clock
        produced = {rel: file_sha256(self.path(rel)) for rel in outputs if self.path(rel).is_file()}
        missing = [rel for rel in outputs if rel not in produced]
        check(not missing, f"{name} did not produce {missing}")
        receipt = {"schema": SCHEMA, "step": name, "startUtc": start, "endUtc": end, "seconds": round(seconds, 3),
                   "rc": rc, "inputs": digest_inputs, "inputsSha256": inputs_sha, "outputs": produced,
                   "diskFreeBytesBefore": free, "result": result}
        receipt_path.write_text(json.dumps(receipt, indent=1, ensure_ascii=False, default=str) + "\n")
        self.state[name] = result
        self._log(name, start, end, seconds, rc, inputs_sha, produced)
        return result

    def _log(self, name, start, end, seconds, rc, inputs_sha, outputs):
        line = {"step": name, "start_utc": start, "end_utc": end, "seconds": round(seconds or 0, 3), "rc": rc,
                "inputs_sha": inputs_sha, "outputs_sha": outputs}
        with self.timing.open("a") as stream:
            stream.write(json.dumps(line) + "\n")


def tool_paths(config):
    t = config["tools"]
    return [t["elichikaServer"], t["elichika"], t["modtools"], t["noesisTools"]]


@contextmanager
def tool_environment(config):
    previous = list(sys.path), os.environ.get("SIFAC_TOOLS_DIR")
    sys.path[:0] = tool_paths(config)
    os.environ["SIFAC_TOOLS_DIR"] = config["tools"]["noesisTools"]
    try:
        yield
    finally:
        sys.path[:] = previous[0]
        if previous[1] is None:
            os.environ.pop("SIFAC_TOOLS_DIR", None)
        else:
            os.environ["SIFAC_TOOLS_DIR"] = previous[1]


WORK_TMP_RULE = ("every step's temporary files go to WORK/tmp (TMPDIR and tempfile.tempdir while the steps run; "
                 "run_trusted passes TMPDIR on): the disk the step disk guard checks. On the host TMPDIR (the "
                 "shared root disk) a full disk made the P9 audio decode check fail as 'could not be read or "
                 "decoded' (bulk 2026-12-12, song 0540)")


@contextmanager
def work_tmp(run):
    """WORK_TMP_RULE: point TMPDIR and tempfile's cached directory at WORK/tmp; restore both afterwards."""
    import tempfile

    scratch = run.path("tmp")
    scratch.mkdir(exist_ok=True)
    previous = os.environ.get("TMPDIR"), tempfile.tempdir
    os.environ["TMPDIR"] = tempfile.tempdir = str(scratch)
    try:
        yield scratch
    finally:
        tempfile.tempdir = previous[1]
        if previous[0] is None:
            os.environ.pop("TMPDIR", None)
        else:
            os.environ["TMPDIR"] = previous[0]


def run_trusted(config, paths, script, args, log, timeout=3600):
    """Run a trusted tool script under `python -I -B` with an explicit sys.path (no cwd or script-dir import)."""
    bootstrap = ("import runpy, sys; sys.path[:0] = sys.argv[1].split(':'); script = sys.argv[2]; "
                 "sys.argv = [script] + sys.argv[3:]; runpy.run_path(script, run_name='__main__')")
    command = [config.get("python", sys.executable), "-I", "-B", "-c", bootstrap, ":".join(map(str, paths)),
               str(script), *map(str, args)]
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "SIFAC_TOOLS_DIR": config["tools"]["noesisTools"],
           "PYTHONHASHSEED": "0", "HOME": os.environ.get("HOME", "/root"),
           **({"TMPDIR": os.environ["TMPDIR"]} if os.environ.get("TMPDIR") else {})}  # WORK_TMP_RULE
    with open(log, "w") as stream:
        done = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT, cwd="/", env=env, timeout=timeout)
    check(done.returncode == 0, f"{Path(script).name} failed (rc {done.returncode}); see {log}")
    return Path(log).read_text()


# ------------------------------------------------------------------------------------------------------------ steps

def p0_source(run):
    import sifac_port_source as source

    c = run.config
    song = c["song"]
    music = source.music_row(Path(c["inputs"]["liveDatas"]).read_bytes(), int(song))
    inventory = json.loads(Path(c["inputs"]["songsJson"]).read_text())
    record = next(item for item in inventory["songs"] if item["id"] == song) if isinstance(inventory.get("songs"),
                                                                                           list) else \
        inventory["songs"][song]
    refusals = source.refusals(song, music, record)
    check(not refusals, f"{song}: refused: {refusals}")
    hashes = {}
    for label, item in record["folder_files"].items():
        path = Path(c["inputs"]["p0"]) / f"{label}.pac"
        check(file_sha256(path) == item["sha256"], f"{path.name} differs from the inventory sha256")
        hashes[path.name] = item["sha256"]
    for name in c["inputs"]["p0Files"]:
        hashes[name] = file_sha256(Path(c["inputs"]["p0"]) / name)
    src = run.path("src")
    if src.exists():
        shutil.rmtree(src)
    src.mkdir()
    from webtools.core import sifac_stage_source

    native_archive = sifac_stage_source.decoder_modules()[0]
    entries, written = [], {}
    for label in sorted(record["folder_files"]):
        data = (Path(c["inputs"]["p0"]) / f"{label}.pac").read_bytes()
        for name, value in source.pac_entries(data, native_archive, sifac_stage_source._arc):
            entries.append(f"{label}.pac/{name}")
            leaf = source.safe_name(name)
            if leaf.endswith(".scd") and "_00_" not in leaf and "lyrics" not in leaf and "score_scene" not in leaf:
                continue
            with open(src / leaf, "xb") as stream:
                stream.write(value)
            written[leaf] = sha256(value).hexdigest()
    score = source.chart_score(entries, song)  # the eboot's name rule at variant 00, channel 1; not the lyric token
    check(c.get("score") in (None, score),
          f"{song}: the config names chart {c.get('score')!r}; the chart rule (variant 00, channel 1) finds "
          f"{score!r}")
    names = {**{key: c[key] for key in SOURCE_NAMES}, "score": score}
    absent = {key: name for key, name in names.items() if name not in written}
    check(not absent, f"{song}: the song PACs hold no {absent}")
    unit = unit_check(run, music, record, score) if music["group"] != 0 else None
    (run.path("src-index.json")).write_text(json.dumps({"entries": entries, "written": written}, indent=1) + "\n")
    return {"music": music, "inputs": hashes, "entries": len(entries), "written": len(written),
            "title": record["title"]["en"], "members": record.get("members"), "score": score,
            **({"unitCheck": unit} if unit is not None else {})}


def unit_check(run, music, record, score):
    """P0 of a group 1/2 song (stage_static.UNIT_CHECK_RULE): compile the song's stage timeline on the configured stage
    PAC as prepare_stage will at P1, before the heavy steps, and refuse the song (sifac_port_source.refusals
    unit_program_error) when it does not compile. The duration is the source cue length (NumSamples / rate)."""
    import sifac_port_source as source
    import stage_static
    from sifac_port_template_pick import source_duration

    c = run.config
    check(c.get("stage", {}).get("pac"), f"{c['song']}: the config names no stage PAC for the unit compile check")
    try:
        duration = source_duration(record)
    except ValueError as error:
        raise PortError(f"{c['song']}: {error}") from error
    error, summary = stage_static.unit_program_check(
        Path(c["stage"]["pac"]), run.path("src", c["stageBtlb"]).read_bytes(), run.path("src", score),
        duration=duration, expected_sha256=c["stage"].get("pacSha256"))
    reasons = source.refusals(c["song"], music, record, unit_program_error=error)
    check(not reasons, f"{c['song']}: refused: {reasons}")
    return {**summary, "stage": c["stage"].get("id"), "duration": duration}


def score_name(run):
    """The chart SCD P0 resolved (a P0 receipt from before the rule: the config's, when the config names one)."""
    score = run.state["P0"].get("score") or run.config.get("score")
    check(score, f"{run.config.get('song')}: the P0 receipt of this WORK predates the chart rule and the config names "
                 "no chart; rerun P0 (--force P0) or use a fresh WORK.")
    return score


def p2_stock(run):
    import sifac_port_stock as stock

    c = run.config
    music = run.state["P0"]["music"]
    gl = stock.gl_root(c["stock"])
    candidates = stock.template_candidates(gl / "masterdata.db")
    picked = [stock.roster_member(chara) for chara in music["slots"]]  # STAND_IN_RULE: Saint Snow stand-ins
    members = [member for member, _ in picked]
    stand_ins = [{"slot": slot, **row} for slot, (_, row) in enumerate(picked, 1) if row is not None]
    sifas_group = {0: 1, 1: 2}.get(music["group"])
    template, pick = (group_template(run, stock, candidates, len(members), sifas_group) if len(members) > 1 else
                      (stock.template_for(candidates, len(members), sifas_group), None))
    bodies = stock.template_body(gl / "masterdata.db", gl / "asset_a_en.db", template)
    if "projection" in template:
        check(len(bodies) == template["stockMembers"] == len(set(bodies)), "Unexpected stock body dependencies.")
        template["preloadOnly"] = bodies[len(members):]
        bodies = bodies[:len(members)]
    check(len(bodies) == len(members), f"The template has {len(bodies)} body dependencies for {len(members)} slots.")
    cache = run.path("cache")
    cache.mkdir(exist_ok=True)
    fetched = {}
    data, info = stock.fetch(c["stock"], "live_timeline", template["timeline"], "timeline",
                             pack_roots=c.get("packRoots", ()))
    (cache / "timeline.unity3d").write_bytes(data)
    fetched["timeline"] = info
    for position, key in enumerate(bodies, 1):
        data, info = stock.fetch(c["stock"], "live_timeline", key, "body", pack_roots=c.get("packRoots", ()))
        (cache / f"body{position}.unity3d").write_bytes(data)
        clip_id, clip, paths, cab = stock.body_clip(data)
        fetched[f"body{position}"] = {**info, "clip": clip, "clipPathId": clip_id, "cab": cab}
    roster, skeletons = [], {}
    for position, member in enumerate(members, 1):
        suit = stock.default_suit(gl / "masterdata.db", member)
        roster.append([position, member, suit["suit"]])
        if member in skeletons:
            continue
        data, info = stock.fetch(c["stock"], "member_model", suit["model"], "model", pack_roots=c.get("packRoots", ()))
        skeleton, avatar_paths, avatar = stock.member_skeleton(data, c["tools"]["coreSkeleton"])
        (cache / f"skeleton-{member}.json").write_text(json.dumps(skeleton) + "\n")
        body_paths = stock.body_clip((cache / f"body{position}.unity3d").read_bytes())[2]
        check(body_paths <= avatar_paths, f"The template body binds paths member {member}'s Avatar does not have.")
        skeletons[member] = {"model": info, "avatar": avatar, "bones": len(skeleton["bones"])}
    sound_live = c.get("sifasMatchLive") or template["liveId"]
    sheet, chorus = stock.live_sounds(gl / "masterdata.db", sound_live)
    (acb, awb), sound = stock.fetch_sound(c["stock"], sheet, pack_roots=c.get("packRoots", ()))
    (cache / "audio-template.acb").write_bytes(acb)
    (cache / "audio-template.awb").write_bytes(awb)
    check(chorus and chorus != sheet, f"Stock live {sound_live} has no chorus sheet of its own ({chorus!r}): "
                                      "PREVIEW_RULE needs a stock _SABI template")
    (acb, awb), preview = stock.fetch_sound(c["stock"], chorus, pack_roots=c.get("packRoots", ()))
    (cache / "preview-template.acb").write_bytes(acb)
    (cache / "preview-template.awb").write_bytes(awb)
    return {"template": template, "bodies": bodies, "roster": roster, "fetched": fetched, "skeletons": skeletons,
            "audioTemplate": {"live": sound_live, **sound}, "previewTemplate": {"live": sound_live, **preview},
            **({} if pick is None else {"templatePick": pick}), **({"standIns": stand_ins} if stand_ins else {})}


# ---- group template hook (rule A-2, D12, D13 (나)); the logic is in sifac_port_template_pick ----

def group_template(run, stock, candidates, members, sifas_group):
    """(template, pick receipt) of a group song: sifac_port_template_pick.pick_template with the song's P7 phoneme cue
    count per slot (the source cue length from the inventory). Any refusal is a PortError."""
    import sifac_port_template_pick as template_pick
    import sifac_port_slots as slot_plan
    from sifac_port_config import song_record

    c = run.config
    try:
        record = song_record(json.loads(Path(c["inputs"]["songsJson"]).read_text()), c["song"])
        cues = template_pick.song_cues(run.path("src", c["lyrics"]), run.path("src", score_name(run)),
                                       list(enumerate(run.state["P0"]["music"]["slots"], 1)),
                                       template_pick.source_duration(record))
        if c["song"] in slot_plan.CASTS:
            return slot_plan.pick_template(
                c["song"], run.state["P0"]["music"]["slots"], candidates, cues,
                lambda row: stock.fetch(c["stock"], "live_timeline", row[4], "timeline",
                                        pack_roots=c.get("packRoots", ()))[0])
        return template_pick.pick_template(
            candidates, members, sifas_group, cues,
            lambda row: stock.fetch(c["stock"], "live_timeline", row[4], "timeline",
                                    pack_roots=c.get("packRoots", ()))[0])
    except (stock.StockError, ValueError) as error:
        raise PortError(f"{c['song']}: no group template: {error}") from error


def ready_group_template(run):
    """The P2 template Timeline with its stage slot ready (sifac_port_template_pick.ready_template), and the receipt
    of a slot move (None when the template is used as stored)."""
    import sifac_port_template_pick as template_pick
    import sifac_port_slots as slot_plan

    live = run.state["P2"]["template"]["liveId"]
    try:
        if run.config["song"] in slot_plan.CASTS:
            return slot_plan.prepare(run.path("cache/timeline.unity3d").read_bytes(), run.config["song"],
                                     run.state["P0"]["music"]["slots"])
        return template_pick.ready_template(run.path("cache/timeline.unity3d").read_bytes(), live)
    except template_pick.SlotSourceError as error:
        raise PortError(f"{run.config['song']}: template live {live}: {error}") from error


def slot_rule(run):
    """P7 input: the slot-move rule version of a group song whose template gets its stage slot (else nothing, so
    every other WORK keeps its P7 inputs digest)."""
    import sifac_port_template_pick as template_pick
    import sifac_port_slots as slot_plan

    live = run.state["P2"]["template"]["liveId"]
    multi = len(run.state["P2"]["roster"]) > 1
    if run.config["song"] in slot_plan.CASTS:
        return {"slotRule": slot_plan.RULE}
    return {"slotRule": template_pick.RULE} if multi and live in template_pick.SLOT_SOURCES else {}

# ---- end of the group template hook ----


def p3_motion(run):
    c = run.config
    p0, p2 = run.state["P0"], run.state["P2"]
    music = p0["music"]
    noesis = Path(c["tools"]["noesisTools"])
    out = run.path("p3")
    out.mkdir(exist_ok=True)
    p6 = run.state["P6"]
    results = []
    for position, member, _ in p2["roster"]:
        chara = music["slots"][position - 1]
        motion = next(Path(run.path("src")).glob(f"mot_{chara:02d}_*_{c['song']}_*.bmarc"))
        rest = Path(c["inputs"]["p0"]) / c["inputs"]["restModels"][str(chara)]
        clip = p2["fetched"][f"body{position}"]["clip"]
        anim = out / f"body{position}.anim"
        report = out / f"dropped{position}.json"
        report.unlink(missing_ok=True)
        blender = c.get("blender")
        check(blender and Path(blender).is_file(), "P3 needs the Blender 4.3.2 host (config 'blender'); gap G6.")
        command = [blender, "--background", "--factory-startup", "--python-exit-code", "1", "--python",
                   str(noesis / "sifac_anim_retarget.py"), "--", "--sifac", str(motion), "--source-rest", str(rest),
                   "--skeleton", str(run.path("cache", f"skeleton-{member}.json")), "--format", "anim",
                   "--out", str(anim), "--name", clip, "--start", str(int(music["sourceFrameAtAudioZero"])),
                   "--audio-samples", str(p6["sourceFrames"]), "--audio-rate", str(p6["sourceRate"]),
                   "--source-stage-placement", "--drop-unbound-tracks", str(report)]
        with open(out / f"retarget{position}.log", "w") as log:
            done = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, cwd="/", timeout=3600)
        check(done.returncode == 0,
              f"retarget of slot {position} failed: {last_error(out / f'retarget{position}.log')}")
        dropped = dropped_report(report, motion, rest)
        injector = (Path(__file__).with_name("sifac_exact_clock.py") if c["song"] == "1380" else
                    noesis / "sifac_anim_to_bundle.py")
        run_trusted(c, [noesis], injector,
                    ["--template", run.path("cache", f"body{position}.unity3d"), "--anim", anim,
                     "--out", out / f"body{position}.unity3d", "--target", clip], out / f"inject{position}.log")
        anim_sha = file_sha256(anim)
        anim.unlink()  # 250 MB intermediate: hashed, then deleted (disk)
        results.append({"position": position, "clip": clip, "animSha256": anim_sha,
                        "body": file_sha256(out / f"body{position}.unity3d"), "motion": motion.name,
                        "restModel": rest.name, "droppedTracks": [item["bone"] for item in dropped],
                        "droppedKeys": {item["bone"]: item["keys"] for item in dropped}})
    return {"bodies": results}


DROPPED_SCHEMA = "sifac-dropped-tracks/1"


def dropped_report(path, motion, rest):
    """The dropped[] rows of the retarget's --drop-unbound-tracks report (schema sifac-dropped-tracks/1: motion,
    sourceRest, take, activeTracks, boundTracks, dropped[{bone, track, keys}]) for this slot's motion and rest model."""
    check(Path(path).is_file(), f"the retarget wrote no dropped-track report {Path(path).name}")
    document = json.loads(Path(path).read_text())
    check(document.get("schema") == DROPPED_SCHEMA and document.get("motion") == Path(motion).name
          and document.get("sourceRest") == Path(rest).name,
          f"{Path(path).name} is not the {DROPPED_SCHEMA} report of {Path(motion).name} on {Path(rest).name}")
    dropped = document["dropped"]
    check(document["boundTracks"] == document["activeTracks"] - len(dropped) > 0,
          f"{Path(path).name}: the bound and dropped track counts disagree")
    return dropped


def last_error(log):
    """The last exception line of a tool log (the reason a Blender retarget failed), or "see <log>"."""
    try:
        lines = Path(log).read_text(errors="replace").splitlines()
    except OSError:
        lines = []
    found = [line.strip() for line in lines if re.match(r"\A[A-Za-z_][\w.]*(Error|Exception):", line.strip())]
    return found[-1] if found else f"see {Path(log).name}"


def preview_start(music):
    """PREVIEW_RULE: the chorus sheet's start in seconds, the source preview window candidate (s_music_datas
    +0x114/+0x118 int32 microseconds; all 125 inventory songs have 0 <= start < end). Gap G7: the window's consumer is
    not traced, so P12 ledgers the chorus sheet as approximated."""
    window = music.get("previewWindowCandidateUs")
    check(isinstance(window, (list, tuple)) and len(window) == 2 and all(isinstance(v, int) for v in window)
          and 0 <= window[0] < window[1], f"The source preview window {window!r} is no start < end in microseconds; "
                                          "rerun P0 (--force P0) if the receipt predates it")
    return window[0] / 1_000_000


def p6_audio(run):
    c = run.config
    server = Path(c["tools"]["elichikaServer"])
    target = run.path("p6")
    if target.exists():
        shutil.rmtree(target)
    log = run_trusted(c, [server], server / "prepare_sifac_song_audio.py",
                      ["--awb", Path(c["inputs"]["p0"]) / c["inputs"]["awb"],
                       "--score", run.path("src", score_name(run)),
                       "--template-acb", run.path("cache/audio-template.acb"),
                       "--template-awb", run.path("cache/audio-template.awb"), "--modtools", c["tools"]["modtools"],
                       "--output", target, "--music-id", str(90000 + int(c["song"])),
                       "--preview-acb", run.path("cache/preview-template.acb"),
                       "--preview-awb", run.path("cache/preview-template.awb"),
                       "--preview-start", repr(preview_start(run.state["P0"]["music"]))],
                      run.path("p6.log"))
    receipt = json.loads(log.strip().splitlines()[-1])
    check(receipt.get("preview") == receipt["music"] + "_SABI", "P6 made no _SABI chorus sheet.")
    return {**receipt, "previewRule": PREVIEW_RULE}


# The oldest noesis-llsifac commit (branch codex/sifac-group-stage-placement) the port runs on: 62300fb added
# sifac_port_timeline._detach_member_scale, which both P7 forms import from the host's tools.noesisTools, and dc3088a
# the retarget's --drop-unbound-tracks, which P3 passes.
NOESIS_LINEAGE = "dc3088a"


def require_noesis_lineage(tools):
    """The host's noesis tools must carry sifac_port_timeline._detach_member_scale (noesis 62300fb, branch
    codex/sifac-group-stage-placement). A git checkout must contain NOESIS_LINEAGE (dc3088a, on top of 62300fb: P3's
    --drop-unbound-tracks); any tree must define the function. A tree inside a git work tree is checked as a
    checkout: its sifac_port_timeline.py must be tracked there (a plain copy inside another repository is refused, with
    that repository named), and git must be installed.
    Returns {path, sifacPortTimelineSha256, head or None} for the P7 receipt."""
    tools = Path(tools)
    module = tools / "sifac_port_timeline.py"
    how = (f"point the host file's tools.noesisTools at tools/ of a noesis-llsifac checkout of "
           f"origin/codex/sifac-group-stage-placement at {NOESIS_LINEAGE} or later")
    check(module.is_file() and "\ndef _detach_member_scale(" in module.read_text(encoding="utf-8"),
          f"noesis tools {tools} lack sifac_port_timeline._detach_member_scale: {how}")

    def git(*args, check_rc=False):
        try:
            return subprocess.run(["git", "-C", str(tools), *args], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  text=True, check=check_rc)
        except FileNotFoundError as error:
            raise PortError(f"git is not installed; it is needed to check that the noesis tools {tools} contain "
                            f"{NOESIS_LINEAGE}") from error

    head = None
    inside = git("rev-parse", "--is-inside-work-tree")
    if inside.returncode == 0 and inside.stdout.strip() == "true":
        top = git("rev-parse", "--show-toplevel", check_rc=True).stdout.strip()
        head = git("rev-parse", "HEAD", check_rc=True).stdout.strip()
        tracked = git("ls-files", "--error-unmatch", "--", module.name)
        check(tracked.returncode == 0,
              f"noesis tools {tools} sit inside the git repository {top} (HEAD {head[:12]}), which does not track "
              f"{module.name}: a plain copy inside another repository cannot show its lineage; {how}")
        ancestor = git("merge-base", "--is-ancestor", NOESIS_LINEAGE, "HEAD")
        check(ancestor.returncode == 0,
              f"noesis tools {tools} (repository {top}, HEAD {head[:12]}) do not contain {NOESIS_LINEAGE}: {how}")
    return {"path": str(tools), "sifacPortTimelineSha256": file_sha256(module), "head": head}


def p7_group_timeline(run, noesis):
    """More than one slot: sifac_port_group_timeline on the template with the same member count (PLAN P7, G2)."""
    from sifac_port_group_timeline import GroupTimelineError, NoStageSlotError, prepare_group_timeline

    c = run.config
    p0, p2, p6 = run.state["P0"], run.state["P2"], run.state["P6"]
    slots = [(position, p0["music"]["slots"][position - 1]) for position, _, _ in p2["roster"]]
    bodies = [(run.path("p3", f"body{position}.unity3d").read_bytes(), p2["fetched"][f"body{position}"]["clipPathId"])
              for position, _, _ in p2["roster"]]
    template, template_slot = ready_group_template(run)  # D13 (나): 10015's stage slot; any other template unchanged
    run.path("p7-lips.json").unlink(missing_ok=True)
    lip_profile = _lip_profile(run)
    try:
        raw, receipt = prepare_group_timeline(
            template, bodies, bscam=run.path("src", c["camera"]).read_bytes(),
            lyrics=run.path("src", c["lyrics"]), score=run.path("src", score_name(run)),
            source_start=int(p0["music"]["sourceFrameAtAudioZero"]), duration=p6["durationSeconds"], slots=slots,
            lip_profile=lip_profile)
    except NoStageSlotError as error:
        raise PortError(f"{c['song']}: template live {p2['template']['liveId']} cannot carry a group port (gap A-2): "
                        f"{error}") from error
    except GroupTimelineError as error:
        raise PortError(f"{c['song']}: the group Timeline on template live {p2['template']['liveId']} was refused: "
                        f"{error}") from error
    lips = receipt.pop("lipRecord", None)
    if lips is not None:
        run.path("p7-lips.json").write_text(json.dumps(lips, indent=1) + "\n")
    raw, face = _face_step(run, raw)
    out = run.path("p7-timeline.unity3d")
    out.unlink(missing_ok=True)
    out.write_bytes(raw)
    run.path("p7-group.json").write_text(json.dumps(receipt, indent=1, default=str) + "\n")
    return {"group": {key: receipt[key] for key in ("camera", "lips", "stageSlot", "scoreLeadMs", "bodies",
                                                     "disconnectedPost", "liveTracks")},
            "mutedDonors": len(receipt["muted"]), "memberScale": receipt["memberScale"], "sha256": sha256(raw).hexdigest(),
            "groupSha256": receipt["sha256"], "noesis": noesis, **face,
            **({} if template_slot is None else {"templateSlot": template_slot})}


def p7_timeline(run):
    c = run.config
    p2, p6 = run.state["P2"], run.state["P6"]
    noesis = require_noesis_lineage(c["tools"]["noesisTools"])
    if len(p2["roster"]) > 1:
        return p7_group_timeline(run, noesis)
    server = Path(c["tools"]["elichikaServer"])
    raw = run.path("p7-timeline.raw.unity3d")
    raw.unlink(missing_ok=True)
    lips = []
    run.path("p7-lips.json").unlink(missing_ok=True)
    if _lip_enabled(run):
        import sifac_port_lips

        lips = ["--lip-context", sifac_port_lips.PROFILE, "--lips-out", run.path("p7-lips.json")]
    log = run_trusted(c, [server], server / "prepare_sifac_solo_timeline.py",
                      ["--template", run.path("cache/timeline.unity3d"), "--body", run.path("p3/body1.unity3d"),
                       "--camera", run.path("src", c["camera"]), "--score", run.path("src", score_name(run)),
                       "--lyrics", run.path("src", c["lyrics"]), "--modtools", c["tools"]["modtools"],
                       "--noesis-tools", c["tools"]["noesisTools"], "--output", raw,
                       "--source-start", str(int(run.state["P0"]["music"]["sourceFrameAtAudioZero"])),
                       "--duration", repr(p6["durationSeconds"]),
                       "--performer-id", str(run.state["P0"]["music"]["slots"][0]), *lips], run.path("p7.log"))
    receipt = json.loads(log.strip().splitlines()[-1])
    from sifac_port_timeline import _detach_member_scale

    detached, info = _detach_member_scale(raw.read_bytes())
    detached, face = _face_step(run, detached)
    out = run.path("p7-timeline.unity3d")
    out.unlink(missing_ok=True)
    out.write_bytes(detached)
    raw.unlink()
    return {"solo": receipt, "memberScale": info, "sha256": sha256(detached).hexdigest(), "noesis": noesis, **face}


# --- P7 lips (sifac_port_lips) and face (sifac_port_face) hooks

def _lip_enabled(run):
    import sifac_port_lips

    try:
        return sifac_port_lips.enabled(run.config)
    except sifac_port_lips.LipsError as error:
        raise PortError(f"{run.config['song']}: {error}") from error


def _lip_profile(run):
    """The committed lip context profile, or None when the config turns the calibration off."""
    if not _lip_enabled(run):
        return None
    import sifac_lip_context
    import sifac_port_lips

    return sifac_lip_context.load_profile(sifac_port_lips.PROFILE)


def _face_spec(run):
    import sifac_port_face

    try:
        return sifac_port_face.resolve(run.config)
    except sifac_port_face.FaceError as error:
        raise PortError(f"{run.config['song']}: {error}") from error


def _face_step(run, raw):
    """F0 always, the face cues of the config's profile; (patched bytes, {"face": summary})."""
    import sifac_port_face

    run.path("p7-face.json").unlink(missing_ok=True)
    raw, summary = sifac_port_face.apply(run, raw, _face_spec(run), run.path("src", score_name(run)))
    return raw, {"face": summary}


def _p7_rules(run):
    """P7 inputs of the lip and face rules: rule texts, the committed profile / map, the chara BTLB."""
    import sifac_port_expression
    import sifac_port_face
    import sifac_port_lips

    spec = _face_spec(run)
    inputs = {"faceRule": FACE_RULE, "face": canonical(spec), "faceMap": sifac_port_expression.FACE_MAP}
    index = json.loads(run.path("src-index.json").read_text()) if run.path("src-index.json").is_file() else {}
    name = f"scene_chara_{run.config['song']}_00.btlb"
    found = [entry for entry in index.get("entries", ()) if entry.rsplit("/", 1)[-1] == name]
    if len(found) == 1 and run.path("src", name).is_file():
        inputs["charaBtlb"] = run.path("src", name)
    if _lip_enabled(run):
        inputs.update(lipRule=LIP_RULE, lipModule=sifac_port_lips.RULE, lipProfile=sifac_port_lips.PROFILE)
    return inputs


def _p7_outputs(run):
    return ["p7-timeline.unity3d", "p7-face.json", "p7-effects.json", *(["p7-lips.json"] if _lip_enabled(run) else [])]


def p7_port_effects(run):
    """P7 (solo or group), then the donor-effect and length rules on its Timeline (sifac_port_effects.P7_RULE): every
    unfilled direct child of the StageEffect / MemberEffect / PropEffect category groups detached, FixedLength
    m_FixedDuration = the song length. Receipt p7-effects.json."""
    import sifac_port_effects as effects

    result = p7_timeline(run)
    out = run.path("p7-timeline.unity3d")
    try:
        raw, receipt = effects.apply_timeline_rules(out.read_bytes(), duration=run.state["P6"]["durationSeconds"])
    except effects.EffectsError as error:
        raise PortError(f"{run.config['song']}: the donor-effect / length rules refused the P7 Timeline: {error}") \
            from error
    out.unlink()
    out.write_bytes(raw)
    run.path("p7-effects.json").write_text(json.dumps(receipt, indent=1) + "\n")
    return {**result, "sha256": receipt["sha256"],
            "effects": {key: receipt[key] for key in ("rule", "stageSlot", "kept", "detached", "duration")}}


SLOT_RUNNER = "stage_compose_slot.py"
SLOT_KEYS = ("cab", "track", "bindings", "trackPath")


def require_slot_compose(song, stage):
    """A group port's stage compose must run under stage_compose_slot.py: the registry's compose script names it.
    Without it write_timeline keeps the 12035 solo pins and refuses (or misses) the template's own stage slot."""
    compose = Path(stage["compose"])
    check(compose.is_file(), f"{song}: the stage compose {compose} is missing.")
    check(SLOT_RUNNER in compose.read_text(encoding="utf-8", errors="replace"),
          f"{song}: a group port needs a stage compose that runs under {SLOT_RUNNER} (the template's own stage slot); "
          f"the stage registry entry {stage.get('id')!r} names {compose}, which does not. Use a slot-aware compose "
          "(sifac_stage_compose.py, the committed stage registry's compose) in the song's stage registry.")


def compose_stage_slot(*logs):
    """The stage slot stage_compose_slot.py printed (its JSON line on stderr), from the first log that holds one."""
    for log in logs:
        if not Path(log).is_file():
            continue
        found = [json.loads(line) for line in Path(log).read_text(errors="replace").splitlines()
                 if line.startswith('{"stageSlot": ')]
        if found:
            return found[-1]
    return None


def p1_stage(run):
    c = run.config
    stage = c["stage"]
    out = run.path("p1")
    if out.exists():
        shutil.rmtree(out)
    p0, p6 = run.state["P0"], run.state["P6"]
    group = (run.state.get("P7") or {}).get("group")
    if group is not None:
        require_slot_compose(c.get("song"), stage)
    brightness_events = stage_brightness_events(run.path("src", c["stageBtlb"]))
    command = [stage["compose"], *stage.get("composeArgs", ()),  # the registry's compose options (bulk route)
               run.path("src", c["stageBtlb"]), run.path("src", score_name(run)),
               run.path("p7-timeline.unity3d"), run.path("cache/body1.unity3d"), repr(p6["durationSeconds"]),
               run.path("src", c["camera"]), str(int(p0["music"]["sourceFrameAtAudioZero"])),
               *map(str, stage["palette"]), out]
    with open(run.path("p1.log"), "w") as log:
        done = subprocess.run(list(map(str, command)), stdout=log, stderr=subprocess.STDOUT, cwd="/", timeout=7200)
    check(done.returncode == 0, "The stage compose failed; see p1.log and p1/compose.log")
    slot = None
    if group is not None:
        printed = compose_stage_slot(run.path("p1.log"), out / "compose.log")
        check(printed is not None, f"{c.get('song')}: the stage compose printed no {SLOT_RUNNER} stage slot (looked in "
                                   "p1.log and p1/compose.log); a group port's compose must run under it.")
        slot, expected = printed["stageSlot"], group["stageSlot"]
        check(str(slot.get("cab", "")).casefold() == str(expected["cab"]).casefold() and
              all(slot.get(key) == expected[key] for key in SLOT_KEYS[1:]),
              f"{c.get('song')}: the compose used stage slot {slot}, not the P7 template slot "
              f"{ {key: expected[key] for key in SLOT_KEYS} }.")
    report = json.loads((out / "compose/report.json").read_text())
    check(report.get("complete") is True, "The stage compose report is incomplete.")
    for name in ("standalone.unity3d", "stage.unity3d"):
        (out / "compose" / name).unlink(missing_ok=True)  # intermediates: hashed in bundles.sha256
    for name in ("r4-stage.unity3d", "r5-stage.unity3d"):
        (out / "layers" / name).unlink(missing_ok=True)
    return {"cues": len(report["cues"]["events"]), "motion": report["motion"]["sha256"],
            "stageBrightnessEvents": brightness_events,
            "controllerPalette": controller_palette_reads(stage, report["cues"]),
            "scene": report["scene"]["scene"], "bindings": {k: report["bindings"][k] for k in
                                                            ("transformBindings", "materialBindings",
                                                             "nodeAlphaBindings")},
            "bundles": (out / "bundles.sha256").read_text().split("\n"),
            **({} if slot is None else {"stageSlot": slot})}


def stage_brightness_events(path):
    """The stage brightness gate before the stage is drawn (ANALYSIS2 2.1 / A7): the port draws the stage at
    brightness 1, so every op 60 the song's stage BTLB plays must hold value 100. Returns the checked count."""
    from webtools.core.sifac_stage_timeline import check_stage_brightness

    try:
        return check_stage_brightness(Path(path).read_bytes())
    except ValueError as error:
        raise PortError(f"{Path(path).name}: {error}") from error


CONTROLLER_RULE = (
    "P1 controller palette (2026-12-12, sifac_stage_registry.CONTROLLER_STAND_IN_RULE): the compose's palette argument "
    "is the gameplay controller colour, which compile_program reads only for colour code 1. On an op 299 stage that is "
    "a GMK cue whose authored materialPalette selectorMode is 1 (the pinned stage ledger's records); on a unit stage "
    "(cue table stageLedger kind 'unit') it is each activation's commanded colour code (the cue row's selectorMode, "
    "stage_static.UNIT_PALETTE_RULE), never the record's authored selector. A SIFAS MV has no controller member, so "
    "the argument is the registry palette rule's centre member (slot 1 for an even member count), a stand-in that P12 "
    "ledgers; a song is refused only when its cues read the controller and the rule gave no value")


def controller_palette_reads(stage, cues):
    """The P1 receipt of CONTROLLER_RULE for the compose's cue table `cues` (report["cues"]): the palette argument,
    the palette rule receipt, the cue ids that read the controller (op 299: authored selector cues the song commands;
    unit: the cues of the activations that command code 1, with their count), and the stand-in rule when any reads it.
    Refuses a song whose cues read the controller when the palette rule gave no value."""
    events = cues["events"]
    unit = (cues.get("stageLedger") or {}).get("kind") == "unit"
    if unit:
        reading = [event for event in events
                   if event.get("cue.kind") == 1 and event.get("selectorMode") == 1 and event["duration"] > 0]
        selector_cues, commanded = None, sorted({event["cue.id"] for event in reading})
        found = {"by": "unit: the activation's commanded colour code", "activations": len(reading)}
    else:
        selector_cues = _controller_palette_cues(stage)
        commanded = sorted({event["cue.id"] for event in events} & set(selector_cues))
        found = {"by": "op 299: the record's authored selector (stage ledger)"}
    check(not commanded or "none" not in map(str, stage["palette"]),
          f"cues {commanded} read the gameplay controller palette, and the palette rule gave this song no value")
    return {"argument": stage["palette"], "paletteRule": stage.get("paletteRule"),
            **({"selectorCues": selector_cues} if selector_cues is not None else {}),
            "commandedSelectorCues": commanded, **found,
            **({"standIn": CONTROLLER_RULE} if commanded else {})}


def _controller_palette_cues(stage):
    """{GMK cue id: name} of the stage cues whose material palette is chosen by the gameplay controller."""
    path = Path(stage["ledger"])
    check(file_sha256(path) == stage["ledgerSha256"], "The stage library ledger differs from its pin.")
    found = {}
    for record in json.loads(path.read_text())["records"]:
        decoded = record.get("decoded")  # a dict for GMK cues; other record kinds hold lists or nothing
        if isinstance(decoded, dict) and (decoded.get("materialPalette") or {}).get("selectorMode") == 1:
            found[decoded["id"]] = decoded["name"]
    return dict(sorted(found.items()))


def p9_register(run):
    import sifac_port_register as register

    c = run.config
    p0, p2 = run.state["P0"], run.state["P2"]
    live_id = register.song_live_id(int(c["song"]))
    target = run.path("p9-fixture")
    if target.exists():
        shutil.rmtree(target)
    sheet = f"music_{90000 + int(c['song']):04d}"
    audio = {"music": tuple(run.path("p6", f"{sheet}.{kind}").read_bytes() for kind in ("acb", "awb"))}
    p6 = run.state["P6"]
    check(p6.get("preview") == sheet + "_SABI", "The P6 receipt has no _SABI chorus sheet; rerun P6 (PREVIEW_RULE).")
    audio["preview"] = tuple(run.path("p6", f"{p6['preview']}.{kind}").read_bytes() for kind in ("acb", "awb"))
    receipt = register.build_fixture(
        c["stock"], Path(c["stock"]) / "assets/stages", target, live_id=live_id,
        title=f"{p0['title']} (SIFAC {c['song']})", template=p2["template"],
        timeline=run.path("p1/compose/timeline.unity3d").read_bytes(),
        stage_slot=(run.state["P7"].get("effects") or {}).get("stageSlot")
                   or run.state["P7"]["group"]["stageSlot"]["trackPath"],
        stock_timeline=run.path("cache/timeline.unity3d").read_bytes(), audio=audio,
        roster=[tuple(item) for item in p2["roster"]],
        bodies=[run.path("p3", f"body{position}.unity3d").read_bytes() for position, _, _ in p2["roster"]],
        body_keys=p2["bodies"], stage=run.path("p1/layers/r6-stage.unity3d").read_bytes(),
        stage_stock=Path(c["stage"]["stockStage"]).read_bytes(), picker_stage=c["stage"]["pickerStage"],
        profile_live=c.get("sifasMatchLive"), updated_at=int(c["buildEpoch"]),
        seed="sifac-port/" + sha256(canonical([c["song"], run.state["P0"]["inputs"]]).encode()).hexdigest(),
        slots=p0["music"]["slots"], source_x=source_x(run), source_group=p0["music"]["group"],
        source_unit=p0["music"].get("unit"), stage_effect=stage_effect_shells(run))
    return receipt


def stage_effect_shells(run):
    """The neutral stage-effect shell of both platforms (sifac_port_effects.SHELL_RULE), built from the stock '`fg'."""
    import sifac_port_effects as effects

    if "stageEffectShells" in run.config:
        shells, receipt = effects.local_shells(run.config)
    else:
        shells, receipt = effects.stage_effect_shells(run.config["stock"])
    run.path("p9-stage-effect.json").write_text(json.dumps(receipt, indent=1) + "\n")
    return shells


def source_x(run):
    """The source median X of each slot (P3 source-root.json: pelvis relative to the member root, stage placement
    included; world +X = screen right), in slot order: the formation rule's side of each slot."""
    from sifac_port_formation import median_x

    return [median_x(json.loads(run.path("p3", f"body{position}.source-root.json").read_text())["positions"])
            for position, _, _ in run.state["P2"]["roster"]]


def p10_pack(run):
    from build_mv_song_pack import build_package
    from sifac_port_gates import source_travel_document

    c = run.config
    p3 = run.state["P3"]
    clips = {}
    for item in p3["bodies"]:
        frames = _dense_frames(run.path("p3", f"body{item['position']}.unity3d"))
        clips[item["clip"]] = (run.path("p3", f"body{item['position']}.source-root.json"), frames)
    travel = source_travel_document(clips)
    run.path("source-travel.json").write_text(json.dumps(travel) + "\n")
    out = run.path("pack")
    if out.exists():
        shutil.rmtree(out)
    out.mkdir()
    name = f"SIFAC-{c['song']}-{c['titleSlug']}-B{c['baseRevision']}.sifasmv"
    result = build_package(c["stock"], {"standalone": run.path("p9-fixture")}, run.state["P9"]["liveId"], out / name,
                           stage_pac=Path(c["stage"]["pac"]), shared_directional=True,
                           duration=run.state["P6"]["durationSeconds"], nodescale_source_travel=travel["clips"],
                           nodescale_require_proof=True)
    run.path("pack-result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
    return {"pack": f"pack/{name}", "sha256": result["sha256"], "bytes": (out / name).stat().st_size,
            "nodeScaling": result.get("nodeScaling"), "lighting": result.get("performerLighting", {}).get("targets")}


def _dense_frames(path):
    import UnityPy

    asset, = UnityPy.load(Path(path).read_bytes()).assets
    clip, = [obj for obj in asset.objects.values() if obj.type.name == "AnimationClip"]
    dense = clip.read_typetree()["m_MuscleClip"]["m_Clip"]["data"]["m_DenseClip"]
    return dense["m_FrameCount"]


def profile_records(song):
    """The record identities profile_rows writes."""
    return (f"song:{song}/jacket", f"song:{song}/profile/unit", f"song:{song}/profile/credit")


def profile_rows(song, p9):
    """P12 rows of the m_live profile P9 wrote (sifac_port_profile): the jacket, the unit / deck name, the credit."""
    from sifac_port_ledger import row

    profile = p9.get("profile")
    check(isinstance(profile, dict) and "columns" in profile,
          f"{song}: the P9 receipt predates the profile rule; rerun P9 (--force P9).")
    columns, approximated, decided = profile["columns"], profile["approximated"], profile["decided"]

    def entry(record, kind, column, target):
        if column in approximated:
            return row(record, kind, "approximated", reason=approximated[column], target=target)
        return row(record, kind, "converted", handler=f"sifac_port_profile ({decided[column]})", target=target)

    jacket, unit, credit = profile_records(song)
    return [entry(jacket, "jacket", "jacket_asset_path",
                  {key: columns[key] for key in ("jacket_asset_path", "background_asset_path")}),
            entry(unit, "live.unit", "member_unit",
                  {**{key: columns[key] for key in ("member_group", "member_unit", "original_deck_name")},
                   "case": profile["case"], "sourceUnit": profile["sourceUnit"]["field"]}),
            entry(credit, "live.credit", "copyright", {key: columns[key] for key in ("copyright", "source")})]


def p12_ledger(run):
    import btl_parse
    import sifac_port_ledger as ledger
    import sifac_port_rows as rows_module
    import sifac_port_unit_rows
    from sifac_port_compose_rows import compose_rule_rows
    from sifac_port_rows import donor_rows, timeline_tracks
    from sifac_port_ledger import row

    c = run.config
    song = c["song"]
    index = json.loads(run.path("src-index.json").read_text())
    p0, p2, p6, p7, p9 = (run.state[key] for key in ("P0", "P2", "P6", "P7", "P9"))
    group = p7.get("group")
    used = {
        c["stageBtlb"]: ("compose_generic_stage (per-event rows below)", None),
        score_name(run): ("prepare_sifac_song_audio + compose cue clock", {"scoreLeadMs": p6["scoreLeadMs"]}),
        c["lyrics"]: ("sifac_native_lips via prepare_sifac_solo_timeline", {"phonemeCues": p7["solo"]["phonemeCues"]})
        if group is None else ("sifac_native_lips via sifac_port_group_timeline",
                               {"phonemeCues": {str(item["slot"]): item["phonemeCues"] for item in group["lips"]}}),
        c["camera"]: ("mv_studio_sifac_camera via prepare_sifac_solo_timeline", {"shots": p7["solo"]["cameraShots"]})
        if group is None else ("mv_studio_sifac_camera via sifac_port_group_timeline",
                               {"shots": group["camera"]["shots"], "mutedOffsets": group["camera"]["mutedOffsets"]}),
    }
    for position, _, _ in p2["roster"]:
        chara = p0["music"]["slots"][position - 1]
        for entry in index["entries"]:
            leaf = entry.rsplit("/", 1)[-1]
            if leaf.startswith(f"mot_{chara:02d}_") and leaf.endswith(".bmarc"):
                used[leaf] = ("sifac_anim_retarget + sifac_anim_to_bundle", {"slot": position})
    report = json.loads(run.path("p1/compose/report.json").read_text())
    overlay = report.get("diffusion") or {}
    focus = overlay.get("depth", {}).get("animated")
    if focus:
        used[focus["rig"]] = ("stage_camera_focus.schedule", focus)
        used[focus["scene"]] = ("scene_flares and stage_camera_focus.schedule", focus)
    for event in (() if focus else overlay.get("flares", ())):
        used[event["source"]] = ("sifac_stage_diffusion.scene_flares (op 100 only)", {"events": len(overlay["flares"])})
    enumerated, all_rows = [], []
    entry_rows = rows_module.entry_rows(song, index["entries"], used=used)
    all_rows += entry_rows
    for name in sorted(p0["inputs"]):
        record = f"song:{song}/input/{name}"
        if name.endswith(".awb"):
            all_rows.append(row(record, "audio", "converted", handler="prepare_sifac_song_audio",
                                target={k: p6[k] for k in ("songSamples", "sampleRate", "snrDb")}))
        elif name.startswith("mod_"):
            all_rows.append(row(record, "rest-pose", "converted", handler="sifac_anim_retarget --source-rest"))
        else:
            all_rows.append(row(record, "pac", "converted", handler="P0 flatten (entries below)"))
    all_rows += rows_module.music_rows(song, p0["music"], preview=p6)
    stage_ledger_path = Path(c["stage"]["ledger"])
    stage_ledger_sha = file_sha256(stage_ledger_path)
    check(stage_ledger_sha == c["stage"]["ledgerSha256"], "The stage library ledger differs from its pin.")
    stage_ledger = json.loads(stage_ledger_path.read_text())
    btlb = btl_parse.parse_btlb(run.path("src", c["stageBtlb"]).read_bytes(), "stage")
    all_rows += rows_module.stage_event_rows(song, btlb["events"], btlb["tracks"], stage_ledger=stage_ledger,
                                             stage_ledger_sha256=stage_ledger_sha, cues=report["cues"]["events"],
                                             audio_lead_ms=report["cues"]["audioLead"])
    all_rows += rows_module.stage_library_rows(c["stage"]["id"], stage_ledger, stage_ledger_sha)
    all_rows += compose_rule_rows(song, report)  # stored takes, near-fade pre-roll (sifac_port_compose_rows)
    all_rows = sifac_port_unit_rows.apply(all_rows, song=song, btlb=btlb, cues=report["cues"], stage=c["stage"]["id"],
                                          overlay=overlay, controller=(run.state.get("P1") or {}).get("controllerPalette"),
                                          stand_ins=p2.get("standIns", ()))
    formation = p9.get("formation")
    if formation is not None:
        for placed, x in zip(formation["rows"], formation["sourceX"]):
            all_rows.append(row(f"song:{song}/slot{placed['position']}/formation", "member.formation", "converted",
                                handler=("sifac_port_formation (projected deck by source X)" if "projection" in formation
                                         else "sifac_port_formation (middle slot = centre, sides by source X)"),
                                target={**placed, "sourceX": round(x, 4)}))
        for number, warning in enumerate(formation["warnings"], 1):  # not `index`: that is the P0 entry index
            all_rows.append(row(f"song:{song}/formation/warning{number}", "member.formation", "approximated",
                                reason=f"WARNING: {warning}"))
    for position, member, suit in p2["roster"]:
        all_rows.append(row(f"song:{song}/slot{position}/costume", "member.costume", "approximated",
                            reason=f"SIFAS has no SIFAC arcade costume; the member's default 3D suit {suit} "
                                   "(highest m_suit display_order) plays, and any owned suit can be chosen in the deck."))
    all_rows += profile_rows(song, p9)
    lip_records = {f"song:{song}/lips/calibration"}
    if run.path("p7-lips.json").is_file():  # sifac_port_lips: one row per slot
        import sifac_port_lips

        lip_rows, lip_ids = sifac_port_lips.ledger_rows(song, json.loads(run.path("p7-lips.json").read_text()))
        all_rows += lip_rows
        lip_records = set(lip_ids)
    elif group is None:
        lip = p7["solo"].get("lipCalibration")
        all_rows.append(row(f"song:{song}/lips/calibration", "lips.weights", "approximated",
                            reason="Uncalibrated source cue weights (1.0): the config turns the lip context "
                                   "calibration off." if lip is None else json.dumps(lip)))
    else:
        all_rows.append(row(f"song:{song}/lips/calibration", "lips.weights", "approximated",
                            reason="Uncalibrated source cue weights (1.0) on every slot "
                                   f"({', '.join(str(item['slot']) for item in group['lips'])}): the config turns "
                                   "the lip context calibration off."))
    # The enumeration comes from the readers, not from the rows: a reader record with no row is UNMAPPED.
    enumerated = sorted({f"song:{song}/pac/{entry}" for entry in index["entries"]} |
                        {f"song:{song}/input/{name}" for name in p0["inputs"]} |
                        {f"song:{song}/music/{field}" for field in rows_module.MUSIC_FIELDS} |
                        set(rows_module.stage_event_identities(song, btlb["events"], btlb["tracks"])) |
                        {f"song:{song}/slot{position}/costume" for position, _, _ in p2["roster"]} |
                        ({f"song:{song}/slot{position}/formation" for position, _, _ in p2["roster"]}
                         if formation is not None else set()) |
                        {f"song:{song}/jacket"} | lip_records | set(profile_records(song)))
    import sifac_port_motion_rows  # the authored motion tracks P3 dropped (rows and their record identities)
    motion_rows, motion_records = sifac_port_motion_rows.dropped_track_rows(song, run.state["P3"])
    all_rows += motion_rows
    enumerated = sorted({*enumerated, *motion_records})
    import sifac_port_effects as effects  # donor effects, length, stage-effect shell, flare D22 (fx1-fx3)

    all_rows += effects.ledger_rows(song, p7=p7, p9=p9, overlay=overlay, flare_events=sum(event["type"] == 100
                                                                        for event in btlb["events"]))
    all_rows += folder_timeline_rows(song, c.get("folderTimelines"), stage_source=btlb.get("source_path"))
    pack_timeline = _pack_timeline(run)
    projected = ()
    if "projection" in p2.get("template", {}):
        from sifac_port_slots import verify

        verify(pack_timeline, len(p2["roster"]))
        projected = p7["templateSlot"]["detached"]
    donors = donor_rows(timeline_tracks(pack_timeline), detached=effects.detached_paths(p7), projected=projected)
    if run.path("p7-face.json").is_file():  # sifac_port_face: face rows per slot, F0
        import sifac_port_face

        receipt = json.loads(run.path("p7-face.json").read_text())
        btlb = run.path("src", receipt["charaBtlb"]["name"]).read_bytes() if "charaBtlb" in receipt else None
        all_rows, enumerated, donors = sifac_port_face.ledger(receipt, song, all_rows, enumerated, donors, btlb)
    document = ledger.document(song, all_rows, enumerated, donors=donors)
    run.path("ledger.json").write_text(json.dumps(document, indent=1, ensure_ascii=False) + "\n")
    return {"summary": document["summary"], "sha256": document["sha256"], "findings": document["findings"][:20],
            "deliveryNote": ledger.delivery_note_rows(document)}


def _pack_timeline(run):
    """The plaintext main Timeline the pack ships (decrypted from the pack's own payload)."""
    import nodescale_safe

    pack = run.path(run.state["P10"]["pack"])
    block = _pack_catalog(pack)["catalogs"]["asset_a_en.db"]["live_timeline"]
    columns = block["columns"]
    key = run.state["P9"]["timelineKey"]
    names = [values[columns.index("pack_name")] for _, values in block["rows"]
             if values[columns.index("asset_path")] == key]
    check(len(names) == 1, f"The pack catalog does not name exactly one main Timeline pack for {key!r}.")
    return nodescale_safe.pack_payloads(pack)["static/" + names[0]]


def install_check(shipped, stock):
    """The MV install check (registration's mv_studio_native_assets._validate_timeline, Android) of the shipped main
    Timeline against its stock template: {"ok": True, "faces": {lane: [copy ids]}, "faceCopies": n, "takes": n,
    "cameras": n} or {"ok": False, "error": the install message}."""
    import time

    import mv_studio_native_assets as native

    try:
        summary = native._validate_timeline(shipped, stock, native.PLATFORMS["android"][1],
                                            time.monotonic() + INSTALL_CHECK_SECONDS)
    except ValueError as error:
        return {"ok": False, "error": str(error)}
    faces = {str(lane): ids for lane, ids in summary["faces"].items()}
    return {"ok": True, "faces": faces, "faceCopies": sum(len(ids) for ids in faces.values()),
            "takes": summary["takes"], "cameras": summary["cameras"]}


def p11_gates(run):
    import sifac_port_gates as gates

    c = run.config
    pack = run.path(run.state["P10"]["pack"])
    results = []
    results.append(gates.gate_nodescale(pack, c["tools"]["nodescaleGate"], run.path("source-travel.json"),
                                        run.path(".")))
    roles = _payload_roles(run, pack)
    results.append(gates.gate_same_member(pack, roles))
    catalog = _pack_catalog(pack)
    results.append(gates.gate_lighting(json.loads(run.path("pack-result.json").read_text()), catalog))
    results.append(gates.gate_ledger(json.loads(run.path("ledger.json").read_text())))
    results.append(gates.gate_size(pack))
    shipped = _pack_timeline(run)
    timeline_check = install_check(shipped, run.path("cache/timeline.unity3d").read_bytes())
    results.append(gate_fx(run, pack, catalog, shipped))
    if c.get("installScenarios", True):
        results.append(gates.gate_install(c["stock"], pack, run.state["P9"]["liveId"], run.path("."),
                                          previous=[Path(p) for p in c.get("previousPacks", ())],
                                          neighbours=run.neighbours, timeline=timeline_check))
    if "projection" in run.state["P2"].get("template", {}):
        import sifac_port_slots

        install = next((r for r in results if r["gate"] == "G-INSTALL"), None)
        results.append(sifac_port_slots.gate(shipped, catalog, run.state, install))
    if run.path("p7-lips.json").is_file():
        import sifac_port_lips

        results.append(sifac_port_lips.gate(shipped, run.path(".")))
    import sifac_port_face

    results.append(sifac_port_face.gate(shipped, run.path("."), c, install=timeline_check))
    document = {"schema": "sifac-port-gates/1", "song": c["song"], "pack": run.state["P10"]["pack"],
                "packSha256": run.state["P10"]["sha256"], "pass": all(item["pass"] for item in results),
                "gates": results}
    run.path("gates.json").write_text(json.dumps(document, indent=1, default=str) + "\n")
    return {"pass": document["pass"], "gates": {item["gate"]: item["pass"] for item in results}}


def gate_fx(run, pack, catalog, shipped):
    """G-FX (sifac_port_effects.gate_effects) on the shipped Timeline and catalog."""
    import nodescale_safe
    import sifac_port_effects as effects

    return effects.gate_effects(shipped, catalog, nodescale_safe.pack_payloads(pack),
                                duration=run.state["P6"]["durationSeconds"], p7=run.state["P7"],
                                p9=run.state["P9"])


def folder_timeline_rows(song, timelines, *, stage_source=None):
    """P12 rows of FOLDER_TIMELINE_RULE (D16): a timeline named after another song id, read as the song's own. The
    stage BTLB the port read must itself carry a source path in the song's folder (stage_source: its parsed path)."""
    from sifac_port_ledger import row
    from sifac_port_source import FOLDER_TIMELINE_RULE, source_folder

    for item in timelines or ():
        check(item["kind"] != "stage" or source_folder(stage_source) == song,
              f"{song}: the stage timeline read at P0 has the source path {stage_source!r}, not one in its own folder "
              "(FOLDER_TIMELINE_RULE).")
    return [row(f"song:{song}/folderTimeline/{item['file']}", "timeline.folderName", "approximated",
                reason=FOLDER_TIMELINE_RULE, target=item) for item in timelines or ()]


def _pack_catalog(pack):
    import zipfile

    with zipfile.ZipFile(pack) as archive:
        return json.loads(archive.read("catalog/standalone.json"))


def _payload_roles(run, pack):
    """{payload sha256 (plaintext key used by nodescale_safe.pack_payloads): role} from the pack catalog tables."""
    import nodescale_safe

    payloads = nodescale_safe.pack_payloads(pack)
    catalog = _pack_catalog(pack)
    tables = catalog["catalogs"]["asset_a_en.db"]
    packs = {}
    for table, role in (("live_timeline", "timeline"), ("stage", "stage"), ("member_model", "member_model"),
                        ("live_prop_skeleton", "prop")):
        block = tables.get(table)
        if not block:
            continue
        columns = block["columns"]
        for _, values in block["rows"]:
            packs[values[columns.index("pack_name")]] = role
    body_keys = set(run.state["P9"]["bodyPacks"])
    roles = {}
    for name in payloads:
        stem = Path(name).name
        role = "body" if stem in body_keys else packs.get(stem, "other")
        roles[name] = role
    return roles


def gate_repro_runs(run, other):
    """G-REPRO over two clean runs: the same pack bytes and the same ledger."""
    import sifac_port_gates as gates

    check("P10" in run.state and "P12" in run.state, "G-REPRO needs P10 and P12 in this run.")
    theirs = {name: json.loads((other / "steps" / f"{name}.json").read_text())["result"] for name in ("P10", "P12")}
    pack = gates.gate_repro(run.path(run.state["P10"]["pack"]), other / theirs["P10"]["pack"])
    ledger_same = run.state["P12"]["sha256"] == theirs["P12"]["sha256"]
    return {"gate": "G-REPRO", "pass": pack["pass"] and ledger_same, "pack": pack,
            "ledger": {"this": run.state["P12"]["sha256"], "other": theirs["P12"]["sha256"]},
            "runs": [str(run.work), str(other)]}


def derive_config(args, work):
    """--song mode: the config from the inventory, host file and stage registry; written to WORK/config.json."""
    sys.path[:0] = [str(Path(__file__).resolve().parent)]
    import sifac_port_config as derive
    import sifac_port_tools
    import sifac_stage_registry

    host = derive.load_json(args.host)
    registry_path = (args.stages or sifac_stage_registry.REGISTRY).resolve()
    start, clock = utc(), time.monotonic()
    try:
        stages = sifac_stage_registry.load(registry_path)
        config = derive.derive(args.song, inventory=derive.load_json(host["songsJson"]), host=host, stages=stages,
                               stage_id=args.stage, revision=args.revision, registry_path=registry_path)
    except (derive.ConfigError, sifac_stage_registry.RegistryError, sifac_port_tools.ToolPinError) as error:
        raise PortError(f"{args.song} on {args.stage}: {error}") from error
    face_profile = getattr(args, "face_profile", None)
    if face_profile is not None:  # the default profile adds nothing: the derived config stays as it was
        import sifac_port_face

        config = sifac_port_face.profile_config(config, face_profile)
    config["inputs"]["p0"] = str(Path(host["dataRoot"]).resolve() / args.song / work.name)
    work.mkdir(parents=True, exist_ok=True)
    target = work / "config.json"
    text = json.dumps(config, indent=1, ensure_ascii=False) + "\n"
    if target.is_file():
        check(target.read_text() == text, f"{target} holds another config; use a fresh WORK or the config form")
    else:
        target.write_text(text)
    return config, {"step": "PC", "start_utc": start, "end_utc": utc(), "seconds": round(time.monotonic() - clock, 3),
                    "rc": 0, "inputs_sha": sha256(canonical([args.song, args.stage, args.revision, host, stages])
                                                  .encode()).hexdigest(),
                    "outputs_sha": {"config.json": sha256(text.encode()).hexdigest()}}


def p_intake(run):
    import sifac_port_config as derive

    receipt = derive.intake(run.config, run.config["inputs"]["p0"])
    run.path("intake.json").write_text(json.dumps(receipt, indent=1) + "\n")
    return receipt


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("paths", type=Path, nargs="+", metavar="[CONFIG] WORK")
    parser.add_argument("--song", help="derive the config of this SIFAC song id (needs --stage and --host)")
    parser.add_argument("--stage", help="stage registry id, e.g. st011")
    parser.add_argument("--host", type=Path, help="host file: tool, stock, Blender, ZIP and data paths")
    parser.add_argument("--stages", type=Path, help="stage registry (default: the committed sifac_stage_registry.json)")
    parser.add_argument("--revision", type=int, default=1, help="base revision n of the pack name -B<n>")
    parser.add_argument("--until", choices=STEPS)
    parser.add_argument("--bulk-inputs-sha256", help="build digest from the bulk driver for step resumption")
    parser.add_argument("--force", action="append", choices=STEPS, default=[])
    parser.add_argument("--repro-against", type=Path, metavar="OTHER_WORK",
                        help="G-REPRO: compare this run's pack and ledger with another clean run of the same config")
    parser.add_argument("--neighbour-pack", type=Path, action="append", default=[], metavar="PACK",
                        help="G-INSTALL: another song's pack on the same stage, installed before this one")
    parser.add_argument("--face-profile", choices=("base", "qa", "off"),
                        help="(with --song) face step profile; default base (every eye / gaze / blink / expression "
                             "option); off keeps only F0 (template eye and spare lip clips zeroed)")
    args = parser.parse_args(argv)
    if args.song is None and args.face_profile is not None:
        parser.error("--face-profile goes with --song; in the config form put \"face\" in the config")
    if args.song is not None:
        if len(args.paths) != 1 or not args.stage or not args.host:
            parser.error("--song needs --stage, --host and exactly one path (WORK)")
        work = args.paths[0].resolve()
        config, derived = derive_config(args, work)
    else:
        if len(args.paths) != 2:
            parser.error("give CONFIG WORK, or --song ID --stage stNNN --host HOST.json WORK")
        config, derived = json.loads(args.paths[0].read_text()), None
        work = args.paths[1].resolve()
    # Tools run with cwd=/ (run_trusted), so every path the driver passes on must be absolute.
    run = Run(config, work, args.force, args.neighbour_pack, bulk_inputs=args.bulk_inputs_sha256)
    if derived is not None:
        run._log(derived["step"], derived["start_utc"], derived["end_utc"], derived["seconds"], derived["rc"],
                 derived["inputs_sha"], derived["outputs_sha"])
    with tool_environment(config), work_tmp(run):
        for name, inputs, outputs, function in step_plan(run):
            run.step(name, inputs(), outputs(), lambda function=function: function(run))
            if name == args.until:
                break
        repro = None
        if args.repro_against is not None:
            repro = gate_repro_runs(run, args.repro_against.resolve())
            run.path("repro.json").write_text(json.dumps(repro, indent=1) + "\n")
    c = config
    summary = {"song": c["song"], "work": str(run.work), "steps": {k: ("ok") for k in run.state},
               "pack": run.state.get("P10"), "gates": run.state.get("P11"), "repro": repro}
    print(json.dumps(summary, indent=1, default=str))


def step_plan(run):
    """[(step, inputs(), outputs(), function)] in run order. Each inputs() is evaluated just before its step runs.

    A step's inputs carry the version of its rule (P0: the chart rule, P9: the member rows and menu row rule, P12: the
    compose rule rows), so a WORK made before a rule change runs that step again instead of resuming its old result."""
    import sifac_port_effects as effects
    import sifac_port_slots as slot_plan

    c = run.config
    src = lambda name: run.path("src", name)  # noqa: E731
    default_scene = src(f"scene_{c['song']}_000_default.btlb")
    p0 = Path(c["inputs"]["p0"])
    intake = c["inputs"].get("intake")
    plan = [] if intake is None else [
        ("PI", lambda: {"spec": canonical(intake), "p0Files": canonical(c["inputs"]["p0Files"]), "p0": str(p0)},
         lambda: [str(p0 / Path(name).name) for name in (*sorted(intake["songPacs"]), *c["inputs"]["p0Files"])],
         p_intake)]
    plan += [
        ("P0", lambda: {"liveDatas": Path(c["inputs"]["liveDatas"]), "songs": Path(c["inputs"]["songsJson"]),
                        "rule": P0_RULE, "stagePac": (c.get("stage") or {}).get("pacSha256"),
                        **{n: p0 / n for n in sorted(os.listdir(p0))}}, lambda: [], p0_source),
        ("P2", lambda: {"stock": file_sha256(Path(c["stock"]) / "assets/db/gl/masterdata.db"),
                        "P0": canonical(run.state["P0"]["music"]),
                        **({"rule": slot_plan.RULE if c["song"] in slot_plan.CASTS else P2_RULE,
                            "lyrics": src(c["lyrics"])}
                           if len(run.state["P0"]["music"]["slots"]) > 1 else {})},
         lambda: ["cache/timeline.unity3d", "cache/body1.unity3d", "cache/audio-template.acb",
                  "cache/preview-template.acb"], p2_stock),
        ("P6", lambda: {"awb": p0 / c["inputs"]["awb"], "score": src(score_name(run)),
                        "template": run.path("cache/audio-template.acb"), "rule": PREVIEW_RULE,
                        "previewTemplate": run.path("cache/preview-template.acb"),
                        "previewWindow": canonical(run.state["P0"]["music"].get("previewWindowCandidateUs"))},
         lambda: [], p6_audio),
        ("P3", lambda: {**({"clockRule": "exact-source-grid/1"} if c["song"] == "1380" else {}),
                        "P2": canonical(run.state["P2"]["roster"]), "clock": run.state["P0"]["music"]
                        ["sourceFrameAtAudioZero"], "extent": canonical([run.state["P6"][k] for k in
                                                                         ("sourceFrames", "sourceRate")])},
         lambda: [f"p3/body{n}.unity3d" for n in range(1, len(run.state["P0"]["music"]["slots"]) + 1)], p3_motion),
        ("P7", lambda: {"template": run.path("cache/timeline.unity3d"), "body": run.path("p3/body1.unity3d"),
                        "camera": src(c["camera"]), "lyrics": src(c["lyrics"]), "P6": canonical(run.state["P6"]),
                        **({"bodies": canonical(run.state["P3"])} if len(run.state["P2"]["roster"]) > 1 else {}),
                        **slot_rule(run), **_p7_rules(run), "effects": effects.P7_RULE},
         lambda: _p7_outputs(run), p7_port_effects),
        ("P1", lambda: {"btlb": src(c["stageBtlb"]), "timeline": run.path("p7-timeline.unity3d"),
                        "stage": canonical(c["stage"]), "takes": "referenced-clips/1",
                        "camera": src(c["camera"]),
                        "interest": rig if (rig := src(c["camera"]).with_suffix(".bmarc")).is_file() else None,
                        "performance": "native-fx-and-camera/2",
                        "defaultScene": default_scene if default_scene.is_file() else None},
         lambda: ["p1/compose/timeline.unity3d", "p1/layers/r6-stage.unity3d", "p1/compose/report.json"], p1_stage),
        ("P9", lambda: {"timeline": run.path("p1/compose/timeline.unity3d"), "stage": run.path("p1/layers/r6-stage.unity3d"),
                        "bodies": canonical(run.state["P3"]), "epoch": c["buildEpoch"], "rule": P9_RULE,
                        "profileLive": c.get("sifasMatchLive"), "title": run.state.get("P0", {}).get("title"),
                        "effects": effects.SHELL_RULE, **effects.shell_inputs(c),
                        **({"slots": slot_plan.RULE} if c["song"] in slot_plan.CASTS else {})},
         lambda: ["p9-fixture/registration.json", "p9-stage-effect.json"], p9_register),
        ("P10", lambda: {"revision": c.get("baseRevision"), "fixture": run.path("p9-fixture/registration.json"),
                         "pac": Path(c["stage"]["pac"]),
                         **({"slotCatalogs": {f.name: file_sha256(f) for f in
                                              run.path("p9-fixture/assets/db/gl").glob("asset_a_*.db")}}
                            if c["song"] in slot_plan.CASTS else {})},
         lambda: [], p10_pack),
        ("P12", lambda: {"pack": canonical(run.state["P10"]), "stageLedger": Path(c["stage"]["ledger"]),
                         **({"projection": canonical(run.state["P7"]["templateSlot"])} if c["song"] in slot_plan.CASTS
                            else {}), "faceLedger": "face.grow/2", "rule": P12_RULE, "faceRule": FACE_RULE, "lipRule": LIP_RULE,
                         "effects": [effects.P7_RULE, effects.SHELL_RULE, effects.FLARE_RULE, "native-fx-and-camera/2"],
                         "composeReport": run.path("p1/compose/report.json"),
                         **({"folderTimelines": canonical(c["folderTimelines"])} if c.get("folderTimelines") else {})},
         lambda: ["ledger.json"], p12_ledger),
        ("P11", lambda: {"pack": canonical(run.state["P10"]), "ledger": run.path("ledger.json"), "fx": "G-FX/4",
                         "catalog": "mv-region-languages/1",
                         **({"slots": slot_plan.RULE} if c["song"] in slot_plan.CASTS else {}),
                         **({"neighbours": [file_sha256(path) for path in run.neighbours]} if run.neighbours else {})},
         lambda: ["gates.json"], p11_gates),
    ]
    return plan


if __name__ == "__main__":
    main()
