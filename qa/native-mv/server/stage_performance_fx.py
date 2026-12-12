"""Native stage draws for GL st101 unit cues and st011 flower / dust cues.

These are visual approximations. They share the existing additive beam material, use ordinary
Timeline transform curves, and require neither a runtime particle clock nor a screen overlay.
"""

import itertools
from collections import Counter, defaultdict
from math import ceil, cos, isfinite, pi, radians, sin, tan
from random import Random
from struct import pack, unpack

RULE = "stage-performance-fx/1"
PREFIX = "SifacFx_"


def auxiliary_lanes(tracks):
    """The unit sequencer has already resolved the BMA name, time, speed and cut at restart."""
    out = []
    for lane in tracks:
        events = []
        for event in lane["events"]:
            v = event["values"]
            if "subAnimationTake" not in v or v.get("sourceCueKind") not in (2, 3):
                continue
            stop = v["subAnimationStop"]
            if stop <= event["start"]:
                continue
            values = {
                "animationTake": v["subAnimationTake"],
                "speed": v["subAnimationSpeed"],
                "repeat": v["subAnimationRepeat"],
                "clipIn": v["subAnimationClipIn"],
                "sourceCueOrder": v["sourceCueOrder"],
            }
            events.append({**event, "id": event["id"] + ":sub", "duration": stop - event["start"], "values": values})
        if events:
            out.append({**lane, "label": lane["label"] + "_sub", "events": events})
    return out


def _f32(v):
    return unpack("<f", pack("<f", v))[0]


def _curve(path, prop, points, duration):
    # Adjacent windows can share a float timestamp. The new activation wins at the join.
    keys = {}
    for stamp, value, hold in points:
        if not isfinite(stamp) or not isfinite(value):
            raise ValueError("Non-finite stage effect key")
        time = min(duration, max(0.0, stamp))
        keys[_f32(time)] = [time, value, 0.0, 0.0, hold]
    ordered = [keys[t] for t in sorted(keys)]
    for a, b in itertools.pairwise(ordered):
        if not a[4]:
            b[2] = a[3] = (b[1] - a[1]) / (b[0] - a[0])
    return {"path": path, "property": prop, "keys": ordered}


def _draw(material):
    return {"positions": [], "triangles": [], "uv0": [], "colors": [], "material": material}


def _ray(draw, tip, near, far, rgba, end_alpha, midpoint=0.5):
    from webtools.core.sifac_native_laser import ray_mesh

    row = ray_mesh(tip, near_width=near, far_width=far, near_color=rgba, far_alpha=end_alpha, midpoint=midpoint)
    base = len(draw["positions"])
    draw["positions"].extend([x, y, -z] for x, y, z in row["positions"])
    draw["uv0"].extend([u, 1.0 - v] for u, v in row["uv0"])
    draw["colors"].extend([v / 255 for v in col] for col in row["colors"])
    idx = row["indices"]
    draw["triangles"].extend([base + a, base + c, base + b] for a, b, c in zip(idx[::3], idx[1::3], idx[2::3]))


def _laser(draw, record, colors):
    # Unit LSB modes 2/3 are varying spreads. Use their reference fan at the authored angle.
    w = record["words"]
    tilt, rate, _, arc, near, far = unpack("<6f", pack("<6I", *w[:6]))
    length, mid = (unpack("<f", pack("<I", w[i]))[0] for i in (9, 12))
    if not (
        0 < length <= 100
        and 0 < mid < 1
        and 0 < near <= 2
        and 0 < far <= 2
        and abs(tilt) <= 180
        and abs(rate) <= 90
        and abs(arc) <= 360
        and 1 <= len(colors) <= 128
    ):
        raise ValueError("Unsupported unit beam dimensions")
    radius = sin(radians(tilt)) * length
    for i, color in enumerate(colors):
        angle = radians(135 + i * arc / len(colors))
        _ray(
            draw,
            (radius * cos(angle), radius * sin(angle), length * cos(radians(tilt))),
            near,
            far,
            [*color[:3], w[7] >> 24],
            w[8] >> 24,
            mid,
        )
    return rate, w[6]


def _beam_keys(rows, duration, rate, interval):
    gates, angles = [(0.0, 0.0, True)], []
    for event in rows:
        start, stop = _window(event, duration)
        v = event["values"]
        speed = v["gimmickSpeed"]
        blink = v.get("laserIntervalOverride")
        blink = interval if blink is None else blink
        phase = v["clipIn"]
        if not (0 <= speed <= 16 and 0 <= blink <= 65535 and isfinite(phase) and phase >= 0):
            raise ValueError("Invalid laser clock")
        tick = phase * 60
        gates.append((start, float(not blink or int(tick / blink) % 2 == 0), True))
        # A zero speed holds the state at clipIn, including the blink phase (1430).
        if blink and speed:
            index = int(tick / blink) + 1
            while (t := start + (index * blink - tick) / (60 * speed)) < stop:
                gates.append((t, float(index % 2 == 0), True))
                index += 1
        gates.append((stop, 0.0, True))
        if rate:
            # Keep quaternion arcs short. Unity interpolates the existing transform stream.
            steps = max(1, ceil((stop - start) * 60 * abs(rate) * speed / 30))
            for j in range(steps + 1):
                delta = (stop - start) * j / steps
                angles.append((start + delta, radians(rate * (tick + delta * 60 * speed)) / 2, j == steps))
    return gates, angles


def _window(event, duration):
    return max(0.0, event["start"]), min(duration, event["start"] + event["duration"])


def _spot_keys(rows, duration):
    points = [(0.0, 0.0, True)]
    for e in rows:
        start, end = _window(e, duration)
        keys = e["values"].get("fadeValueKeys") or []
        points.append((start, keys[0][1] if keys else 1.0, not keys))
        points.extend((t, max(0.0, min(1.0, value)), False) for t, value in keys if start <= t < end)
        if keys and keys[-1][0] < end:
            points.append((keys[-1][0], keys[-1][1], True))
        points.append((end, 0.0, True))
    return points


def _particles(draw, style, seed):
    """Batched flecks in emitter space. Stage-wide fall uses the Unity scene basis."""
    rng = Random(seed)
    for _ in range(48 if style in ("spark", "fog") else 100):
        if style in ("spark", "fog"):
            z = rng.uniform(0.05, 3.8)
            x, y = (rng.uniform(-0.21, 0.21) * z for _ in range(2))
            size = 0.015 if style == "spark" else 0.23
            rgb = [255, rng.randrange(110, 246), 55, 210] if style == "spark" else [162, 178, 215, 12]
        else:
            x, y, z = rng.uniform(-10, 10), rng.uniform(-2, 2), rng.uniform(-10, 3)
            size = rng.uniform(0.013, 0.045)
            rgb = (
                [255, 234, 170, 65]
                if style == "dust"
                else [255, rng.randrange(100, 246), rng.randrange(125, 256), 165]
            )
        offset = len(draw["positions"])
        _ray(draw, (0.0, 0.0, size * 3), size, size * 0.55, rgb, 0 if style == "fog" else rgb[3])
        for p in draw["positions"][offset:]:
            p[0] += x
            p[1] += y
            p[2] -= z


def _particle_curves(path, rows, duration, style, layer):
    points, heights, sway = [(0.0, 0.0, True)], [], []
    cycle = {"spark": 0.85, "fog": 2.6, "fall": 4.8, "dust": 6.0}[style]
    for event in rows:
        start, stop = _window(event, duration)
        t = start
        while t < stop:
            end = min(stop, t + cycle)
            divisions = 4 if style == "spark" else 8
            for j in range(divisions + 1):
                f = j / divisions
                time = t + (end - t) * f
                if style in ("spark", "fog"):
                    points.append((time, sin(pi * f) ** 0.6, False))
                else:
                    points.append((time, min(1.0, f * 8, (1 - f) * 8), False))
                    heights.append(
                        (time, (1.5 + 6 * f if style == "dust" else 9 - 11 * f) + layer * 0.45, j == divisions)
                    )
                    sway.append((time, 0.55 * sin(2 * pi * f + layer), False))
            t = end
    out = [_curve(path, "localScale." + axis, points, duration) for axis in "xyz"]
    if heights:
        out.extend(
            (_curve(path, "localPosition.y", heights, duration), _curve(path, "localPosition.x", sway, duration))
        )
    return out


def _crowd(draw, meshes, color, seed):
    # Sample by triangle area on the authored audience surfaces. Their local +Y is up.
    from math import dist, sqrt

    rng = Random(seed)
    for mesh in meshes:
        for tri in mesh["triangles"]:
            a, b, c = [mesh["positions"][i] for i in tri]
            x, y, z = dist(a, b), dist(b, c), dist(c, a)
            half = (x + y + z) * 0.5
            area = sqrt(max(0.0, half * (half - x) * (half - y) * (half - z)))
            for _ in range(min(300, round(area * 0.75))):
                u, v = rng.random(), rng.random()
                if u + v > 1:
                    u, v = 1 - u, 1 - v
                origin = [(1 - u - v) * i + u * j + v * k for i, j, k in zip(a, b, c)]
                origin[1] += 0.06
                start = len(draw["positions"])
                _ray(draw, (rng.uniform(-0.12, 0.12), rng.uniform(0.2, 0.35), 0.025), 0.032, 0.027, color, 175)
                for pos in draw["positions"][start:]:
                    for axis in range(3):
                        pos[axis] += origin[axis]


def monitor_tints(stage, tracks, materials, duration):
    """Fade the existing monitor artwork on source cuts. EFX movies are not included."""
    names = {r["name"] for r in stage["hierarchy"]["materials"]}
    busy = {c["material"] for c in materials if c["property"].startswith("_TintColor.")}
    banks = defaultdict(list)
    for lane in tracks:
        for event in lane["events"]:
            cue = event["stageSourceCue"]
            anchor = cue.get("attachment")
            if cue["kind"] == 6 and cue["name"] in ("monitor_main", "monitor_side") and anchor in names - busy:
                banks[anchor].append(event)
    curves = []
    orders = []
    for name, rows in sorted(banks.items()):
        points = [(0.0, 1.0, True)]
        for e in sorted(rows, key=lambda e: e["start"]):
            a, b = _window(e, duration)
            if b <= a:
                continue
            orders.append(e["values"]["sourceCueOrder"])
            fade = min((b - a) * 0.5, e["values"].get("fadeOutFrames", 0) / 60)
            points.extend([(a, 1.0, True), (b - fade, 1.0, False), (b, 0.15, True)])
            # Hold the dark cut until the next frame even for abutting windows.
            if fade > 0:
                points.extend([(a, 0.15, False), (a + fade, 1.0, True)])
        if len(points) > 1:
            for channel in "rgb":
                curve = _curve(name, "_TintColor." + channel, points, duration)
                curve["material"] = curve.pop("path")
                curves.append(curve)
    return curves, orders


def build(stage, tracks, controls, character_params, palette, controller, duration, stage_id, material):
    from webtools.core.sifac_native_laser import parse_laser_color_palette
    from webtools.core.sifac_stage_lighting import parse_stage_laser_data

    nodes = stage["hierarchy"]["nodes"].copy()
    paths = []
    for node in nodes:
        parent = node["parent"]
        paths.append(node["name"] if parent is None else paths[parent] + "/" + node["name"])
    original = len(nodes)
    records = parse_stage_laser_data(controls["laser_data.lsb"])["records"] if stage_id == "st101" else []
    laser_colors = parse_laser_color_palette(character_params) if records else []
    groups = defaultdict(list)
    counts = Counter()
    orders = []
    audience = {}
    for i, node in enumerate(nodes):
        meshes = [
            m
            for m in node.get("submeshes", [])
            if stage["hierarchy"]["materials"][m["material"]]["name"] == "mt_psylium"
        ]
        if meshes:
            audience[i] = meshes
    for lane in tracks:
        for e in lane["events"]:
            cue = e["stageSourceCue"]
            v = e["values"]
            start, stop = _window(e, duration)
            if stop <= start:
                continue
            k = cue["kind"]
            anchor = cue.get("attachment")
            parents = [i for i, node in enumerate(nodes[:original]) if anchor and node["name"].startswith(anchor)]
            if k == 2 and "laserIndex" in v and records:
                style = "laser"
                indices = v["rayPaletteIndices"][: v["rayCount"]]
                if len(indices) != v["rayCount"]:
                    raise ValueError("Incomplete laser palette")
                args = (v["laserIndex"], tuple(controller[0] if x == "controller" else x for x in indices))
            elif k == 3 and records and "spotlight" in cue:
                style = "spot"
                # The wide perimeter bank shares a white shaft, keeping draw counts bounded.
                color = v["paletteIndex"] if len(parents) == 1 else 0
                args = (controller[0] if color == "controller" else color,)
            elif k == 6 and cue["name"] == "Cyalume" and anchor == "mt_psylium":
                style = "crowd"
                parents = list(audience)
                index = v["paletteIndex"]
                args = (controller[0] if index == "controller" else index,)
            elif k == 4:
                style = {
                    "fireFlower01": "spark",
                    "Fog_Machine": "fog",
                    "kamihubukiFall": "fall",
                    "kamihubuki": "fall",
                    "flower": "fall",
                    "dustray": "dust",
                }.get(cue["name"])
                if not style:
                    continue
                args = ()
                if style in ("fall", "dust"):
                    parents = [None]
            else:
                continue
            if parents:
                counts[style] += 1
                if "sourceCueOrder" in v:
                    orders.append(v["sourceCueOrder"])
            for parent in parents:
                groups[parent, style, args].append(e)
    # Retain every light window when a multi-colour show exceeds the native draw budget.
    from stage_scene_hierarchy import MAX_DRAWS

    available = MAX_DRAWS - sum(len(n.get("submeshes", ())) for n in nodes)
    compact = len(groups) > available
    if compact:
        merged = defaultdict(list)
        for (parent, style, args), rows in groups.items():
            merged[parent, style, (0,) if style == "spot" else args].extend(rows)
        groups = merged
    if len(groups) > available:
        raise ValueError("Performance effects exceed the stage draw budget")
    curves = []
    for (parent, style, args), rows in groups.items():
        rows.sort(key=lambda e: e["start"])
        name = PREFIX + style + "_" + str(len(nodes))
        path = name if parent is None else paths[parent] + "/" + name
        draw = _draw(material)
        node = {"name": name, "parent": parent, "submeshes": [draw]}
        if style == "laser":
            preset, indices = args
            rate, interval = _laser(draw, records[preset], [laser_colors[i] for i in indices])
            gates, angles = _beam_keys(rows, duration, rate, interval)
            curves.extend(_curve(path, "localScale." + a, gates, duration) for a in "xy")
            # All the vertices of a hidden fan must collapse, including those at different tips.
            curves.append(_curve(path, "localScale.z", gates, duration))
            if angles:
                for axis, func in (("z", sin), ("w", cos)):
                    curves.append(
                        _curve(path, "localRotation." + axis, [(t, func(a), hold) for t, a, hold in angles], duration)
                    )
        elif style == "crowd":
            color = [round(255 * x) for x in palette[args[0]][:3]] + [200]
            _crowd(draw, audience[parent], color, len(nodes))
            gates = [(0.0, 0.0, True)]
            wave = []
            for e in rows:
                start, stop = _window(e, duration)
                gates.extend([(start, 1.0, True), (stop, 0.0, True)])
                for j in range(ceil((stop - start) * 4)):
                    wave.append((start + j * 0.25, 0.05 * sin(j * pi / 2), False))
                wave.append((stop, 0.0, True))
            curves.extend(_curve(path, "localScale." + a, gates, duration) for a in "xyz")
            curves.append(_curve(path, "localPosition.y", wave, duration))
        elif style == "spot":
            spec = rows[0]["stageSourceCue"]["spotlight"]
            length = spec["fallbackDistance"]
            rgba = [round(255 * x) for x in palette[args[0]][:3]] + [spec["baseColorRgba8"][3] or 32]
            _ray(draw, (0, 0, length), 0.045, length * tan(radians(spec["angleDegrees"] / 2)), rgba, 0)
            gates = _spot_keys(rows, duration)
            curves.extend(_curve(path, "localScale." + a, gates, duration) for a in "xy")
        else:
            _particles(draw, style, len(nodes))
            curves.extend(_particle_curves(path, rows, duration, style, 0))
        nodes.append(node)
    meta = {
        "rule": RULE,
        "orders": orders,
        "compactSpots": compact,
        "activations": dict(counts),
        "draws": len(nodes) - original,
        "curves": len(curves),
        "keys": sum(len(c["keys"]) for c in curves),
        "quality": "approximation",
    }
    return {**stage, "hierarchy": {**stage["hierarchy"], "nodes": nodes}}, curves, meta


def fixture_channels(sources, auxiliary):
    """Exclude the common, static ancestor keys of independent fixture clips."""
    result = sources.copy()
    for take in {event["values"]["animationTake"] for lane in auxiliary for event in lane["events"]}:
        source = sources[take]
        channels = {}
        for name, keys in source["channels"].items():
            joint, prop = name
            if joint.startswith(("spot_head", "locate_ef_laserbeam_")) and prop == "rotation":
                channels[name] = keys
            elif any(max(abs(a - b) for a, b in zip(value, keys[0][1])) > 1e-5 for _, value, _ in keys):
                raise ValueError(f"Unexpected moving parent in {take}: {name}")
        if len(channels) != 1:
            raise ValueError(f"Ambiguous fixture rotation in {take}")
        result[take] = {**source, "channels": channels}
    return result


def fit_rotation(keys, tolerance=0.00015):
    """Piecewise linear fit for *supplemental fixture* rotations only.

    Preserve the two sides of every hold or jump. Source and fit are linear on
    each input segment, so bounding the residual at its ends bounds that segment.
    """
    if len(keys) < 3:
        return keys
    keep = {0, len(keys) - 1}
    for i, k in enumerate(keys[:-1]):
        if k[4]:
            keep.update((i, i + 1))
    order = sorted(keep)
    pairs = list(itertools.pairwise(order))
    while pairs:
        a, b = pairs.pop()
        if a + 1 >= b:
            continue
        t, v = keys[a][:2]
        slope = (keys[b][1] - v) / (keys[b][0] - t)
        error, index = max((abs(keys[j][1] - v - slope * (keys[j][0] - t)), j) for j in range(a + 1, b))
        if error > tolerance:
            keep.add(index)
            pairs.extend(((a, index), (index, b)))
    out = [list(keys[i]) for i in sorted(keep)]
    for first, second in itertools.pairwise(out):
        if not first[4]:
            second[2] = first[3] = (second[1] - first[1]) / (second[0] - first[0])
    return out


def fixture_motion(stage, tracks, duration, options, compile_takes):
    from math import frexp

    aux = auxiliary_lanes(tracks)
    sources = fixture_channels(options["sources"], aux)
    if all(frexp(e["values"]["speed"])[0] == 0.5 for lane in aux for e in lane["events"]):
        return compile_takes(stage, [*tracks, *aux], duration, **{**options, "sources": sources})
    # A non-binary speed cannot share a stored take's exact time base. Keep
    # unrelated stage lanes untouched and compile the mounts in song time.
    main, receipt, *stored = compile_takes(stage, tracks, duration, **options)
    extra, detail = compile_takes(stage, aux, duration, **{**options, "sources": sources, "take_storage": "unrolled"})
    for curve in extra:
        if not curve["property"].startswith("localRotation.") or not curve["path"].split("/")[-1].startswith(
            ("spot_head", "locate_ef_laserbeam_")
        ):
            raise ValueError("Unexpected secondary fixture channel")
        curve["keys"] = fit_rotation(curve["keys"])
    receipt["fixtureRotations"] = {
        "activations": len(detail["activations"]),
        "sourceKeys": detail["transformKeys"],
        "fittedKeys": sum(len(c["keys"]) for c in extra),
        "componentTolerance": 0.00015,
    }
    return ([*main, *extra], receipt, *stored)
