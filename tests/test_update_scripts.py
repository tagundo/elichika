"""Updates and Clear Cache Database keep the only copy of installed mods. Nothing here uses the network."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
MODS = {"static/0a1b2c3dbody": "costume", "static/assets/song": "song", "assets/stages/990000001.json": "chart",
        "assets/package/suit/my.zip": "zip", ".costume-management/receipts/a.json": "receipt",
        "addon-receipts/old.json": "live receipt", "unfinished_addon.json": "unfinished",
        "backup_db/2026/userdata.db": "backup", "serverstate.db": "state", "imported_packs.json": "[]",
        "encrypted_data/files/files/pkg0/0_tower": "picture", "assets/data/my tower.zip": "tower zip",
        "static/..odd": "file"}
DATA = {"userdata.db": "accounts", "serverdata.db": "server", "config.json": "{}", "assets/db/gl/asset_a_en.db": "mods gl",
        "assets/db/jp/asset_a_ja.db": "mods jp"}
FRESH = {"elichika": "", "assets/db/gl/asset_a_en.db": "stock", "assets/db/jp/asset_a_ja.db": "stock",
         "assets/stages/10001101.json": "new chart", "assets/package/suit/tagundo/EliBase.zip": "new zip"}


@unittest.skipUnless(shutil.which("bash") and os.name == "posix", "needs bash")
class UpdateTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.parent = Path(temporary.name).resolve() / "my games"
        self.root = self.parent / "elichika3"
        self.write({**FRESH, "assets/stages/10001101.json": "old chart", **DATA, **MODS, ".git/x": ""})
        self.tools = self.parent.parent / "tools"
        self.tools.mkdir()
        fresh = "".join(f"mkdir -p \"$D/$(dirname {name})\"; printf %s '{text}' > \"$D/{name}\"; chmod +x \"$D/{name}\"\n"
                        for name, text in FRESH.items())
        # basic_update.sh pipes install.sh from curl into bash; update.sh asks git to renew assets/
        self.tool("curl", 'case "$*" in *install.sh*) cat "$TOOLS/install.sh";; *) exit 1;; esac')
        (self.tools / "install.sh").write_text('rm -rf "$INSTALL_NAME"; [ -n "${FAIL:-}" ] && exit 1\nD="$INSTALL_NAME"\n' + fresh)
        self.tool("git", 'case "$1 $2" in "rev-parse --abbrev-ref") echo main;; "submodule deinit") rm -rf assets; mkdir assets;;\n'
                         '"submodule update") [ -n "${FAIL:-}" ] && exit 1; D=.\n' + fresh + ';; esac; exit 0')
        for name in ("go", "pkill", "pgrep", "sleep"):
            self.tool(name, "[ $(basename $0) != pgrep ]")

    def tool(self, name, body):
        path = self.tools / name
        path.write_text("#!/usr/bin/env bash\n" + body + "\n")
        path.chmod(0o755)

    def write(self, files):
        for name, text in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            path.chmod(0o755)

    def run_script(self, name, **environment):
        return subprocess.run(["bash", str(ROOT / "bin" / name)], cwd=self.root, text=True, capture_output=True, timeout=60,
                              env={**os.environ, "PATH": f"{self.tools}:{os.environ['PATH']}", "TOOLS": str(self.tools),
                                   **environment})

    def assert_kept(self, *groups):
        for name, text in {key: value for group in groups for key, value in group.items()}.items():
            self.assertEqual((self.root / name).read_text(), text, name)

    def test_both_updates_keep_mods_data_and_new_files(self):
        for script in ("update.sh", "basic_update.sh"):
            with self.subTest(script=script):
                done = self.run_script(script)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assert_kept(MODS, DATA, {name: text for name, text in FRESH.items() if text.startswith("new")})
                self.assertEqual([path.name for path in self.parent.iterdir()], ["elichika3"])

    def repository(self):
        """The folder as git sees it: only the files of FRESH belong to the project and its assets."""
        real = shutil.which("git", path=os.defpath) or "/usr/bin/git"
        stub = (self.tools / "git").read_text().split("\n", 1)[1]
        self.tool("git", f'case "$*" in *ls-files*) exec {real} "$@";; esac\n' + stub)
        shutil.rmtree(self.root / ".git")
        for folder, names in ((self.root / "assets", [name[7:] for name in FRESH if name.startswith("assets/")]),
                              (self.root, [])):
            (folder / "tracked.txt").write_text("project")
            for command in (["init", "-q"], ["add", "-f", "tracked.txt", *names]):
                subprocess.run([real, "-C", str(folder), *command], check=True, capture_output=True)

    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_whatever_the_project_does_not_know_stays(self):
        others = {"mypacks/0a1b2c3dbody": "the only copy", "my notes/\n odd 'name\".txt": "notes", "sql/a.sql": "sql",
                  "assets/my picture.png": "picture", "assets/db/old.db": "db", "userdata.db.mine": "own copy",
                  ".viewer-cache/a": "x"}
        for script in ("update.sh", "basic_update.sh"):
            with self.subTest(script=script):
                self.write({**DATA, **MODS, **others})
                self.repository()
                done = self.run_script(script)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assert_kept(MODS, DATA, others)
                self.assertEqual([path.name for path in self.parent.iterdir()], ["elichika3"])

    def test_a_pack_folder_inside_the_server_folder_stays(self):
        for number, value in enumerate(("mypacks", "./my packs/", "assets/packs", str(self.root / "own"), "static/packs")):
            folder = value.replace(str(self.root) + "/", "").strip("./")
            config = '{"cdn_server": "x", "cdn_cache_dir": "%s", "a": "b"}' % value.replace("/", "\\/" if number % 2 else "/")
            for script in ("update.sh", "basic_update.sh"):
                with self.subTest(value=value, script=script):
                    self.write({"config.json": config, folder + "/0a1b2c3dbody": "the only copy", ".git/x": ""})
                    done = self.run_script(script)
                    self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                    self.assert_kept({"config.json": config, folder + "/0a1b2c3dbody": "the only copy"})
        # Outside, or no folder of its own: left alone
        for value in ("", "/", ".", "../elsewhere", "~/storage/packs", "/somewhere", "mypacks/../.."):
            self.write({"config.json": '{"cdn_cache_dir": "%s"}' % value, ".git/x": ""})
            with self.subTest(value=value):
                self.assertEqual(self.run_script("basic_update.sh").returncode, 0)

    def test_a_file_that_cannot_be_put_back_is_kept_and_named(self):
        stubborn = ('case "$*" in *990000001.json*) case "$2" in ./*|elichika3/*) exit 1;; esac;; esac; '
                    f'exec {shutil.which("mv")} "$@"')
        for script, backup in (("update.sh", "elichika_backup_files"), ("basic_update.sh", "elichika_files.temp")):
            with self.subTest(script=script):
                self.write({**DATA, **MODS, ".git/x": ""})
                self.tool("mv", stubborn)
                done = self.run_script(script)
                (self.tools / "mv").unlink()
                self.assertNotEqual(done.returncode, 0)
                self.assertNotIn("Updated successfully", done.stdout)
                self.assertIn(backup, done.stderr)
                self.assertEqual((self.parent / backup / "assets/stages/990000001.json").read_text(), "chart")
                self.write({".git/x": ""})
                self.assertEqual(self.run_script(script).returncode, 0)  # the next update puts it back
                self.assert_kept(MODS)

    def test_a_failed_update_loses_nothing_and_the_next_one_puts_it_back(self):
        failed = self.run_script("basic_update.sh", FAIL="1")
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("elichika_files.temp", failed.stderr)
        self.assertFalse(self.root.exists())
        self.write(FRESH)  # the player installs once more and updates again
        (self.root / "elichika").chmod(0o755)
        self.assertEqual(self.run_script("basic_update.sh").returncode, 0)
        self.assert_kept(MODS, {name: DATA[name] for name in ("userdata.db", "serverdata.db", "config.json")})
        kept = [path for path in self.parent.iterdir() if path.name.startswith("gl.temp.")]
        self.assertEqual([(path / "asset_a_en.db").read_text() for path in kept], ["mods gl"])

    def test_a_failed_normal_update_keeps_the_charts(self):
        self.assertNotEqual(self.run_script("update.sh", FAIL="1").returncode, 0)
        self.assertEqual(self.run_script("update.sh").returncode, 0)
        self.assert_kept(MODS, {"userdata.db": "accounts", "serverdata.db": "server"})

    def test_clear_cache_database_keeps_every_other_folder(self):
        self.write({"static/0123456789abcdef/masterdata_a_ko": "x", "static/pac0/abc123": "pack", "static/mods/body": "mod"})
        shutil.copy(ROOT / "elichika_reset.py", self.root)
        done = subprocess.run([sys.executable, "elichika_reset.py", "-nostage"], cwd=self.root, capture_output=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse((self.root / "static/0123456789abcdef").exists())
        self.assert_kept(MODS, {"static/pac0/abc123": "pack", "static/mods/body": "mod"})


if __name__ == "__main__":
    unittest.main()
