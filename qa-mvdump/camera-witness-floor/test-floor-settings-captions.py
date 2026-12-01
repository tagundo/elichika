"""Deterministic synthetic constraints for the exact original caption fallback."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(sys.argv.pop(1)).resolve()))
import floor_settings_captions as floor


def line(crop, text):
    x, y, _, _ = crop
    words = []
    for letter in text.split():
        width = 4 * len(letter)
        words.append({'text': letter, 'confidence': 95.0, 'bounds': [x, y+2, x+width, y+13]})
        x += width + 2
    return words


class CaptionRecovery(unittest.TestCase):
    def setUp(self):
        image = BytesIO()
        Image.new('RGB', floor.SIZE).save(image, format='PNG')
        self.png = image.getvalue()
        self.metadata = {'screenshot_sha256': sha256(self.png).hexdigest(), 'surface': floor.SURFACE,
                         'words': [], 'button_words': []}

    def _recognized_anchors(self, top):
        self.metadata['words'] = (line((193, top - 2, 420, top + 15), 'Full Download') +
                                  line(floor.CANCEL, 'Cancel'))
        self.metadata['button_words'] = line(floor.OK, 'OK')

    def test_relative_light_uses_two_ocr_reads_and_stock_action(self):
        for top in (606, 616, 642):
            with self.subTest(top=top):
                self._recognized_anchors(top)
                reads = []
                def ocr(image, *, crop, scale, psm, mode):
                    reads.append((crop, scale))
                    self.assertEqual((psm, mode), (7, 'normal'))
                    if crop == floor.HEADER:
                        return line(crop, 'Data Download Settings'), {}
                    self.assertEqual(crop, (182, top + 90, 430, top + 121))
                    return line((193, top + 96, 430, top + 122), 'Light Download (10073.62 MB)'), {}

                with patch.object(floor, 'analyze', return_value={
                        'state': 'settings-full-selected', 'action': {'kind': 'choose-light'}, 'observations': {}}) as analyzer:
                    recovered = floor.recover_caption_context(self.png, self.metadata, ocr, lambda _: [floor.PINK_OK])
                self.assertTrue(recovered['observations']['floor_relative_light_recovery'])
                self.assertTrue(recovered['observations']['floor_exact_caption_recovery'])
                self.assertEqual([scale for _, scale in reads], [4, 6])
                self.assertEqual([word['text'] for word in analyzer.call_args.args[1]['button_words']], ['OK'])
                self.assertNotIn('Light', [word['text'] for word in self.metadata['words']])

    def test_relative_light_bounded_alternate_and_explicit_vetoes(self):
        self._recognized_anchors(616)
        lines = {6: '', 4: 'Light Download (10073.62 MB)'}
        relative = (182, 706, 430, 737)
        reads, legacy_reads = [], []
        def ocr(image, *, crop, scale, **_options):
            if crop == floor.HEADER:
                return line(crop, 'Data Download Settings'), {}
            if crop == relative:
                reads.append(scale)
                return line((193, 712, 430, 740), lines.get(scale, '')), {}
            legacy_reads.append(crop)
            return [], {}

        with patch.object(floor, 'analyze', return_value={
                'state': 'settings-radio-clipped', 'action': {'kind': 'scroll-download'}, 'observations': {}}) as analyzer:
            recovery = floor.recover_caption_context(self.png, self.metadata, ocr, lambda _: [floor.PINK_OK])
            self.assertTrue(recovery['observations']['floor_relative_light_recovery'])
            self.assertEqual(reads, [6, 4])
            analyzer.reset_mock()
            lines[6] = 'Light Download (Auto-delete mode)'
            reads.clear()
            self.assertIsNone(floor.recover_caption_context(self.png, self.metadata, ocr, lambda _: [floor.PINK_OK]))
            self.assertEqual(reads, [6])
            self.assertEqual(legacy_reads, [])
            analyzer.assert_not_called()
            lines[6] = 'Light Download (١٢٣ MB)'
            lines[4] = 'Light Download (missing MB)'
            reads.clear()
            self.assertIsNone(floor.recover_caption_context(self.png, self.metadata, ocr, lambda _: [floor.PINK_OK]))
            self.assertEqual(reads, [6, 4])
            analyzer.assert_not_called()

    def test_single_layout_and_original_analyzer(self):
        for layout in floor.ROWS:
            with self.subTest(layout=layout):
                readings = {floor.HEADER: 'Data Download Settings', floor.CANCEL: 'Cancel', floor.OK: 'OK',
                            layout[0]: 'Full Download (21819.24 MB)', layout[1]: 'Light Download (10073.62 MB)'}
                def ocr(image, *, crop, scale, psm, mode):
                    self.assertEqual(image.size, floor.SIZE)
                    self.assertEqual((scale, psm, mode), (4, 7, 'pink' if crop == floor.OK else 'normal'))
                    return line(crop, readings.get(crop, '')), {}

                with patch.object(floor,'analyze',return_value={'state':'settings-full-selected','action':{'kind':'choose-light'},
                                                               'observations':{}}) as analyze:
                    recovered = floor.recover_caption_context(self.png, self.metadata, ocr, lambda _: [floor.PINK_OK])
                    self.assertTrue(recovered['observations']['floor_exact_caption_recovery'])
                    new_metadata = analyze.call_args.args[1]
                    self.assertEqual(analyze.call_args.args[2], 'settings')
                    self.assertEqual(new_metadata['button_words'][0]['text'], 'OK')
                    detected = [row['text'] for row in new_metadata['words']]
                    self.assertIn('Light', detected)
                    self.assertIn('Cancel', detected)
                    self.assertEqual(self.metadata['words'], [])

    def test_ambiguous_layout_wrong_title_and_bad_identity(self):
        row_values = dict(zip([item for pair in floor.ROWS for item in pair],
                              ('Full Download (123 MB)', 'Light Download (45 MB)')*2))
        values = {floor.HEADER:'Data Download Settings', floor.CANCEL:'Cancel', floor.OK:'OK', **row_values}
        def ocr(image, *, crop, **_options):
            return line(crop, values.get(crop, '')), {}

        with patch.object(floor,'analyze') as analyze:
            self.assertIsNone(floor.recover_caption_context(self.png,self.metadata,ocr,lambda _: [floor.PINK_OK]))
            values.pop(floor.ROWS[0][0])
            values[floor.HEADER] = 'Other Download Settings'
            self.assertIsNone(floor.recover_caption_context(self.png,self.metadata,ocr,lambda _: [floor.PINK_OK]))
            values[floor.HEADER] = 'Data Download Settings'
            self.assertIsNone(floor.recover_caption_context(self.png,self.metadata,ocr,lambda _: [floor.PINK_OK, floor.PINK_OK]))
            self.assertIsNone(floor.recover_caption_context(self.png,{**self.metadata, 'screenshot_sha256':'0'*64},ocr,lambda _: [floor.PINK_OK]))
            analyze.assert_not_called()


if __name__ == '__main__':
    unittest.main()
