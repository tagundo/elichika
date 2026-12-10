"""The "download all SIFAC stages" option is wired the same way on every front end."""
import json
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import sifac_stage_library  # noqa: E402

ANDROID = ROOT / "android/app/src/main"
STRINGS = ("act_download_sifac_stages", "confirm_download_sifac_stages", "confirm_download_sifac_stages_uncounted",
           "sifac_stages_unavailable")


class SIFACStageUITests(unittest.TestCase):
    def test_android_action_runs_the_server_command(self):
        actions = json.loads((ANDROID / "assets/actions.json").read_text(encoding="utf-8"))["actions"]
        action = next(a for a in actions if a.get("id") == "download_sifac_stages")
        self.assertEqual(action["group"], "grp_downloads")
        self.assertEqual(action["type"], "binary")
        self.assertEqual(action["args"], ["download_sifac_stages"])
        self.assertIs(action["stop_server"], True)
        self.assertEqual(action["label_id"], "act_download_sifac_stages")

    def test_android_strings_exist_in_every_locale(self):
        for folder in ("values", "values-ko", "values-ja"):
            names = {e.get("name"): e.text for e in ET.parse(ANDROID / "res" / folder / "strings.xml").getroot()}
            for key in STRINGS:
                self.assertTrue(names.get(key), f"{folder}/strings.xml lacks {key}")
            self.assertIn("%1$d", names["confirm_download_sifac_stages"])
            # Only missing or changed stages are downloaded, so the listed total is an upper bound.
            self.assertIn({"values": "up to %2$s", "values-ko": "최대 %2$s", "values-ja": "最大%2$s"}[folder],
                          names["confirm_download_sifac_stages"])

    def test_android_confirmation_reads_the_copied_manifest(self):
        source = (ANDROID / "java/com/tagundo/elichika/MainActivity.kt").read_text(encoding="utf-8")
        self.assertIn('if (id == "download_sifac_stages") { confirmSifacStages(a); return }', source)
        body = source.split("private fun confirmSifacStages(", 1)[1].split("private fun runBinary(", 1)[0]
        self.assertIn('assets.open("sifac_stage_library.json")', body)
        # An empty library is reported before anything can stop the server.
        self.assertLess(body.index("sifac_stages_unavailable"), body.index("runBinary(a)"))
        # Only a copied manifest that lists nothing means "no stages": a local build without the copy
        # asks without a count and lets the server command, whose embedded manifest decides, run.
        self.assertIn("if (listed != null && (stages == null || stages.length() == 0))", body)
        self.assertIn("R.string.confirm_download_sifac_stages_uncounted", body)
        workflow = (ROOT / ".github/workflows/android.yml").read_text(encoding="utf-8")
        for line in ("python3 -I sifac_stage_library.py check",
                     "cp assetdata/sifac_stage_library.json android/app/src/main/assets/sifac_stage_library.json",
                     "cmp assetdata/sifac_stage_library.json android/app/src/main/assets/sifac_stage_library.json"):
            self.assertIn(line, workflow)

    def test_an_empty_library_hides_the_option(self):
        # An option that offers stages the build does not list misleads; so does a guessed size.
        source = (ANDROID / "java/com/tagundo/elichika/MainActivity.kt").read_text(encoding="utf-8")
        loop = source.split("for (a in loadActions()) {", 1)[1].split("val b = Button(this)", 1)[0]
        self.assertIn('if (a.optString("id") == "download_sifac_stages" && sifacStagesListed() == 0) continue', loop)
        helper = source.split("private fun sifacStagesListed(): Int? {", 1)[1].split("\n    }\n", 1)[0]
        self.assertIn('assets.open("sifac_stage_library.json")', helper)
        self.assertIn("?: return null", helper)
        actions = json.loads((ANDROID / "assets/actions.json").read_text(encoding="utf-8"))["actions"]
        labels = [a["label"] for a in actions if a.get("id") == "download_sifac_stages"]
        for folder in ("values", "values-ko", "values-ja"):
            names = {e.get("name"): e.text for e in ET.parse(ANDROID / "res" / folder / "strings.xml").getroot()}
            labels.append(names["act_download_sifac_stages"])
        self.assertEqual(len(labels), 4)
        for label in labels:
            self.assertNotRegex(label, r"\d\s*GB", label)
        menu = (ROOT / "elichika_utility.sh").read_text(encoding="utf-8").split("download_missing_menu() {", 1)[1]
        self.assertIn("    if grep -q '^      \"pack_name\": ' assetdata/sifac_stage_library.json 2>/dev/null; then\n"
                      "        echo \"3. SIFAC stages (all listed, from archive.org/GitHub)\"\n"
                      "    fi\n", menu)

    def test_server_command_and_ci_are_wired(self):
        main = (ROOT / "main.go").read_text(encoding="utf-8")
        self.assertIn('os.Args[1] == "download_sifac_stages"', main)
        # Temp files of fills killed with the previous server are removed once it listens again.
        self.assertIn("go asset.SweepSIFACStageTempsAtStartup()", main)

    def test_ci_runs_these_tests_in_their_own_step(self):
        # GitHub runs each `run:` block with bash -e, so a command after a failing one never runs.
        # The SIFAC tests must be the only command of their step, ahead of the other test steps.
        workflow = (ROOT / ".github/workflows/tests.yml").read_text(encoding="utf-8")
        steps = re.split(r"\n(?=      - (?:name|uses):)", workflow)
        owning = [index for index, step in enumerate(steps) if "test_sifac_stage_*.py" in step]
        self.assertEqual(len(owning), 1, "the SIFAC tests must run in exactly one step")
        step = steps[owning[0]]
        commands = [line.strip() for line in step.split("run:", 1)[1].splitlines() if line.strip() not in ("", "|")]
        self.assertEqual(commands, ["python3 -m unittest discover -s tests -p 'test_sifac_stage_*.py' -v"])
        self.assertNotIn("if:", step)
        first_test_step = next(index for index, text in enumerate(steps) if "run:" in text)
        self.assertEqual(owning[0], first_test_step, "the SIFAC step must come before every other run step")

    @unittest.skipUnless(shutil.which("bash"), "bash is required")
    def test_utility_script_option_skips_an_empty_library(self):
        script = ROOT / "elichika_utility.sh"
        subprocess.run(["bash", "-n", str(script)], check=True)
        source = script.read_text(encoding="utf-8")
        self.assertIn("3) download_sifac_stages ;;", source)
        function = source.split("\ndownload_sifac_stages() {", 1)[1].split("\n}\n", 1)[0]
        function = "download_sifac_stages() {" + function + "\n}\n"
        self.assertIn("run_game_download download_sifac_stages", function)

        sha = "ab" * 32
        stages = []
        for index, size in ((1, 3 << 20), (2, 5 << 20)):
            stage_id = f"st{index:03d}"
            name = sifac_stage_library.pack_name(stage_id, 1, sha)
            stages.append({"id": stage_id, "source": f"stage{index}", "version": 1, "platform": "android",
                           "pack_name": name, "file": name + ".bin", "size": size, "sha256": sha,
                           "link": {"pack_name": "nested", "size": 1 << 30}})
        listed = {"schema": 1, "archive_item": "elichika-sifac-stages", "archive_session": "0123456789abcdef0123456789abcdef",
                  "github_release_tag": "sifac-stages", "stages": stages}
        sifac_stage_library.validate(listed)

        def run(manifest, answer=""):
            with tempfile.TemporaryDirectory() as directory:
                if manifest is not None:
                    (Path(directory) / "assetdata").mkdir()
                    (Path(directory) / "assetdata/sifac_stage_library.json").write_bytes(manifest)
                stub = 'run_game_download() { echo "RUN $*"; }\n' + function + "download_sifac_stages\n"
                return subprocess.run(["bash", "-c", stub], cwd=directory, input=answer,
                                      capture_output=True, text=True, timeout=10).stdout

        shipped = (ROOT / "assetdata/sifac_stage_library.json").read_bytes()
        for manifest in (None, shipped):
            output = run(manifest)
            self.assertIn("No SIFAC stages are listed", output)
            self.assertNotIn("RUN", output)
        # The server is stopped and about 1 GB may follow, so the option asks first; only yes runs it.
        for answer in ("", "\n", "n\n", "no\n", "x\n"):
            output = run(sifac_stage_library.dump_manifest(listed), answer)
            self.assertIn("2 SIFAC stages are listed (8 MB in total)", output)
            self.assertNotIn("RUN", output, repr(answer))
        for answer in ("y\n", "Y\n", "yes\n"):
            self.assertIn("RUN download_sifac_stages", run(sifac_stage_library.dump_manifest(listed), answer), repr(answer))


if __name__ == "__main__":
    unittest.main()
