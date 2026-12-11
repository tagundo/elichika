"""Tests of sifac_port_dof (port_song PD, decision D24: the per-frame SIFAC stage depth of field).

Synthetic classes need no game data: the libfovmod range rules (b5450f3e and the 284d6bc4 load check), the hold-key
clip encoding, the camera channel sampler, the schedule's event timing on a made-up scene timeline (they need
ModTools 318ded4 or later on the path for sifac_stage_dof_schedule and skip without it), the ledger rows and the
port_song hook (PD only with config "dof": true; P9 reads P1's Timeline and stage unless PD wrote the DoF).

The real classes run the step on finished port_song WORKs (read in place; output to a temporary folder):
  SIFAC_TEST_DOF_0580_RUN / SIFAC_TEST_DOF_0580_CONFIG  the 0580 pilot WORK (c2) and its config
  SIFAC_TEST_GROUP_0220_RUN / SIFAC_TEST_GROUP_0220_CONFIG  the 0220 group WORK (run1, finished P1) and its config
  ELICHIKA_TEST_STAGE_BLEND_STOCK  a folder with the stock laser-shader.unity3d (sha256 pinned by sifac_0540_stock)
  SIFAC_TOOLS_DIR  the noesis tools (BSCAM decoder with hold keys)
"""
import json
import os
from pathlib import Path
from struct import pack
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
for path in (HERE, ROOT, ROOT / "modtools"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import numpy as np  # noqa: E402

import port_song  # noqa: E402
import sifac_port_dof as dof  # noqa: E402
from sifac_port_ledger import gate  # noqa: E402

try:
    from webtools.core import sifac_stage_dof_schedule as schedule
except ImportError:  # ModTools before 318ded4
    schedule = None

F = np.float32
ST011 = [0.0, 0.0, 0.0, 25.0, 500.0, 1.0]   # st011 LGT dofData
RUN_0580, CONFIG_0580 = os.environ.get("SIFAC_TEST_DOF_0580_RUN"), os.environ.get("SIFAC_TEST_DOF_0580_CONFIG")
RUN_0220, CONFIG_0220 = os.environ.get("SIFAC_TEST_GROUP_0220_RUN"), os.environ.get("SIFAC_TEST_GROUP_0220_CONFIG")
STOCK = os.environ.get("ELICHIKA_TEST_STAGE_BLEND_STOCK")


def timeline(events):
    """A one-track scene timeline (the ModTools test layout): start reference at the frame, end after the duration."""
    commands = [pack("<IIHHI", frame, duration, opcode, len(payload), 0) + payload
                for frame, duration, opcode, payload in events]
    offsets = [sum(len(command) for command in commands[:index]) for index in range(len(commands))]
    starts = [(frame, 0, 1, offset) for (frame, _, _, _), offset in zip(events, offsets)]
    ends = [(frame + duration, 1, 0, offset) for (frame, duration, _, _), offset in zip(events, offsets)]
    references = sorted(starts + ends)
    refs = b"".join(pack("<II", mark, offset) for _, _, mark, offset in references)
    body = pack("<4I", 0, 1, len(references), 0) + refs + b"".join(commands)
    return pack("<4s5I", b"BTL\0", 1, len(references), len(commands), 1, len(body) + 4) + body


def block(x, y, rate, time=0.0, curve=0):
    return pack("<ffffi", x, y, rate, time, curve)


class ClientRules(unittest.TestCase):
    def test_zero_authored_rates_split_old_and_new_clients(self):
        near, far = dof.authored_ranges(ST011)
        self.assertEqual((near, far), ((0.0, 0.0, 0.0, 0.0), (25.0, 500.0, 0.0, 0.0)))
        self.assertFalse(dof.old_client_accepts(near, far))          # 12.08.2 / 12.10.1: "carrier rejected"
        self.assertTrue(dof.new_client_accepts(near, far, animated=True))
        self.assertFalse(dof.new_client_accepts(near, far, animated=False))
        self.assertTrue(dof.old_client_accepts(near, (25.0, 500.0, 1.0, 0.0)))  # the static R19 form still loads

    def test_range_rules(self):
        self.assertTrue(dof.range_valid((4, 5, 0.6, 0)))
        self.assertFalse(dof.range_valid((5, 4, 0.6, 0)))           # end before start
        self.assertFalse(dof.range_valid((4, 4, 0.6, 0)))           # a ramp needs width when its rate is set
        self.assertTrue(dof.range_valid((4, 4, 0.0, 0)))
        self.assertFalse(dof.range_valid((4, 5, 1.5, 0)))
        self.assertFalse(dof.range_valid((4, 5, 0.5, 1)))
        self.assertFalse(dof.range_valid((-1, 5, 0.5, 0)))
        self.assertFalse(dof.range_valid((float("nan"), 5, 0.5, 0)))
        self.assertTrue(dof.ranges_ordered((0, 5, 0.5), (5, 9, 0.5)))
        self.assertFalse(dof.ranges_ordered((0, 6, 0.5), (5, 9, 0.5)))
        self.assertTrue(dof.ranges_ordered((0, 6, 0.0), (5, 9, 0.5)))

    def test_rejected_frames_keep_the_previous_values(self):
        values = {"Near": [(0, 2, 0.5), (3, 2, 0.5), (0, 8, 0.5), (0, 1, 0.5)],
                  "Far": [(4, 9, 0.5), (4, 9, 0.5), (4, 9, 0.5), (5, 9, 0.5)]}
        shown = dof.client_frames(values, ((0, 0, 0, 0), (25, 500, 0, 0)))
        self.assertEqual(shown["rejected"], [1, 2])
        self.assertEqual([pair[0][:3] for pair in shown["shown"]], [(0, 2, 0.5), (0, 2, 0.5), (0, 2, 0.5), (0, 1, 0.5)])
        self.assertEqual(shown["shown"][3][1][:3], (5, 9, 0.5))


class ClipEncoding(unittest.TestCase):
    def test_frame_count_is_every_key_time_before_the_stop(self):
        self.assertEqual(dof.frame_count(1.0), 60)
        self.assertEqual(dof.frame_count(float(F(123.24324263038548))), 7395)
        self.assertEqual(dof.frame_count(float(F(122.38412698412698))), 7344)
        for stop in (0.5, 1 / 60, 2.0001, 100.0):
            count = dof.frame_count(stop)
            self.assertLess(F((count - 1) / 60), F(stop))
            self.assertGreaterEqual(F(count / 60), F(stop))

    def test_hold_keys_only_where_the_value_changes(self):
        keys = dof.channel_keys([1.0, 1.0, 2.0, 2.0, 2.0, 1.0], 1.0)
        self.assertEqual(keys, [(0.0, 1.0), (dof.f32(2 / 60), 2.0), (dof.f32(5 / 60), 1.0)])
        with self.assertRaises(dof.DofError):
            dof.channel_keys([1.0] * 3 + [2.0], 3 / 60)
        rows = list(dof._channel_rows(7, keys, 1.0))
        self.assertEqual(rows[0], (dof._u32(dof.SENTINEL), (7, 0, 0, 0, dof._u32(1.0))))
        self.assertEqual(rows[-1], (dof._u32(1.0), (7, 0, 0, 0, dof._u32(1.0))))
        self.assertEqual(len(rows), len(keys) + 2)

    def test_stream_round_trip(self):
        rows = [(dof._u32(dof.SENTINEL), [(0, 0, 0, 0, 5), (2, 0, 0, 0, 6)]), (dof._u32(0.0), [(1, 1, 2, 3, 4)])]
        words = dof.encode_stream(rows)
        self.assertEqual(words[-2:], [0x7F800000, 0])
        self.assertEqual(dof.decode_stream(words), rows)
        with self.assertRaises(dof.DofError):
            dof.decode_stream(words[:-2])
        with self.assertRaises(dof.DofError):
            dof.decode_stream(dof.encode_stream([(0, [(2, 0, 0, 0, 0), (1, 0, 0, 0, 0)])]))


class CameraChannel(unittest.TestCase):
    def test_holds_and_linear_joins(self):
        channel = dof._Channel([(0, (0.0,)), (10, (10.0,)), (20, (10.0,)), (30, (40.0,))], (9.0,), holds={10})
        self.assertEqual(channel.sample(-5), ((0.0,), False))
        self.assertEqual(channel.sample(5), ((5.0,), True))
        self.assertEqual(channel.sample(15), ((10.0,), False))      # hold key
        self.assertEqual(channel.sample(25), ((25.0,), True))
        self.assertEqual(channel.sample(99), ((40.0,), False))
        self.assertEqual(dof._Channel([], (9.0,)).sample(3), ((9.0,), False))


@unittest.skipUnless(schedule, "needs ModTools 318ded4 or later (sifac_stage_dof_schedule)")
class Schedule(unittest.TestCase):
    LEAD = 100

    def run_song(self, events, frames=60, inputs=None):
        raw = timeline(events)
        records, autofocus, fired = dof.simulate(raw, defaults=ST011, lead=self.LEAD, frames=frames,
                                                 env_p=[20, 8, 0.7, 0.7, 1, 5, -1, 0.7, 0.7, 1, 5, -1], inputs=inputs)
        return raw, records, autofocus, fired

    def test_events_land_on_source_frame_minus_the_clock(self):
        events = [(50, 1, 105, block(8, 9, 0.7)),                    # pre-roll: applied at the init
                  (110, 1, 107, block(4, 5, 0.6)), (120, 1, 105, block(16, 20, 0.3)), (130, 1, 109, pack("<f", 0)),
                  (400, 1, 105, block(1, 2, 0.1))]                    # after the last frame: never fires
        raw, records, autofocus, fired = self.run_song(events)
        near = [tuple(map(float, record.params[:3])) for record in records[1:]]
        far = [tuple(map(float, record.params[3:])) for record in records[1:]]
        self.assertEqual(near[0], (0.0, 0.0, 0.0))
        self.assertEqual(far[0], (8.0, 9.0, dof.f32(0.7)))
        changes = [n for n in range(1, 60) if (near[n], far[n]) != (near[n - 1], far[n - 1])]
        self.assertEqual(changes, [10, 20, 30])
        self.assertEqual(near[10], (4.0, 5.0, dof.f32(0.6)))
        self.assertEqual(far[20], (16.0, 20.0, dof.f32(0.3)))
        self.assertEqual((near[30], far[30]), ((0.0, 0.0, 0.0), (25.0, 500.0, 1.0)))  # 109: back to the defaults
        self.assertFalse(any(autofocus))
        timing = dof.event_timing(dof.scene_events(raw), fired, lead=self.LEAD, frames=60)
        self.assertEqual(timing, {"events": 5, "preRoll": 1, "inSong": 3, "afterEnd": 1})
        with self.assertRaises(dof.DofError):
            dof.event_timing(dof.scene_events(raw), fired[1:], lead=self.LEAD, frames=60)

    def test_only_autofocus_frames_read_the_camera(self):
        def inputs(frame, time):
            return schedule.FrameInputs(camera_position=(0.0, 1.0, 10.0), camera_fov=F(0.1),
                                        interest_position=(0.0, 1.0, 0.0))
        events = [(110, 1, 107, block(4, 5, 0.6)), (120, 1, 112, pack("<B3xf", 1, 1.0)),
                  (140, 1, 112, pack("<B3xf", 0, 0.0))]
        _, records, autofocus, _ = self.run_song(events, inputs=inputs)
        _, moved, _, _ = self.run_song(events, inputs=dof._shifted(inputs))
        af = [n for n in range(60) if autofocus[n + 1]]
        self.assertEqual(af, list(range(20, 40)))
        dependent = [n for n in range(60) if records[n + 1].params != moved[n + 1].params]
        self.assertTrue(dependent and set(dependent) <= set(af))
        near = tuple(map(float, records[21].params[:3]))
        self.assertEqual(near[:2], (0.0, 9.0))                        # distance 10 + P6 (-1)


class LedgerRows(unittest.TestCase):
    def events(self, extra=()):
        return [(0, {"index": 0, "opcode": 105, "sourceFrame": 50, "payload": ""}),
                (0, {"index": 1, "opcode": 112, "sourceFrame": 120, "payload": "01000000"}),
                (0, {"index": 2, "opcode": 112, "sourceFrame": 130, "payload": "00000000"}),
                (1, {"index": 3, "opcode": 135, "sourceFrame": 110, "payload": ""}),
                (1, {"index": 4, "opcode": 100, "sourceFrame": 110, "payload": ""}),
                (0, {"index": 5, "opcode": 105, "sourceFrame": 900, "payload": ""}), *extra]

    def test_states(self):
        rows, identities = dof._event_rows("0580", self.events(), lead=100, frames=60, autofocus_frames=10,
                                           skip=None)
        self.assertEqual([row["state"] for row in rows],
                         ["converted", "approximated", "converted", "dropped", "unread", "dropped"])
        self.assertEqual(rows[0]["target"], {"sourceFrame": 50, "audioFrame": 0, "preRoll": True})
        self.assertEqual(rows[1]["target"], {"sourceFrame": 120, "audioFrame": 20})
        self.assertEqual(identities[0], "song:0580/scene-btlb/t0/f50/op105#0")
        findings, _ = gate(identities, rows)
        self.assertEqual(findings, [])

    def test_a_song_with_a_member_target_is_deferred(self):
        extra = [(0, {"index": 6, "opcode": 106, "sourceFrame": 115, "payload": ""})]
        rows, identities = dof._event_rows("0010", self.events(extra), lead=100, frames=60, autofocus_frames=0,
                                           skip=dof.DEFERRED_OPS[106])
        states = {row["record"].rsplit("/", 1)[-1]: row["state"] for row in rows}
        self.assertEqual(states["op106#6"], "deferred")
        self.assertEqual(states["op105#0"], "deferred")
        self.assertEqual(states["op135#3"], "dropped")
        self.assertTrue(all(row["adapter"].startswith("sifac_port_dof: op 106") for row in rows
                            if row["state"] == "deferred"))
        self.assertEqual(gate(identities, rows)[0], [])


class PortSongHook(unittest.TestCase):
    def run_in(self, folder, **config):
        config = {"song": "0220", "inputs": {"p0": str(Path(folder) / "p0"), "liveDatas": "L", "songsJson": "S"},
                  "buildEpoch": 1, **config}
        (Path(folder) / "p0").mkdir(exist_ok=True)
        run = port_song.Run(config, Path(folder) / "work")
        run.state["P3"] = {"bodies": [{"position": 1}]}
        return run

    def test_pd_runs_only_when_the_config_asks(self):
        with tempfile.TemporaryDirectory() as folder:
            for value, expected in ((None, False), (False, False), ("yes", False), (True, True)):
                run = self.run_in(folder, **({} if value is None else {"dof": value}))
                names = [name for name, _, _, _ in port_song.step_plan(run)]
                self.assertEqual("PD" in names, expected, value)
                if expected:
                    self.assertEqual(names[names.index("PD") - 1:names.index("PD") + 2], ["P1", "PD", "P9"])
        self.assertEqual(port_song.STEPS.index("PD"), port_song.STEPS.index("P1") + 1)

    def test_p9_reads_p1_without_a_written_dof(self):
        with tempfile.TemporaryDirectory() as folder:
            run = self.run_in(folder)
            plan = {name: inputs for name, inputs, _, _ in port_song.step_plan(run)}
            inputs = plan["P9"]()
            self.assertEqual((inputs["timeline"], inputs["stage"]),
                             (run.path("p1/compose/timeline.unity3d"), run.path("p1/layers/r6-stage.unity3d")))
            run.state["PD"] = {"applied": False, "dof": "pd/dof.json"}
            self.assertEqual(port_song.stage_outputs(run)[1], run.path("p1/layers/r6-stage.unity3d"))

    def test_p9_reads_pd_when_it_wrote_the_dof(self):
        from hashlib import sha256

        with tempfile.TemporaryDirectory() as folder:
            run = self.run_in(folder)
            run.path("pd").mkdir()
            outputs = {}
            for key in ("timeline", "stage"):
                run.path(f"pd/{key}.unity3d").write_bytes(key.encode())
                outputs[key] = {"path": f"pd/{key}.unity3d", "sha256": sha256(key.encode()).hexdigest()}
            run.state["PD"] = {"applied": True, "outputs": outputs}
            self.assertEqual(port_song.stage_outputs(run),
                             (run.path("pd/timeline.unity3d"), run.path("pd/stage.unity3d")))
            run.path("pd/stage.unity3d").write_bytes(b"changed")
            with self.assertRaises(dof.DofError):
                port_song.stage_outputs(run)

    def test_p12_takes_the_dof_rows(self):
        import types

        import sifac_port_rows as rows
        from hashlib import sha256
        from test_port_register import ledger_run

        events = LedgerRows().events()
        rows_, identities = dof._event_rows("0220", events, lead=100, frames=60, autofocus_frames=10, skip=None)
        scene = "scene_0220_000_default.btlb"
        document = {"rows": rows_, "enumerated": identities, "used": {scene: ["sifac_port_dof (per-event rows below)",
                                                                             {"applied": True}]}}
        btl_parse = types.SimpleNamespace(parse_btlb=lambda raw, kind: {"events": [], "tracks": []})
        with tempfile.TemporaryDirectory() as folder:
            run = ledger_run(folder, None)
            index = json.loads(run.path("src-index.json").read_text())
            index["entries"].append(f"0220.pac/timeline.pac/{scene}")
            run.path("src-index.json").write_text(json.dumps(index))
            run.path("pd").mkdir()
            text = json.dumps(document)
            run.path("pd/dof.json").write_text(text)
            run.state["PD"] = {"dof": "pd/dof.json", "sha256": sha256(text.encode()).hexdigest()}
            with mock.patch.dict(sys.modules, {"btl_parse": btl_parse}), \
                    mock.patch.object(rows, "stage_event_rows", return_value=[]), \
                    mock.patch.object(rows, "stage_library_rows", return_value=[]), \
                    mock.patch.object(rows, "stage_event_identities", return_value=[]), \
                    mock.patch.object(rows, "timeline_tracks", return_value=[]), \
                    mock.patch.object(port_song, "_pack_timeline", return_value=b""):
                result = port_song.p12_ledger(run)
                ledger = json.loads(run.path("ledger.json").read_text())
            self.assertEqual(result["findings"], [])
            by_record = {row["record"]: row for row in ledger["rows"]}
            self.assertEqual(by_record[f"song:0220/pac/0220.pac/timeline.pac/{scene}"]["state"], "converted")
            self.assertEqual(by_record["song:0220/scene-btlb/t0/f120/op112#1"]["state"], "approximated")
            run.path("pd/dof.json").write_text(text + " ")
            with self.assertRaises(dof.DofError):
                dof.ledger_part(run)


class Run:
    """A finished port_song WORK read in place; PD writes under `out`."""

    def __init__(self, work, out, config):
        self.work, self.out, self.config = Path(work), Path(out), config
        self.state = {name: json.loads((self.work / "steps" / f"{name}.json").read_text())["result"]
                      for name in ("P0", "P1", "P6")}

    def path(self, *parts):
        return (self.out if parts[0] == "pd" else self.work).joinpath(*parts)


def donor():
    from hashlib import sha256

    from sifac_0540_stock import TEMPLATES

    data = (Path(STOCK) / "laser-shader.unity3d").read_bytes()
    assert sha256(data).hexdigest() == TEMPLATES["laser-shader.unity3d"][2]
    return data


class RealSong:
    WORK = CONFIG = None
    PINS = {}

    def test_step(self):
        from hashlib import sha256

        config = json.loads(Path(self.CONFIG).read_text())
        with tempfile.TemporaryDirectory() as folder:
            result = dof.step(Run(self.WORK, folder, config), stock_fetch=donor)
            document = json.loads((Path(folder) / "pd/dof.json").read_text())
            hashes = {name: sha256((Path(folder) / "pd" / name).read_bytes()).hexdigest()
                      for name in ("stage.unity3d", "timeline.unity3d")}
        self.assertTrue(result["applied"])
        self.assertEqual(hashes, self.PINS["hashes"])
        self.assertEqual(result["keys"], self.PINS["keys"])
        self.assertEqual(document["timing"], self.PINS["timing"])
        self.assertEqual((document["frames"], document["autofocus"]["frames"],
                          document["autofocus"]["interestInterpolatedFrames"]), self.PINS["frames"])
        self.assertEqual(document["autofocus"]["inputDependentFrames"] <= document["autofocus"]["frames"], True)
        self.assertEqual(document["verify"]["evaluations"], 2 * 6 * document["frames"])
        self.assertEqual(document["clientCheck"], {"oldClientAccepts": False, "newClientAccepts": True,
                                                   "newClientRejectedFrames": 0, "firstRejectedFrames": []})
        self.assertEqual(document["defaults"]["values"], ST011)
        self.assertEqual(document["defaults"]["lgtSha256"],
                         "828385fb17f1e4b146d3b13f78a175a38acd6555b0c9ad354ab5546d86c91d4f")
        self.assertEqual(gate(document["enumerated"], document["rows"])[0], [])


@unittest.skipUnless(schedule and RUN_0580 and CONFIG_0580 and STOCK and os.environ.get("SIFAC_TOOLS_DIR"),
                     "Set SIFAC_TEST_DOF_0580_RUN/CONFIG, ELICHIKA_TEST_STAGE_BLEND_STOCK and SIFAC_TOOLS_DIR")
class Real0580(RealSong, unittest.TestCase):
    WORK, CONFIG = RUN_0580, CONFIG_0580
    PINS = {"hashes": {"stage.unity3d": "18436e0d1a44c326f225b1210158b436fc672de30c390a4773c04acf86474976",
                       "timeline.unity3d": "4729a909d59cba7b7b400af477ba7a8fc9eac8f016915dec55541cb0f00c6b19"},
            "keys": {"Near.x": 1, "Near.y": 722, "Near.z": 158, "Far.x": 778, "Far.y": 765, "Far.z": 486},
            "timing": {"afterEnd": 0, "events": 105, "inSong": 101, "preRoll": 4},
            "frames": (7395, 2399, 6)}


@unittest.skipUnless(schedule and RUN_0220 and CONFIG_0220 and STOCK and os.environ.get("SIFAC_TOOLS_DIR"),
                     "Set SIFAC_TEST_GROUP_0220_RUN/CONFIG, ELICHIKA_TEST_STAGE_BLEND_STOCK and SIFAC_TOOLS_DIR")
class Real0220(RealSong, unittest.TestCase):
    WORK, CONFIG = RUN_0220, CONFIG_0220
    PINS = {"hashes": {"stage.unity3d": "18436e0d1a44c326f225b1210158b436fc672de30c390a4773c04acf86474976",
                       "timeline.unity3d": "f5eb4988581ded731a3fd25c553341d67dcedae83e49bbe41b8fde25682f4268"},
            "keys": {"Near.x": 5, "Near.y": 2923, "Near.z": 559, "Far.x": 2929, "Far.y": 2926, "Far.z": 559},
            "timing": {"afterEnd": 0, "events": 43, "inSong": 39, "preRoll": 4},
            "frames": (7344, 5957, 1299)}


if __name__ == "__main__":
    unittest.main()
