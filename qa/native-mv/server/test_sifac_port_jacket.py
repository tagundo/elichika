from io import BytesIO
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

import sifac_port_jacket as jacket


class JacketTest(unittest.TestCase):
    def test_gl_id_must_actually_name_the_same_song(self):
        with TemporaryDirectory() as root:
            for db, sql in [("masterdata", "CREATE TABLE m_live AS SELECT 11 live_id, 'k.title' name"),
                            ("dictionary_en_k", "CREATE TABLE m_dictionary AS SELECT 'title' id, 'Blueberry ♡ Train' message")]:
                conn = sqlite3.connect(Path(root) / (db + ".db"))
                conn.execute(sql)
                conn.close()
            jacket.verify_match(root, 11, "Blueberry ♥ Train")
            with self.assertRaisesRegex(ValueError, "Refusing"):
                jacket.verify_match(root, 11, "Love Wing Bell")
            with self.assertRaisesRegex(ValueError, "Missing"):
                jacket.verify_match(root, 12, "Blueberry ♥ Train")
            self.assertEqual(jacket.normalized("Beginner&apos;s Sailing"), "beginner's sailing")

    def test_title_cards_are_stable_and_song_specific(self):
        from PIL import Image
        first = jacket.title_card("0280", "Love Wing Bell")
        self.assertEqual(first, jacket.title_card("0280", "Love Wing Bell"))
        self.assertNotEqual(first, jacket.title_card("0330", "Love Wing Bell"))
        self.assertNotEqual(first, jacket.title_card("0280", "Korekara no Someday"))
        for data in (first, jacket.title_card("1210", "Natsu e no Tobira: Never end ver."),
                     jacket.title_card("0340", "Susume→Tomorrow"), jacket.title_card("0390", "?←HEARTBEAT"),
                     jacket.title_card("0360", "Mi wa μ'sic no Mi")):
            with Image.open(BytesIO(data)) as image:
                self.assertEqual((image.format, image.size), ("PNG", (400, 400)))
                image.verify()
        for title in ("", "x" * 200, "你好"):
            with self.assertRaises(ValueError):
                jacket.title_card("0280", title)
