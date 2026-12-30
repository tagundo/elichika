"""Run the full correction inventory check with SIFAC_TEST_KIT pointing to a local kit."""
import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sifac_catalog as catalog


class KitPins(unittest.TestCase):
    def test_catalogs_cannot_be_swapped(self):
        for manifest, own, other in ((catalog.KIT, catalog.CATALOG, catalog.CATALOG_1745),
                                     (catalog.KIT_1745, catalog.CATALOG_1745, catalog.CATALOG)):
            self.assertEqual(catalog.KIT_CATALOGS[manifest[1:]], own)
            data = json.dumps({"files": {own[0]: other[1:]}}).encode()
            key = (len(data), hashlib.sha256(data).hexdigest())
            with tempfile.TemporaryDirectory() as folder, patch.dict(catalog.KIT_CATALOGS, {key: own}):
                (Path(folder) / manifest[0]).write_bytes(data)
                with self.assertRaisesRegex(ValueError, "not the SIFAC catalog"):
                    catalog.Kit(folder)

    @unittest.skipUnless(os.environ.get("SIFAC_TEST_KIT"), "needs a local SIFAC_TEST_KIT")
    def test_every_correction_has_a_source_and_matches_its_output_size(self):
        kit = catalog.Kit(os.environ["SIFAC_TEST_KIT"])
        bank = kit.catalog
        self.assertEqual((len(bank.songs), len(bank.stages)), (65, 30))
        self.assertEqual(set(kit.index["timelines"]), set(bank.songs))
        self.assertEqual(set(kit.index["stages"]), set(bank.stages))
        kit.read(catalog.EFFECT)
        for code, unit in bank.units.items():
            with self.subTest(code=code):
                correction = kit.patch(code)
                source = "static/" + correction["source"]
                self.assertIn(source, unit["members"])
                self.assertIn(correction["pack"], bank.packs[code])
                ops = correction["ops"]
                self.assertEqual(sum(n for pos, n in ops if pos == -1), len(kit.difference(code)))
                self.assertEqual(sum(n for _, n in ops), correction["size"])
                self.assertTrue(all(n >= 0 and (pos == -1 or 0 <= pos <= bank.files[source][3] - n)
                                    for pos, n in ops))
