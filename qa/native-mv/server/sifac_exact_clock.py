"""Rejoin the retargeter's dense .anim keys to their full-precision source-root clock.

The Blender writer formats time as %.9g. At 100+ seconds its rounding can move a fast
performer over the root-motion error budget. Restore only times that round-trip to the
exact written key on the same 60 Hz grid. Never change a value or the reference travel.
"""


def align(parsed, travel):
    times = [t for t, _ in travel]
    if (len(times) < 2 or parsed["sample_rate"] != 60 or
            any(t != i / 60. for i, t in enumerate(times))):
        raise ValueError("Expected the retargeter's dense 60 Hz source clock.")
    written = [float("%.9g" % t) for t in times]
    if parsed["stop"] != written[-1]:
        raise ValueError("Animation length differs from the source clock.")
    for kind in ("rot", "pos"):
        for path, keys in parsed[kind].items():
            if [t for t, _ in keys] != written:
                raise ValueError(f"{path} does not match the source clock.")
            parsed[kind][path] = [(t, value) for t, (_, value) in zip(times, keys)]
    parsed["stop"] = times[-1]
    return parsed


if __name__ == "__main__":
    import argparse
    import sifac_anim_to_bundle as bundle

    parser = argparse.ArgumentParser()
    for option in ("template", "anim", "out", "target"):
        parser.add_argument("--" + option, required=True)
    args = parser.parse_args()
    source = bundle.read_source_root(bundle.source_root_path(args.anim))
    clip = align(bundle.parse_anim(args.anim), source)
    bundle.inject_curves(args.template, clip, args.out, target=args.target, source_travel=source)
