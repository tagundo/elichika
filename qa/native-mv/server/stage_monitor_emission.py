"""Follow the SIFAC monitor mode in the emission of 'monitor_' stage materials (ANALYSIS2 2026-12-11 action A5).

The stage monitor controller (eboot 0xbd6b0) collects the stage materials whose name starts with 'monitor_' (an
8-byte compare, so 'monitor' and 'mon_002' are not among them) and keeps each one's MAD gEmissionColor. Its mode
starts at 0 (0xbd073 / 0xbd14e call SetMonitorMode 0xbd1c0 with 0). A song's opcode 114 monitor command
(``sifac_stage_special_controls.read_monitor_commands``) sets mode 0..2 for selectors 0..2 and mode 3, logo, for
selectors 3..9 (0xbdd8f; other selectors are ignored); a command whose first word is not 0 applies only in game
state 4, not in normal play. SetMonitorMode restores the kept gEmissionColor in modes 0..2 and writes (0, 0, 0, 1)
in mode 3 (0xbd473, rodata 0x633100).

The material names, the logo colour and the zero ll3monitor term come from ModTools ``sifac_stage_special_controls``
(``is_monitor_material``, ``monitor_emission``), and a command's effect on gEmissionColor from its
``gEmissionColorSource`` ("logo" or "mad"). A 'monitor_' material on the stage emission shader (an ll3model program)
therefore takes ``source_emission_rgba`` with ``logo=True`` while the song is in logo mode, and its MAD emission
otherwise. Where the two differ, this adds a
step curve per colour channel to the stage material curves; the material keeps its MAD (mode 0) emission at rest.
A command at source frame f > 0 takes effect at audio_lead / 1000 + f / 60 seconds and one at frame 0 at 0, the
clock of the stage cue program (``sifac_stage_program.compile_cues``). An ll3monitor material has no emission term
at all (``stage_shader_emission.MONITOR_RULE``) and is never bound to the stage emission shader.
"""

from stage_scene_fixture import require
from stage_shader_emission import MONITOR_RULE, source_emission_rgba


SCHEMA = "sifac-monitor-emission/1"
LOGO_MODE = 3
_CHANNELS = "rgb"
_FPS = 60
CLOCK_RULE = ("an opcode 114 command at source frame f > 0 applies at audio_lead / 1000 + f / 60 s and one at frame 0 "
              "at 0 s (the stage cue program clock); only commands whose first word is 0 apply in normal play")


def monitor_modes(commands, *, audio_lead, duration):
    """Return the normal-play monitor mode as [[start, stop, mode], ...] covering [0, duration], mode 0 first.

    A command whose ``gEmissionColorSource`` is "logo" (it writes ``LOGO_EMISSION_COLOR``) gives mode 3; one that
    writes back the MAD value gives its selector 0..2."""
    from webtools.core.sifac_stage_special_controls import LOGO_EMISSION_COLOR

    require(0 < duration <= 3600, "Choose the source soundtrack's measured duration.")
    changes = [[0., 0]]
    for row in commands:
        if "brightness" in row or not row["appliesInNormalPlay"] or row["mode"] is None:
            continue  # opcode 115 fades, game-state-4 commands and ignored selectors
        frame, selector, effect = row["sourceFrame"], row["selector"], row["gEmissionColorSource"]
        onset = audio_lead / 1000 + frame / _FPS if frame else 0.
        if onset >= duration:
            continue
        if effect == "logo":
            require(row["gEmissionColor"] == list(LOGO_EMISSION_COLOR), "A logo monitor command has another colour.")
            mode = LOGO_MODE
        else:
            require(effect == "mad" and 0 <= selector < LOGO_MODE, "Unknown SIFAC monitor command effect.")
            mode = selector
        require(onset >= changes[-1][0], "The source monitor commands are not in time order.")
        if onset == changes[-1][0]:
            changes[-1][1] = mode
        else:
            changes.append([onset, mode])
    windows = []
    for (start, mode), stop in zip(changes, [*(row[0] for row in changes[1:]), duration]):
        if windows and windows[-1][2] == mode:
            windows[-1][1] = stop
        else:
            windows.append([start, stop, mode])
    return windows


def monitor_logo_curves(stage_timeline, emission_sources, drawn, curves=(), *, audio_lead, duration):
    """Return (material curves, receipt or None) for the drawn 'monitor_' emission materials of a song.

    ``drawn``: the stage material names that draws use. ``curves``: the material curves already compiled; a
    'monitor_' material that needs a logo curve may not have another emission curve (not modelled).
    """
    from webtools.core.sifac_stage_material_motion import _merge_segments, _native_keys
    from webtools.core.sifac_stage_special_controls import is_monitor_material, read_monitor_commands

    targets = {}
    for name in sorted(drawn):
        if not is_monitor_material(name):
            continue
        source = emission_sources.get(name)
        rest, logo = source_emission_rgba(name, source), source_emission_rgba(name, source, logo=True)
        if rest is not None and rest[:3] != logo[:3]:
            targets[name] = rest, logo
    if not targets:
        return [], None
    windows = monitor_modes(read_monitor_commands(stage_timeline), audio_lead=audio_lead, duration=duration)
    logo_windows = [(start, stop) for start, stop, mode in windows if mode == LOGO_MODE]
    if not logo_windows:
        return [], None
    animated = {(curve["material"], curve["property"]) for curve in curves}
    result = []
    for name, (rest, logo) in targets.items():
        for axis, channel in enumerate(_CHANNELS):
            prop = f"_EmissiveColor.{channel}"
            if rest[axis] == logo[axis]:
                continue
            require((name, prop) not in animated, f"The monitor material '{name}' also has a source emission curve, "
                                                   "whose logo-mode emission is not modelled.")
            segments = [(start, stop, logo[axis], 0., 0) for start, stop in logo_windows]
            result.append({"material": name, "property": prop,
                           "keys": _native_keys(_merge_segments(segments, rest[axis], duration))})
    receipt = {"schema": SCHEMA, "rule": MONITOR_RULE, "clock": CLOCK_RULE, "modes": windows,
               "logoWindows": [list(window) for window in logo_windows],
               "materials": {name: {"rest": list(rest[:3]), "logo": list(logo[:3])} for name, (rest, logo)
                             in targets.items()}}
    return result, receipt
