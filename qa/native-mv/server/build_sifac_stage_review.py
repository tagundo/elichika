"""Bind reviewed SIFAC cue windows to a .sifasmv playback target."""

import argparse
import json
from pathlib import Path
import sys

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))

import mv_song_pack
import mv_song_stage_review
from mv_song_catalog_delta import validate_delta


def build_review(package_path, target, stage, effects, *, expected_sha256=None):
    """Verify the catalog and both payloads before labeling the selected revision."""
    with mv_song_pack._archive(package_path, expected_sha256=expected_sha256) as archive:
        package = mv_song_pack._read_package(archive)
        if target not in package.profiles:
            raise ValueError("The MV package does not have the selected playback target.")
        profile = package.profiles[target]
        delta = mv_song_pack._read_catalog(archive, f"catalog/{target}.json", profile.catalog)
        packs = {Path(path).name for path in profile.files if mv_song_pack.PACK_PATH.fullmatch(path)}
        identity = validate_delta(delta, live_id=package.live_id, asset_id=package.asset_id, pack_names=packs)
        bindings = identity.get("stageReviewPacks")
        if bindings is None:
            raise ValueError("The selected MV catalog does not resolve a single stage and timeline pair.")

        review = {"schema": 1, "stage": stage, **bindings, "effects": effects}
        mv_song_stage_review.encode(review)
        for pack in bindings.values():
            content = profile.files[f"static/{pack}"]
            mv_song_pack._copy_verified(archive, f"payload/{content.sha256}", content, lambda _: None)
    return review


def _parsed_effects(stage_pac, stage_timeline, score, duration):
    from webtools.core import sifac_stage_program, sifac_stage_source, sifac_stage_timeline

    with stage_timeline.open("rb") as file:
        timeline = file.read(sifac_stage_timeline.MAX_FILE_BYTES + 1)
    cues = sifac_stage_source.read_cues(stage_pac, expected_sha256=None)
    lead, tempos = sifac_stage_program.score_clock(score)
    lanes = sifac_stage_program.compile_cues(timeline, cues, audio_lead=lead, tempos=tempos,
                                             source_id="stage-review", duration=duration)
    effects = []
    kinds = {1: "animation", 2: "laser", 3: "spotlight"}
    for lane in lanes:
        for event in lane["events"]:
            start = event["start"]
            end = start + event["duration"]
            if end <= start:
                continue
            values = event["values"]
            command, ordinal = values["sourceCueOrder"]
            effect = {"id": f"btlb-{command}-gmk-{ordinal}", "name": event["label"],
                      "kind": kinds.get(values["sourceCueKind"], "effect"), "start": start, "end": end,
                      "state": "parsed", "source": f"BTLB group {values['gimmickGroup']}, GMK {ordinal}"}
            if values["sourceCueKind"] not in kinds:
                effect["note"] = "Source command window. Review the effect lifetime and overlaps in the original renderer."
            effects.append(effect)
    return sorted(effects, key=lambda effect: (effect["start"], effect["id"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    parser.add_argument("--target", choices=mv_song_pack.TARGETS, required=True)
    parser.add_argument("--stage", required=True, help="Source stage identifier, such as st013.")
    parser.add_argument("--sha256", help="Optional hash for an already pinned MV package.")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--effects", type=Path, help="Reviewed effect rows as a JSON array.")
    source.add_argument("--stage-pac", type=Path, help="Generate parsed rows from ordinary stage group commands.")
    parser.add_argument("--stage-timeline", type=Path)
    parser.add_argument("--score", type=Path)
    parser.add_argument("--duration", type=float)
    parser.add_argument("--modtools", type=Path, default=REPO / "modtools",
                        help="ModTools checkout for reading the original SIFAC cue files.")
    args = parser.parse_args()

    try:
        source_fields = (args.stage_timeline, args.score, args.duration)
        if args.effects is not None:
            if any(value is not None for value in source_fields):
                parser.error("--effects cannot be combined with source timing inputs.")
            with args.effects.open("rb") as file:
                raw = file.read(mv_song_pack.MAX_JSON + 1)
            if len(raw) > mv_song_pack.MAX_JSON:
                raise ValueError("The effect plan exceeds the MV JSON size limit.")
            effects = mv_song_pack._json(raw)
        else:
            if any(value is None for value in source_fields):
                parser.error("--stage-pac requires --stage-timeline, --score, and --duration.")
            sys.path.insert(0, str(args.modtools.resolve(strict=True)))
            effects = _parsed_effects(args.stage_pac, *source_fields)
        review = build_review(args.package, args.target, args.stage, effects, expected_sha256=args.sha256)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(review, indent=2, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
