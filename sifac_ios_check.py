"""Convert one SIFAC song and one stage from their real Android packs and check the iOS result.

    python3 -I sifac_ios_check.py --song 0220 --stage st003 --kit sifac-kit --units UNITS \\
        --catalog asset_i_en.db --packs IOS_PACKS [--resources "Data/unity default resources"] \\
        [--output DIR] [--report FILE]

--kit      the SIFAC kit (folder or zip): catalog, corrections, neutral stage effect
--units    folder with the downloaded units, <sha256>.sifasmv[.partNNN] or under their own name
--catalog  a stock GL iOS asset database
--packs    folder with the stock iOS packs the song and stage depend on, by pack name
--output   keep the iOS packs there, as <android pack name>_i

Every gate prints passed, failed, waiting (shaders without Metal programs) or not checked (an
input is missing). The exit code is 0 only when everything passed, 1 after a failure, else 2.
This reads files. It does not show that a device draws or plays them.
"""
import argparse
from contextlib import ExitStack, closing, contextmanager
from collections import Counter
import hashlib
import io
import json
from pathlib import Path
import shutil
import sqlite3
import struct
import sys
import tempfile
import zipfile

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import sifac_ios_bodies as bodies
import sifac_ios_pack as packs
import sifas_asset_crypto as crypto
from unity_platforms import METAL_FORMATS

need = packs.need
TEXTURE, MESH, CUBEMAP = 28, 43, 89
BUILTIN = "library/unity default resources"


class Missing(Exception):
    """An input the caller did not provide."""


def sha256(data):
    return hashlib.sha256(data).hexdigest()


class Kit:
    def __init__(self, path):
        self.path = Path(path)
        self.index = json.loads(self.read("kit.json"))
        self.catalog = json.loads(self.read("sifac_bank_index.json"))
        self.units = {unit["code"]: unit for unit in self.catalog["units"]}
        self.assets = self.catalog["tables"]["asset_a_en.db"]
        self.master = self.catalog["tables"]["masterdata.db"]

    def read(self, name):
        if self.path.is_dir():
            return (self.path / name).read_bytes()
        with zipfile.ZipFile(self.path) as archive:
            return archive.read(name)

    def row(self, code):
        return self.index["stages" if code.startswith("st") else "timelines"][code]

    def difference(self, code):
        name = ("stages/" if code.startswith("st") else "timelines/") + code + ".diff"
        data = self.read(name)
        need([len(data), sha256(data)] == self.index["files"][name], "Damaged correction " + code)
        return data

    def rows(self, table, tables=None):
        columns, rows = (tables or self.assets)[table]
        return [dict(zip(columns, row)) for row in rows]


def unit_file(folder, unit, scratch):
    """The downloaded unit, joined when it is stored in parts."""
    folder = Path(folder)
    for path in (folder / unit["file"], folder / (unit["sha256"] + ".sifasmv")):
        if path.is_file():
            break
    else:
        parts = sorted(folder.glob(unit["sha256"] + ".sifasmv.part*"))
        if not parts:
            raise Missing("unit " + unit["file"])
        path = scratch / unit["file"]
        with path.open("wb") as out:
            for part in parts:
                with part.open("rb") as source:
                    shutil.copyfileobj(source, out, packs.PIECE)
    with path.open("rb") as stream:
        found = hashlib.file_digest(stream, "sha256").hexdigest()
    need(path.stat().st_size == unit["size"] and found == unit["sha256"], "Damaged unit " + unit["file"])
    return path


class Stock:
    """Stock iOS bundles by asset key, read from the user's own catalog and packs."""

    def __init__(self, catalog, folder):
        self.db = sqlite3.connect(Path(catalog).resolve().as_uri() + "?mode=ro", uri=True)
        self.folder, self.loaded = Path(folder), {}

    def cabs(self, table, key):
        """CAB name -> serialized file, for a key and everything it depends on."""
        found, todo, seen = {}, [(table, key)], set()
        while todo:
            table, key = todo.pop()
            if key in seen:
                continue
            seen.add(key)
            for name in (table, "shader", "live_timeline"):
                row = self.db.execute(f"SELECT pack_name, head, size, key1, key2 FROM {name} WHERE asset_path = ?", (key,)).fetchone()
                if row:
                    break
            need(row, "The iOS catalog has no asset " + key)
            found |= self.load(*row)
            todo += [(name, r[0]) for r in self.db.execute(f"SELECT dependency FROM {name}_dependency WHERE asset_path = ?", (key,))]
        return found

    def load(self, pack, head, size, key1, key2):
        if (pack, head) not in self.loaded:
            path = self.folder / pack
            if not path.is_file():
                raise Missing("stock iOS pack " + pack)
            with path.open("rb") as stream:
                stream.seek(head)
                data = bytearray(stream.read(size))
            need(len(data) == size, "Truncated stock pack " + pack)
            crypto.crypt_section(data, packs.KEY, key1, key2)
            bundle = packs.Bundle(packs.Source(io.BytesIO(data)))
            files = {file.name.lower(): file for file in bundle.files()}
            need(all(file.platform == packs.IOS for file in files.values()), "Not an iOS pack: " + pack)
            self.loaded[pack, head] = files
        return self.loaded[pack, head]


@contextmanager
def opened(source):
    """Serialized objects read their bundle lazily, including during reference checks."""
    with (open(source, "rb") if isinstance(source, Path) else io.BytesIO(source)) as stream:
        yield packs.Bundle(packs.Source(stream))


def pointers(value):
    """Every reference to an object of another file inside a type tree."""
    if isinstance(value, dict):
        if value.keys() == {"m_FileID", "m_PathID"}:
            if value["m_FileID"] and value["m_PathID"]:
                yield value["m_FileID"], value["m_PathID"]
            return
        value = value.values()
    elif not isinstance(value, (list, tuple)):
        return
    for item in value:
        if isinstance(item, (dict, list, tuple)):
            yield from pointers(item)


def check_same(android, ios):
    """Only the target platform and the Shader objects may differ."""
    with opened(android) as a, opened(ios) as b:
        return _compare_bundles(a, b)


def _compare_bundles(a, b):
    from sifac_metal_shaders import repair
    need([n[2:] for n in a.nodes] == [n[2:] for n in b.nodes], "Files of the bundle differ")
    files, objects, shaders = list(zip(a.files(), b.files(), strict=True)), 0, 0
    names = {file.name for file, _ in files}
    for x, y in files:
        need((x.platform, y.platform) == (packs.ANDROID, packs.IOS), "Wrong target platform in " + x.name)
        need(x.unity == y.unity and x.types == y.types and x.externals == y.externals and x.objects.keys() == y.objects.keys(),
             "Tables differ in " + x.name)
        for path in x.objects:
            if x.kind(path) == packs.SHADER:
                tree = y.tree(path)
                need(packs.METAL in tree["platforms"], "A shader has no Metal programs")
                need(repair(tree) is None, "A shader asks for a vertex value it does not get")
                shaders += 1
            else:
                need(x.body(path) == y.body(path), f"Object {path} differs in {x.name}")
                objects += 1
    streams = 0
    for x, y in zip(a.nodes, b.nodes):
        if x[3] not in names:
            need(a.read(*x[:2]) == b.read(*y[:2]), "Resource data differs in " + x[3])
            streams += 1
    return f"target 9 in {len(files)} files, {objects} objects and {streams} resource streams unchanged, {shaders} shaders on Metal"


def check_formats(ios):
    with opened(ios) as bundle:
        return _check_formats(bundle)


def _check_formats(bundle):
    counts = Counter()
    for file in bundle.files():
        for path in file.of(TEXTURE) + file.of(CUBEMAP):
            tree = file.tree(path)
            need(tree["m_TextureFormat"] in METAL_FORMATS, f"{tree['m_Name']} has format {tree['m_TextureFormat']}, which this client cannot give to Metal")
            counts[tree["m_TextureFormat"]] += 1
    return "texture formats " + (", ".join(f"{k} x{n}" for k, n in sorted(counts.items())) or "none used")


def check_externals(ios, providers, resources):
    """Every external file is one the catalog provides, and holds the objects that are referred to."""
    with opened(ios) as bundle:
        return _check_externals(bundle, providers, resources)


def _check_externals(bundle, providers, resources):
    own = {file.name.lower(): file for file in bundle.files()}
    found = Counter()
    for file in own.values():
        used = {}
        for path in file.objects:
            if file.kind(path) not in (TEXTURE, MESH, CUBEMAP):
                for index, target in pointers(file.tree(path)):
                    used.setdefault(index, set()).add(target)
        need(all(1 <= index <= len(file.externals) for index in used), "Reference to an unlisted file in " + file.name)
        for index, name in enumerate(file.externals, 1):
            wanted = used.get(index, set())
            if name == BUILTIN:
                if resources is None:
                    raise Missing("the client's unity default resources")
                need(wanted <= resources, f"{sorted(wanted - resources)} are not in the client's built-in resources")
                found["built-in"] += len(wanted)
                continue
            place, _, leaf = name.removeprefix("archive:/").partition("/")
            need(name.startswith("archive:/") and (place == leaf or place + ".sharedassets" == leaf), "Unexpected external " + name)
            target = own.get(leaf) or providers.get(leaf)
            need(target and (leaf in own or target.platform == packs.IOS), "No iOS bundle provides " + leaf)
            need(wanted <= target.objects.keys(), f"{leaf} lacks {len(wanted - target.objects.keys())} referenced objects")
            found["same bundle" if leaf in own else "other bundles"] += len(wanted)
    return ", ".join(f"{n} objects from {k}" for k, n in sorted(found.items())) or "no externals"


def scripted(file):
    """Path of every MonoBehaviour by script class, and the parent names of a track."""
    names = {path: file.tree(path)["m_ClassName"] for path in file.of(115)}
    trees = {path: file.tree(path) for path in file.of(114)}
    kinds = {path: names.get(tree["m_Script"]["m_PathID"], "") for path, tree in trees.items()}

    def slot(path):
        out = []
        while path in trees and kinds[path] != "TimelineAsset":
            out.append(trees[path]["m_Name"])
            path = trees[path]["m_Parent"]["m_PathID"]
        return "/".join(reversed(out))
    return trees, kinds, slot


def check_gaze(android, ios):
    """The gaze mix curves are the corrected Android ones, member by member."""
    with opened(android) as before, opened(ios) as after:
        (a,), (b,) = before.files(), after.files()
        return _check_gaze(a, b)


def _check_gaze(a, b):
    trees, kinds, slot = scripted(a)
    slots, clips, keys = set(), 0, 0
    for path, kind in kinds.items():
        if kind != "MemberGazeTrack":
            continue
        need(slot(path) not in slots, "Two gaze tracks for one member")
        slots.add(slot(path))
        need(a.body(path) == b.body(path), "Gaze track differs: " + slot(path))
        for clip in trees[path]["m_Clips"]:
            clips += 1
            for name in ("m_MixInCurve", "m_MixOutCurve"):
                curve = clip[name]["m_Curve"]
                need(all(key["weightedMode"] == 0 for key in curve), "Unexpected gaze key")
                keys += len(curve)
    return f"{len(slots)} gaze tracks, {clips} clips, {keys} curve keys kept" if slots else "no gaze track in the source"


def motion(file):
    """What decides how a dance plays, read from its AnimationClip."""
    path, = file.of(74)
    tree = file.tree(path)
    muscle = tree["m_MuscleClip"]
    clip = muscle["m_Clip"]["data"]
    dense = clip["m_DenseClip"]
    names = dict(file.tree(file.of(90)[0])["m_TOS"]) if file.of(90) else {}
    bindings = tree["m_ClipBindingConstant"]["genericBindings"]
    samples = struct.pack(f"<{len(dense['m_SampleArray'])}f", *dense["m_SampleArray"])
    need(dense["m_FrameCount"] * dense["m_CurveCount"] == len(dense["m_SampleArray"]) and not file.externals, "Unexpected dance clip")
    return dict(clip=path, cab=file.name.lower(), name=tree["m_Name"], rate=dense["m_SampleRate"], begin=dense["m_BeginTime"],
                stop=muscle["m_StopTime"], frames=dense["m_FrameCount"], width=dense["m_CurveCount"],
                streamed=clip["m_StreamedClip"]["curveCount"], constant=len(clip["m_ConstantClip"]["data"]), motion=sha256(samples),
                bindings=[(b["path"], b["attribute"]) for b in bindings], named=sum(b["path"] in names for b in bindings))


def dances(timeline):
    """Body motion clips of the members: slot -> CAB, clip, times, as the timeline plays them."""
    with opened(timeline) as bundle:
        file, = bundle.files()
        return _dance_links(file)


def _dance_links(file):
    trees, kinds, slot = scripted(file)
    result = {}
    for path, kind in kinds.items():
        track = trees[path]
        if kind != "AnimationTrack" or track["m_Muted"] or not slot(path).startswith("MemberMotion/"):
            continue
        for clip in track["m_Clips"]:
            asset = trees[clip["m_Asset"]["m_PathID"]]
            pointer = asset["m_Clip"]
            need(pointer["m_FileID"], "The dance clip is inside the timeline")
            result.setdefault(slot(path), []).append(dict(
                cab=file.externals[pointer["m_FileID"] - 1].rpartition("/")[2], clip=pointer["m_PathID"], label=clip["m_DisplayName"],
                start=clip["m_Start"], duration=clip["m_Duration"], offset=clip["m_ClipIn"], speed=clip["m_TimeScale"], foot=asset["m_ApplyFootIK"]))
    return result


def check_dances(android, ios, converted):
    links = dances(ios)
    need(links and links == dances(android), "Dance links differ")
    bundles = {}
    for before, after in converted.values():
        with opened(before) as original, opened(after) as converted_bundle:
            (x,), (y,) = original.files(), converted_bundle.files()
            ios_motion = motion(y)
            need(y.platform == packs.IOS and motion(x) == ios_motion, "Dance differs: " + x.name)
            bundles[y.name.lower()] = ios_motion
    text, used = [], set()
    for slot, clips in sorted(links.items()):
        for link in clips:
            have = bundles.get(link["cab"])
            if not have:
                continue  # a stock motion, covered by the externals
            need(link["clip"] == have["clip"] and link["duration"] * link["speed"] + link["offset"] <= have["stop"] + 1e-5, "Dance ends early: " + slot)
            used.add(link["cab"])
            text.append(f"{slot} {have['name']} {have['frames']} rows x {have['width']} at {have['rate']:g} Hz, {link['duration']:.6f} s")
    need(used == bundles.keys(), "A converted dance is not played")
    return "; ".join(text), links


def check_links(kit, live, asset, sizes):
    """Check each downloadable slot, including earlier catalogs that used a shared 3D asset."""
    slots = sorted((r["position"], r["live_3d_asset_master_id"]) for r in kit.rows("m_live_mv", kit.master) if r["live_id"] == live)
    shared = [(1, asset), (2, asset), (3, asset)]
    numbered = [(1, asset + 1), (2, asset), (3, asset + 2)]
    need(slots in (shared, numbered), f"Unexpected slots {slots}")
    records = {r["id"]: r for r in kit.rows("m_live_3d_asset", kit.master)}
    need(asset in records, f"Missing 3D asset {asset}")
    mappings = kit.rows("m_asset_package_mapping")
    for target in sorted({number for _, number in slots}):
        need(target in records, f"Missing 3D asset {target}")
        for field in ("timeline", "stage_effect_asset_path"):
            need(records[target][field] == records[asset][field], f"Slot {target} has a different {field}")
        listed = {r["pack_name"]: r["file_size"] for r in mappings if r["package_key"] == f"live:{target}"}
        wrong = [name for name, size in sizes.items() if listed.get(name) != size]
        need(not wrong, f"The download package for {target} lacks " + ", ".join(wrong))
    return f"3 slots, {len(sizes)} SIFAC packs verified for each slot"



def utf_table(data):
    """Rows of a CRI @UTF table."""
    need(data[:4] == b"@UTF", "Not a @UTF table")
    size, _, rows, strings, blob, _, columns, width, count = struct.unpack_from(">IHHIIIHHI", data, 4)
    body = data[8:8 + size]
    kinds = {0: ">B", 1: ">b", 2: ">H", 3: ">h", 4: ">I", 5: ">i", 6: ">Q", 7: ">q", 8: ">f", 9: ">d", 10: ">I", 11: ">II"}

    def text(at):
        return body[strings + at:body.index(b"\0", strings + at)].decode()

    def value(kind, at):
        got = struct.unpack_from(kinds[kind], body, at)
        if kind == 10:
            return text(got[0])
        return body[blob + got[0]:blob + got[0] + got[1]] if kind == 11 else got[0]
    at, layout = 24, []
    for _ in range(columns):
        flags, name = struct.unpack_from(">BI", body, at)
        at, kind = at + 5, flags & 15
        if flags & 0x20:
            layout.append((text(name), kind, value(kind, at)))
            at += struct.calcsize(kinds[kind])
        else:
            layout.append((text(name), kind, None if flags & 0x40 else 0))
    result = []
    for row in range(count):
        at, out = rows + row * width, {}
        for name, kind, fixed in layout:
            out[name] = fixed
            if fixed is None:
                out[name] = value(kind, at)
                at += struct.calcsize(kinds[kind])
        result.append(out)
    return result


def awb_entry(data):
    need(data[:4] == b"AFS2", "Not an AFS2 file")
    wide, id_size, count, align = data[5], struct.unpack_from("<H", data, 6)[0], *struct.unpack_from("<IH", data, 8)
    need(count == 1, "Unexpected number of streams")
    form = {2: "<2H", 4: "<2I"}[wide]
    start, end = struct.unpack_from(form, data, 16 + id_size)
    start = -(-start // align) * align
    need(end <= len(data), "Truncated stream")
    return data[start:end]


def check_sound(sheet, acb, awb, links):
    """Structure and length only: nothing is decoded or played."""
    need(packs.to_ios(acb) == acb and packs.to_ios(awb) == awb, "Audio must stay as it is")
    root, = utf_table(acb)
    wave, = utf_table(root["WaveformTable"])
    cue, = utf_table(root["CueNameTable"])
    stream, prefetch = awb_entry(awb), awb_entry(root["AwbFile"])
    need(root["Name"] == cue["CueName"] == sheet, "Wrong sheet " + root["Name"])
    need(0 < len(prefetch) < len(stream) and stream.startswith(prefetch), "The cue belongs to another stream")
    tags = bytes(b & 127 for b in stream[:28])
    need(tags[:4] == b"HCA\0" and tags[8:12] == b"fmt\0" and tags[24:28] == b"comp", "Not HCA audio")
    header, channels = int.from_bytes(stream[6:8], "big"), stream[12]
    rate = int.from_bytes(stream[13:16], "big")
    blocks, lead, tail = struct.unpack_from(">IHH", stream, 16)
    samples = blocks * 1024 - lead - tail
    need(header + blocks * int.from_bytes(stream[28:30], "big") == len(stream), "Truncated HCA stream")
    need((channels, rate, samples) == (wave["NumChannels"], wave["SamplingRate"], wave["NumSamples"]), "Audio table and stream differ")
    text = f"{sheet} {samples / rate:.6f} s, {rate} Hz, {channels} channels, unchanged"
    if links:
        ends = {round((clips[-1]["start"] + clips[-1]["duration"]) * rate) for clips in links.values()}
        text += "; the dances end with the music" if ends == {samples} else f"; the dances end at {sorted(e / rate for e in ends)} s"
    return text


def resource_ids(path):
    """Object ids in the client's built-in resources."""
    data = Path(path).read_bytes()

    class Plain:
        nodes = [(0, len(data), 0, Path(path).name)]

        @staticmethod
        def read(offset, size):
            return data[offset:offset + size]
    return packs.Serialized(Plain, 0).objects.keys()


class Report:
    def __init__(self):
        self.rows = []

    def gate(self, name, check, *args):
        try:
            result = check(*args)
            text = result[0] if isinstance(result, tuple) else result
            self.add(name, "passed", text)
            return result
        except packs.ShaderNeeded as error:
            self.add(name, "waiting", f"{len(error.names)} shaders: " + ", ".join(error.names))
        except Missing as error:
            self.add(name, "not checked", f"missing {error}")
        except (ValueError, KeyError, IndexError, struct.error, OSError) as error:
            self.add(name, "failed", f"{type(error).__name__}: {error}")

    def add(self, name, state, text):
        self.rows.append(dict(gate=name, state=state, detail=text))
        print(f"{state:12}{name:28}{text}", flush=True)

    @property
    def code(self):
        states = {row["state"] for row in self.rows}
        return 1 if "failed" in states else 0 if states == {"passed"} else 2


def make(name, source, out, shaders):
    found, size = packs.to_ios_file(source, out / (name + "_i"), shaders=shaders)
    return f"{name}_i {size} bytes, {found[:16]}"


def check_song(report, kit, code, args, out, scratch, shaders):
    unit = kit.units[code]
    with zipfile.ZipFile(unit_file(args.units, unit, scratch)) as archive:
        members = {}
        for name in unit["members"]:
            data = archive.read(name)
            need([sha256(data), len(data)] == kit.catalog["files"][name][2:], "Damaged file " + name)
            if name.startswith("static/"):
                members[name[7:]] = scratch / name[7:]
                members[name[7:]].write_bytes(data)
    row, asset = kit.row(code), (93000 + int(code)) * 100 + 1
    timeline_a, timeline_i = scratch / row["pack"], out / (row["pack"] + "_i")
    bodies.build(row, members[row["source"]], kit.difference(code), timeline_a, ios=False)
    report.add(code + " correction", "passed", "the timeline has the catalog's SHA-256 " + row["sha256"][:16])
    master = {r["id"]: r for r in kit.rows("m_live_3d_asset", kit.master)}[asset]
    lines = {r["asset_path"]: r["pack_name"] for r in kit.rows("live_timeline")}
    needs = [r["dependency"] for r in kit.rows("live_timeline_dependency") if r["asset_path"] == master["timeline"]]
    need(lines[master["timeline"]] == row["pack"], "The song plays another timeline")
    converted = {}
    for key in needs:
        if key in lines:
            name = lines[key]
            if report.gate(f"{code} dance {key}", make, name, members[name], out, shaders):
                converted[key] = members[name], out / (name + "_i")
                report.gate(f"{code} dance {key} same", check_same, *converted[key])
    done = report.gate(code + " timeline", make, row["pack"], timeline_a, out, shaders)
    links = {}
    if done:
        report.gate(code + " timeline same", check_same, timeline_a, timeline_i)
        report.gate(code + " textures", check_formats, timeline_i)
        report.gate(code + " gaze", check_gaze, timeline_a, timeline_i)

        def externals():
            stock, providers = Stock(args.catalog, args.packs), {}
            with closing(stock.db), ExitStack() as streams:
                for key in needs:
                    if key in converted:
                        bundle = streams.enter_context(opened(converted[key][1]))
                        providers |= {f.name.lower(): f for f in bundle.files()}
                    else:
                        providers |= stock.cabs("live_timeline", key)
                return check_externals(timeline_i, providers, resource_ids(args.resources) if args.resources else None)
        report.gate(code + " externals", externals)
        result = report.gate(code + " dances", check_dances, timeline_a, timeline_i, converted)
        links = result[1] if result else {}
    effect = scratch / "effect"
    effect.write_bytes(kit.read("stage-effect.bin"))
    name, = {r["pack_name"] for r in kit.rows("stage_effect") if r["asset_path"] == master["stage_effect_asset_path"]}
    need(name.startswith("mvstudio_" + sha256(effect.read_bytes())[:16]), "Another stage effect")
    if report.gate(code + " stage effect", make, name, effect, out, shaders):
        report.gate(code + " stage effect same", check_same, effect, out / (name + "_i"))
    sizes = {row["pack"]: row["size"], name: effect.stat().st_size} | {lines[k]: members[lines[k]].stat().st_size for k in needs if k in lines}
    report.gate(code + " links", check_links, kit, 93000 + int(code), asset, sizes)
    live = {r["live_id"]: r for r in kit.rows("m_live", kit.master)}[93000 + int(code)]
    sheets = {r["sheet_name"]: r for r in kit.rows("m_asset_sound")}
    for column in ("bgm_path", "chorus_bgm_path"):
        sound = sheets[live[column]]
        pair = [members[sound[name]].read_bytes() for name in ("acb_pack_name", "awb_pack_name")]
        report.gate(f"{code} {sound['sheet_name']}", check_sound, sound["sheet_name"], *pair, links if column == "bgm_path" else {})


def check_stage(report, kit, code, args, out, scratch, shaders):
    row = kit.row(code)
    source, android = unit_file(args.units, kit.units[code], scratch), scratch / row["pack"]
    found = bodies.build(row, source, kit.difference(code), android, ios=False)
    report.add(code + " correction", "passed", "the body has the catalog's SHA-256 " + found[0][:16])
    report.gate(code + " textures", check_formats, android)

    def externals(pack):
        stock, providers = Stock(args.catalog, args.packs), {}
        with closing(stock.db):
            for item in kit.rows("stage_dependency"):
                if item["asset_path"] == row["asset"]:
                    providers |= stock.cabs("shader", item["dependency"])
            return check_externals(pack, providers, resource_ids(args.resources) if args.resources else None)
    # A Shader object refers to shaders of its own file only, so this holds before they are converted.
    report.gate(code + " externals", externals, android)
    if report.gate(code + " body", make, row["pack"], android, out, shaders):
        report.gate(code + " body same", check_same, android, out / (row["pack"] + "_i"))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--song", action="append", default=[])
    parser.add_argument("--stage", action="append", default=[])
    for name in ("--kit", "--units", "--catalog", "--packs"):
        parser.add_argument(name, required=True)
    for name in ("--resources", "--output", "--report"):
        parser.add_argument(name)
    args = parser.parse_args(argv)
    try:
        import sifac_metal_shaders as shaders
    except ModuleNotFoundError:
        shaders = None
    kit, report = Kit(args.kit), Report()
    for check, codes in ((check_song, args.song), (check_stage, args.stage)):
        for code in codes:
            with tempfile.TemporaryDirectory(prefix="sifac-ios-check-") as folder:
                scratch = Path(folder)
                out = Path(args.output) if args.output else scratch / "ios"
                out.mkdir(parents=True, exist_ok=True)
                try:
                    need(code in kit.units, "Unknown song or stage")
                    check(report, kit, code, args, out, scratch, shaders)
                except Missing as error:
                    report.add(code, "not checked", f"missing {error}")
                except (ValueError, KeyError) as error:
                    report.add(code, "failed", f"{type(error).__name__}: {error}")
    if args.report:
        Path(args.report).write_text(json.dumps(dict(schema=1, gates=report.rows), indent=1, ensure_ascii=False))
    return report.code


if __name__ == "__main__":
    sys.exit(main())
