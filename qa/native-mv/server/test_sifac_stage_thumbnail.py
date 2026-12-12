"""sifac_stage_thumbnail: canonical PNG bytes, output layout and refusals (Blender and ModTools stubbed;
the real render is the maintainer step in docs/sifac_stage_library.ko.md)."""

from hashlib import sha256
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

from PIL import Image, PngImagePlugin

import sifac_stage_thumbnail as thumbnail


def png(size=(thumbnail.WIDTH, thumbnail.HEIGHT), colour=(10, 20, 30), text=None):
    out = io.BytesIO()
    info = PngImagePlugin.PngInfo()
    for key, value in (text or {}).items():
        info.add_text(key, value)
    Image.new("RGB", size, colour).save(out, format="PNG", pnginfo=info)
    return out.getvalue()


class StageThumbnailTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.pacs = self.root / "stage"
        self.pacs.mkdir()
        for name in ("st011.pac", "st101.pac", "st013.pac", "readme.txt", "st11.pac"):
            (self.pacs / name).write_bytes(name.encode())

    def test_canonical_png_drops_metadata_and_keeps_pixels(self):
        stamped = png(text={"Date": "2026/12/12 02:00:00", "RenderTime": "00:01.82"})
        other = png(text={"Date": "2026/12/13 09:30:00", "RenderTime": "00:02.10"})
        self.assertNotEqual(stamped, other)
        self.assertEqual(thumbnail.canonical_png(stamped), thumbnail.canonical_png(other))
        with Image.open(io.BytesIO(thumbnail.canonical_png(stamped))) as image:
            self.assertEqual((image.size, image.mode, image.getpixel((5, 5)), dict(image.text)),
                             ((480, 270), "RGB", (10, 20, 30), {}))
        with self.assertRaisesRegex(thumbnail.ThumbnailError, "not 480x270"):
            thumbnail.canonical_png(png(size=(320, 180)))

    def test_the_blender_script_compiles_and_uses_the_fixed_camera(self):
        compile(thumbnail.BLENDER_SCRIPT, "render.py", "exec")
        self.assertEqual((thumbnail.CAMERA["location"], thumbnail.CAMERA["target"], thumbnail.CAMERA["lensMm"]),
                         ([0.0, 14.0, 3.0], [0.0, -4.0, 2.5], 20.0))
        self.assertEqual((thumbnail.RENDER["samples"], thumbnail.RENDER["seed"], thumbnail.RENDER["denoising"]), (32, 0, False))

    def stub(self, failing=()):
        def stage_glb(pac, modtools, noesis_tools):
            if pac.stem in failing:
                raise thumbnail.ThumbnailError(f"{pac.name}: unsupported texture")
            return b"glb " + pac.name.encode(), sha256(pac.read_bytes()).hexdigest()

        def render(glb, blender, work, threads):
            colour = tuple(glb[-7:-4])
            return thumbnail.canonical_png(png(colour=colour)), "4.3.2"

        return mock.patch.multiple(thumbnail, stage_glb=stage_glb, render=render)

    def test_run_writes_pictures_sums_and_inputs(self):
        out = self.root / "thumbs"
        with self.stub(failing={"st013"}):
            document = thumbnail.run(self.pacs, out, "modtools", "noesis", "blender", log=lambda *_: None)
        self.assertEqual([item["id"] for item in document["stages"]], ["st011", "st101"])
        self.assertEqual(document["failed"], [{"id": "st013", "pac": "st013.pac", "reason": "st013.pac: unsupported texture"}])
        self.assertEqual(json.loads((out / "thumbnails.json").read_text()), document)
        sums = []
        for item in document["stages"]:
            data = (out / item["file"]).read_bytes()
            self.assertEqual((item["size"], item["sha256"], item["pacSha256"]),
                             (len(data), sha256(data).hexdigest(), sha256(item["pac"].encode()).hexdigest()))
            sums.append(f"{item['sha256']}  {item['file']}")
        self.assertEqual((out / "SHA256SUMS").read_text().splitlines(), sums)
        self.assertEqual(sorted(path.name for path in out.iterdir()), ["SHA256SUMS", "st011.png", "st101.png", "thumbnails.json"])
        # Selected stages only; a missing one is refused before anything is written.
        with self.stub():
            document = thumbnail.run(self.pacs, self.root / "one", "m", "n", "b", stages=["st101"], log=lambda *_: None)
        self.assertEqual([item["id"] for item in document["stages"]], ["st101"])
        with self.stub(), self.assertRaisesRegex(thumbnail.ThumbnailError, "no st999.pac"):
            thumbnail.run(self.pacs, self.root / "none", "m", "n", "b", stages=["st999"], log=lambda *_: None)
        self.assertFalse((self.root / "none").exists())

    def test_refuses_an_output_folder_in_the_repository_or_in_use(self):
        with self.stub():
            with self.assertRaisesRegex(thumbnail.ThumbnailError, "inside the repository"):
                thumbnail.run(self.pacs, thumbnail.REPOSITORY / "stage-thumbs", "m", "n", "b", log=lambda *_: None)
            used = self.root / "used"
            used.mkdir()
            (used / "old.png").write_bytes(b"x")
            with self.assertRaisesRegex(thumbnail.ThumbnailError, "not an empty folder"):
                thumbnail.run(self.pacs, used, "m", "n", "b", log=lambda *_: None)
        self.assertFalse((thumbnail.REPOSITORY / "stage-thumbs").exists())


if __name__ == "__main__":
    unittest.main()
