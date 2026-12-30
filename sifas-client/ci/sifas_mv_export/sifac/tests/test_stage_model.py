"""The stage-model fields sifac_ios_cues.inc reads, against the pinned game image.

SIFAS_GAME_IPA=<the IPA named by ios/build/inputs.lock.json> runs it. The Japanese game: ios/build/region_pins.py --check.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import unittest
import zipfile

SIFAC = Path(__file__).resolve().parents[1]
BUILD = SIFAC.parents[2] / 'ios/build'
CHAIN = [('LLAS.Scene.Live.LiveDirector', 'asset', 'LLAS.DM.ValueObject.Live3DAssetVO'),
         ('LLAS.DM.ValueObject.Live3DAssetVO', '<MainStage>k__BackingField', 'LLAS.DM.ValueObject.LiveStage3DAssetVO'),
         ('LLAS.DM.ValueObject.LiveStage3DAssetVO', '<ModelAsset>k__BackingField', 'LLAS.DM.ValueObject.StageModelPathVO'),
         ('LLAS.DM.ValueObject.StageModelPathVO', '<Pavement>k__BackingField', 'System.String')]


@unittest.skipUnless(os.environ.get('SIFAS_GAME_IPA'), 'SIFAS_GAME_IPA is not set')
class StageModel(unittest.TestCase):
    def test_classes_and_offsets(self):
        sys.path.insert(0, str(BUILD))
        from generate_mv_static_bindings import Registry
        with zipfile.ZipFile(os.environ['SIFAS_GAME_IPA']) as archive:
            image = archive.read('Payload/global.app/global')
            metadata = archive.read('Payload/global.app/Data/Managed/Metadata/global-metadata.dat')
        pin = json.loads((BUILD / 'inputs.lock.json').read_text())['game']
        self.assertEqual(hashlib.sha256(image).hexdigest(), pin['main_sha256'])
        registry = Registry(image, metadata)
        source = (SIFAC / 'sifac_ios_cues.inc').read_text()
        pins = dict(re.findall(r'constexpr uintptr_t (\w+)=(0x[0-9a-f]+);', (BUILD.parent / 'native/SIFASMVRegionPins.h').read_text()))
        classes = {name: (variable, int(pins[address], 16)) for variable, name, address in
                   re.findall(r'constexpr StaticClass (\w+)\{"([^"]+)",(\w+),false\};', source)}
        self.assertEqual(set(classes), {owner for owner, _field, _type in CHAIN})
        for owner, name, kind in CHAIN:
            variable, address = classes[owner]
            row = registry.class_row(registry.by_name[owner])
            self.assertEqual((int(row['raw_type_va'], 16), row['value_size']), (address, None), owner)
            offset = registry.resolve_field(owner, name, kind)['offset']
            self.assertRegex(source, r'static_instance\(\w+,&%s\)\?load<void \*>\(\w+,0x%x\):nullptr' % (variable, offset))


if __name__ == '__main__':
    unittest.main()
