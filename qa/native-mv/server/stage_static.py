"""Static stages: a song that gives the stage no stage command (maintainer decision D02 static (a), 2026-12-11).

In the source a gimmick moves only when a song cue starts it, so a stage the song gives no cue shows its BML rest pose
and nothing more (r21 A9: gimmick play 0x22de20 is reached only from the song-control handlers; static nodes keep
their load-time matrices). ModTools ``compile_cues`` then raises ``NoStageCues`` with a typed reason. Three reasons
mean the source data itself has no stage command for this stage in this song:

- ``no_op299``: the ordinary (3, 1) track has no op 299 command and no op 2xx command selects a record of the stage;
- ``no_op299_record``: op 299 commands exist, but no laned record of the stage has their groups, so the original plays
  nothing for them;
- ``past_duration``: every op 299 command that selects a record starts at or after the song's duration.

Only those install the stage without cue movement, with the outcome in the receipt (``staticStage``) and in the
standalone material-target descriptor, which lets ``stage_timeline_transforms.install`` accept the empty motion. The
other reasons stay refusals: ``unit_stage_commands`` (op 2xx unit commands drive the stage, but the unit stage command
compiler is not wired), ``no_ordinary_track`` (no single (3, 1) track: which one the engine reads is not decoded) and
the caller errors ``no_soundtrack`` / ``bad_duration``.

The ledger also names two limits (``STATIC_EDITOR_GAP``, ``STATIC_DEVICE_CHECK``). The editor MVSTG packet
(``stage_scene_motion.encode_motion``) needs at least one curve, so a static stage whose motion document has none
installs through the standalone Timeline route only and has no MV studio editor form (one that keeps a monitor curve,
such as st101 with 0540, still has one). And no device has played a
static stage yet; the batched device check takes it, including the song's monitor-mode material curves that a static
stage still carries (st101 with 0540: 3 'monitor_' curves; that the engine applies the monitor mode on a stage with no
stage command is plausible but not traced).
"""

STATIC_STAGE_REASONS = ("no_op299", "no_op299_record", "past_duration")
STATIC_STAGE_RULE = (
    "D02 static (a): a song whose stage timeline gives this stage no stage command (ModTools NoStageCues no_op299, "
    "no_op299_record or past_duration) installs it without cue movement, its BML rest pose as in the source (r21 A9: "
    "a gimmick moves only when a song cue starts it); cues missing because a compiler is not wired "
    "(unit_stage_commands) or an unusable cue source (no_ordinary_track, no_soundtrack, bad_duration) stay refused")
STATIC_EDITOR_GAP = (
    "the editor MVSTG packet (stage_scene_motion.encode_motion) needs at least one curve, material curve, laser "
    "motion, member-lighting flag or stored take, so a static stage whose motion document has none installs through "
    "the standalone route only and has no MV studio editor form (ledgered; an empty editor packet would need a "
    "runtime change)")
STATIC_DEVICE_CHECK = (
    "D02 static (a): no device has played a static stage. In the batched device check, install the song with this "
    "static stage (standalone route) and check that the MV plays to its end, that the stage stays in its rest pose "
    "with no take and no laser, and that any 'monitor_' material curve the song's monitor-mode commands still drive "
    "plays (that the engine applies the monitor mode on a stage with no stage command is not traced)")


def stage_cue_tracks(stage_timeline, cues, **options):
    """(tracks, static ledger or None): ModTools ``compile_cues(stage_timeline, cues, **options)``; a ``NoStageCues``
    whose reason is in ``STATIC_STAGE_REASONS`` gives no track and the ledger {"rule", "reason", "message",
    "details", "editor" (``STATIC_EDITOR_GAP``), "deviceChecks" ([{"check": "staticStage", "rule":
    ``STATIC_DEVICE_CHECK``}])}, any other outcome is raised."""
    from webtools.core import sifac_stage_program

    try:
        return sifac_stage_program.compile_cues(stage_timeline, cues, **options), None
    except sifac_stage_program.NoStageCues as outcome:
        if outcome.reason not in STATIC_STAGE_REASONS:
            raise
        return [], {"rule": STATIC_STAGE_RULE, "reason": outcome.reason, "message": str(outcome),
                    "details": outcome.details, "editor": STATIC_EDITOR_GAP,
                    "deviceChecks": [{"check": "staticStage", "rule": STATIC_DEVICE_CHECK}]}


def stage_laser_schedule(static_stage, compile_schedule, *args, **kwargs):
    """ModTools ``sifac_native_laser.compile_schedule(*args, **kwargs)`` (passed as ``compile_schedule``).

    The laser schedule compiles the same gimmick cue source (``stage["sourceCues"]``) on the same stage timeline, so
    for a static stage (``static_stage``: the ledger of ``stage_cue_tracks``) its cue compile ends with the same
    ``NoStageCues``: no laser is started, and the schedule is the one compile_schedule returns for a stage without
    a laser lane (no preset, no emitter). Any other outcome, and every outcome of a stage that is not static, is
    unchanged."""
    from webtools.core import sifac_native_laser, sifac_stage_program

    try:
        return compile_schedule(*args, **kwargs)
    except sifac_stage_program.NoStageCues as outcome:
        if static_stage is None or outcome.reason != static_stage["reason"]:
            raise
        return {"fps": sifac_native_laser._FPS, "presets": {}, "emitters": []}
