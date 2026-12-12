"""Run a stage compose script with the stage animation slot read from its --timeline (any SIFAS stock template).

usage: python stage_compose_slot.py COMPOSE_SCRIPT [compose arguments ...]

stage_timeline_transforms.write_timeline installs the song's stage clip on one AnimationTrack of the Timeline. It pins
that track to the 12035 solo donor (TIMELINE_CAB, TRACK, BINDINGS, TRACK_PATH). A group port uses a template with the
same member count (12085, 10015, ...), whose slot has other ids. This runner finds the slot by structure
(sifac_port_group_timeline.stage_clip_slot: the one Animator-bound AnimationTrack under /StageEffect/Expert/Control/
with one local clip), checks that the rule reproduces the 12035 pins when the Timeline is the 12035 donor, sets the
four constants for this run only (and the two that stage_timeline_takes, the stored stage takes, copies), and then
runs the compose script unchanged. It prints the slot as one JSON line on
stderr. This directory is appended to sys.path (after the compose toolchain), so the toolchain's own modules win.
"""

import json
from pathlib import Path
import runpy
import sys


def set_stage_slot(timeline):
    """Read the stage animation slot of the Timeline bytes `timeline` by structure and set the stage_timeline_transforms
    (and stage_timeline_takes) constants to it for this process. Returns {"stageSlot": slot, "source": "pinned" or
    "structure"}, the line main() prints. The 12035 donor must reproduce the verified pins."""
    import stage_timeline_transforms as transforms
    from sifac_port_group_timeline import stage_clip_slot

    slot = stage_clip_slot(timeline)
    pinned = {"cab": transforms.TIMELINE_CAB, "track": transforms.TRACK, "bindings": transforms.BINDINGS,
              "trackPath": transforms.TRACK_PATH}
    if slot["cab"].casefold() == pinned["cab"].casefold():
        if {**slot, "cab": pinned["cab"]} != pinned:
            raise SystemExit(f"The stage slot rule {slot} does not reproduce the verified 12035 pins {pinned}.")
        source = "pinned"
    else:
        transforms.TIMELINE_CAB, transforms.TRACK = slot["cab"], slot["track"]
        transforms.BINDINGS, transforms.TRACK_PATH = slot["bindings"], slot["trackPath"]
        # Stored stage takes (stage_timeline_takes) copy TIMELINE_CAB and TRACK when they are imported; a copy made
        # before this run gets the slot too, so stored-take override tracks go under the same stage track.
        takes = sys.modules.get("stage_timeline_takes")
        if takes is not None:
            takes.TIMELINE_CAB, takes.TRACK = slot["cab"], slot["track"]
        source = "structure"
    return {"stageSlot": slot, "source": source}


def main():
    here = str(Path(__file__).resolve().parent)
    script, arguments = sys.argv[1], sys.argv[2:]
    timeline = Path(arguments[arguments.index("--timeline") + 1])
    sys.path.append(here)
    print(json.dumps(set_stage_slot(timeline.read_bytes())), file=sys.stderr, flush=True)
    sys.argv = [script, *arguments]
    runpy.run_path(script, run_name="__main__")


if __name__ == "__main__":
    main()
