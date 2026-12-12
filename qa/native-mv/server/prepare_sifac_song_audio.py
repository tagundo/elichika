"""Compile a new SIFAS soundtrack from a SIFAC AWB and its source score."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from uuid import NAMESPACE_URL, uuid5

from prepare_sifac_0540_body_audio import check, run


def score_beat(lead_ms, tempos, sample_rate, samples):
    """Place score tempo changes on the untrimmed soundtrack's sample grid."""
    initial = tempos[0][1]
    lead_us = lead_ms * 1000
    phase = lead_us % initial
    # The lead is stored in integer milliseconds, unlike the tempo.
    if min(phase, initial - phase) <= 500:
        phase = 0
    first = round(phase * sample_rate / 1_000_000)
    segments = {first: 60_000_000 / initial}
    for time, period in tempos[1:]:
        start = round((lead_us + time) * sample_rate / 1_000_000)
        if start < samples:
            segments[start] = 60_000_000 / period
    if len(segments) == 1:
        return {"bpm": segments[first], "firstBeat": first / sample_rate}
    return {"segments": [{"startSample": start, "bpm": bpm} for start, bpm in segments.items()]}


def soundtrack(args, scratch, output):
    from mv_studio_native_assets import _read
    from webtools.core import cri_acb_write as writer, cri_audio_decode as decoder, cri_hca_encode, sifac_stage_program

    if not os.environ.get("ELICHIKA_HCA_LIBRARY"):
        library = scratch / "libelichika_hca.so"
        run("Host HCA decoder build",
            [args.cc, "-O2", "-shared", "-fPIC", args.modtools / "webtools/core/resources/cri_hca/clhca.c",
             "-o", library, "-lm"], 60)
        os.environ["ELICHIKA_HCA_LIBRARY"] = str(library)

    awb = _read(args.awb, ".awb", decoder.MAX_AWB_BYTES)
    lead, tempos = sifac_stage_program.score_clock(args.score)
    source, resampled = scratch / "source.wav", scratch / "sifas.wav"
    decoded = decoder.decode_single_awb(awb, source)
    run("Source soundtrack resampling", [args.ffmpeg, "-nostdin", "-v", "error", "-i", source,
                                        "-ar", str(cri_hca_encode.SAMPLE_RATE), "-ac", "2",
                                        "-c:a", "pcm_s16le", resampled], 120)
    pcm = cri_hca_encode.read_wav(resampled.read_bytes())
    rate = cri_hca_encode.SAMPLE_RATE
    beat = score_beat(lead, tempos, rate, len(pcm))
    source_sha = sha256(awb).hexdigest()
    sheet = f"music_{args.music_id:04d}"

    def guid(name):
        return uuid5(NAMESPACE_URL, f"elichika/sifac/{source_sha}/{name}").bytes

    def save(name, data):
        for kind in ("acb", "awb"):
            if data[kind] is not None:
                (output / f"{name}.{kind}").write_bytes(data[kind])

    template = (_read(args.template_acb, ".acb", decoder.MAX_ACB_BYTES),
                _read(args.template_awb, ".awb", decoder.MAX_AWB_BYTES))
    full = writer.make_cue(pcm, *template,
                           sheet=sheet, beat=beat, guid=guid(sheet), scratch_dir=scratch)
    save(sheet, full)
    proof = {"music": sheet, "sourceAwbSha256": source_sha, "sourceFrames": decoded["frames"],
             "sourceRate": decoded["rate"], "songSamples": len(pcm), "sampleRate": rate,
             "durationSeconds": len(pcm) / rate, "scoreLeadMs": lead, "beat": beat,
             "snrDb": round(full["snrDb"], 2)}
    if args.preview_acb:
        preview = sheet + "_SABI"
        template = (_read(args.preview_acb, ".acb", decoder.MAX_ACB_BYTES),
                    _read(args.preview_awb, ".awb", decoder.MAX_AWB_BYTES))
        # The stock preview length (the template _SABI waveform), as MV Studio and the 0540 build cut theirs.
        length = writer.template_info(*template)["sampleCount"]
        excerpt = writer.make_preview(pcm, *template, sheet=preview, start_seconds=args.preview_start,
                                      beat=beat, length_samples=length, guid=guid(preview), scratch_dir=scratch)
        check(excerpt["awb"] is not None, "The preview template does not produce an external AWB.")
        save(preview, excerpt)
        proof.update(preview=preview, previewStartSeconds=args.preview_start, previewStartSample=excerpt["startSample"],
                     previewSamples=excerpt["sampleCount"], previewTemplateSamples=length,
                     previewSnrDb=round(excerpt["snrDb"], 2))
    return proof


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("awb", "score", "template-acb", "template-awb", "modtools", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--music-id", type=int, required=True)
    parser.add_argument("--preview-acb", type=Path)
    parser.add_argument("--preview-awb", type=Path)
    parser.add_argument("--preview-start", type=float)
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--cc", default="cc")
    args = parser.parse_args()
    check(1 <= args.music_id <= 999999, "Choose the allocated numeric SIFAS music ID.")
    preview_inputs = (args.preview_acb, args.preview_awb, args.preview_start)
    check(all(value is None for value in preview_inputs) or all(value is not None for value in preview_inputs),
          "Supply both preview templates and the source preview start together.")
    check(not args.output.exists() and not args.output.is_symlink(), "Choose a fresh output directory.")
    os.umask(0o077)
    sys.path[:0] = [str(Path(__file__).resolve().parents[3]), str(args.modtools.resolve(strict=True))]
    with TemporaryDirectory(prefix=".sifac-song-audio-", dir=args.output.parent) as temporary:
        scratch = Path(temporary)
        ready = scratch / "prepared"
        ready.mkdir()
        proof = soundtrack(args, scratch, ready)
        (ready / "receipt.json").write_text(json.dumps(proof, indent=2) + "\n", encoding="utf-8")
        ready.rename(args.output)
    print(json.dumps(proof))


if __name__ == "__main__":
    main()
