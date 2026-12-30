"""The converted arcade charts in the Android app, whose SIFAC songs come from its own installer (sifac_common).

That installer keeps the same record as the one of the other platforms, so the chart tools are the same. Here:
the tools are offered, and the Android installer still knows its songs while they have converted charts. The
servers are the synthetic ones of the SIFAC tests.
"""
import copy
import hashlib
import importlib.util
import os
import unittest

from unittest.mock import patch

import sifac_charts
import sifac_install

from adminui.tools import installers, registry, sifac_android_data, sifac_common, sifac_units as android
from tests import test_adminui_sifac_charts as desktop

PLACE, KEPT = "assets/stages/93001301.json", ".sifac-charts/assets/stages/93001301.json"


def android_registry(bank):
    """The tool list as the Android app builds it, with or without the private SIFAC data in the app."""
    spec = importlib.util.spec_from_file_location("adminui.tools._android_registry", registry.__file__)
    module = importlib.util.module_from_spec(spec)
    songs = [{"id": "sifac_common_install", "label": "SIFAC", "description": "", "fields": [], "run": None}]
    with patch.object(installers, "running_on_android", lambda: True), \
            patch.object(sifac_android_data, "available", lambda: bank), \
            patch.object(sifac_common, "tools", lambda: songs):
        spec.loader.exec_module(module)
    return module


class AndroidRegistryTests(unittest.TestCase):
    def test_the_chart_tools_come_with_the_songs(self):
        module = android_registry(True)
        names = [tool["id"] for tool in module.TOOLS]
        first = names.index("sifac_common_install")
        self.assertEqual(names[first:first + 3], ["sifac_common_install", "install_sifac_charts", "remove_sifac_charts"])
        self.assertNotIn("install_sifac", names)
        for tool in module.public_tools("ko"):  # every tool a field points to is there
            for field in tool["fields"]:
                self.assertIn(field.get("empty_tool", names[0]), names, tool["id"])

    def test_an_app_without_the_songs_has_no_chart_tools(self):
        self.assertFalse([tool["id"] for tool in android_registry(False).TOOLS if "sifac" in tool["id"]])

    def test_the_other_platforms_are_unchanged(self):
        field = registry.get_tool("install_sifac_charts")["fields"][0]
        self.assertEqual(field["empty_tool"], "install_sifac")


class AndroidInstallerTests(unittest.TestCase):
    """The song 0001 with its converted charts, seen by the Android installer."""

    locate, run_tool, add, song, charts = (getattr(desktop.ChartToolTests, name)
                                           for name in ("locate", "run_tool", "add", "song", "charts"))

    def setUp(self):
        desktop.ChartToolTests.setUp(self)
        self.song("0001")
        self.root = self.root.resolve()
        self.info = sifac_install.state(self.root)["bank"].info
        self.original = (self.root / PLACE).read_bytes()
        self.run_tool("install_sifac_charts", units=["all"], addon="charts.zip")
        self.converted = (self.root / PLACE).read_bytes()

    def missing(self, info=None):
        return [rel for _, members in android.select_units(self.root, info or self.info, self.info) for rel in members
                if rel.startswith("assets/")]  # The synthetic server keeps its packs in another folder.

    def test_private_chart_zip_is_reused_and_removal_can_be_preserved(self):
        self.run_tool("remove_sifac_charts", units=["all"])
        uploads = self.root / installers.ANDROID_UPLOADS
        uploads.mkdir(exist_ok=True)
        apply = lambda choice=None: sifac_common.install_local_charts(self.root, choice)
        (uploads / "other.zip").write_bytes((self.drop / "charts.zip").read_bytes())
        self.assertIn("파일 추가", apply())
        path = uploads / "sifac-charts.zip"
        path.write_bytes(b"broken")
        self.assertIn("설치 실패", apply())
        newer = uploads / ("sifac-charts-" + "f" * 32 + ".zip")
        newer.write_bytes((uploads / "other.zip").read_bytes())
        os.utime(path, (1, 1))
        self.assertIn("파일 추가", apply(["../charts.zip"]))
        apply("off")
        self.assertFalse(self.charts())
        self.assertIn("1곡 설치", apply([newer.name]))
        self.assertIn("1곡 유지", apply("auto"))
        self.run_tool("remove_sifac_charts", units=["all"])
        self.assertIn("1곡 설치", apply())
        self.assertEqual(self.charts(), {"0001": [93001101, 93001201, 93001301]})

    def test_an_update_finds_nothing_to_do(self):
        self.assertNotEqual(self.converted, self.original)
        self.assertEqual(self.missing(), [])
        self.run_tool("remove_sifac_charts", units=["all"])
        self.assertEqual((self.missing(), (self.root / PLACE).read_bytes()), ([], self.original))

    def test_an_update_of_the_songs_chart_leaves_the_converted_one(self):
        data, info = b'{"newer":1}', copy.deepcopy(self.info)
        digest = hashlib.sha256(data).hexdigest()
        info["files"][PLACE] = ["songs", "chart_" + digest + ".json", digest, len(data)]
        self.assertEqual(self.missing(info), [PLACE])
        incoming = self.root / ".sifac-incoming"
        incoming.mkdir()
        undo = []
        for again in range(2):  # taken back once, then installed
            (incoming / digest).write_bytes(data)
            android._install_one(self.root, self.info, incoming / digest, self.root / PLACE, digest, len(data), undo)
            self.assertEqual((self.root / PLACE).read_bytes(), self.converted)
            self.assertEqual((self.root / KEPT).read_bytes(), data)
            if not again:
                android._rollback(undo)
                undo.clear()
                self.assertEqual((self.root / KEPT).read_bytes(), self.original)
        self.run_tool("remove_sifac_charts", units=["all"])
        self.assertEqual((self.root / PLACE).read_bytes(), data)

    def test_a_changed_file_is_still_refused(self):
        (self.root / KEPT).write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "Kept " + PLACE):
            self.missing()
    def test_only_the_three_selected_difficulties_are_written(self):
        self.assertEqual(self.charts(), {"0001": [93001101, 93001201, 93001301]})
        for kind in (35, 37):
            self.assertFalse((self.root / f"assets/stages/93001{kind}1.json").exists())

    @unittest.skipUnless(hasattr(os, "fork"), "needs a child process")
    def test_update_recovers_interrupted_removal_before_reading_the_bank(self):
        for moment in ("commit", "committed"):
            with self.subTest(moment=moment):
                child = os.fork()
                if not child:
                    try:
                        sifac_charts.remove(self.root, step=lambda name: os._exit(9) if name == moment else None)
                    finally:
                        os._exit(1)
                self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]), 9)
                self.assertTrue(sifac_charts.pending(self.root))
                # Stop at the first catalog read, before any downloads or server control.
                with patch.object(sifac_common, "_root", return_value=self.root), \
                        patch.object(sifac_common, "metadata", return_value=self.info), \
                        patch.object(sifac_common, "connect", side_effect=InterruptedError):
                    with self.assertRaises(InterruptedError):
                        sifac_common.run(self.job, {})
                self.assertFalse(sifac_charts.pending(self.root))
                self.assertEqual(self.missing(), [])
                expected = self.converted if moment == "commit" else self.original
                self.assertEqual((self.root / PLACE).read_bytes(), expected)


if __name__ == "__main__":
    unittest.main()
