"""The caption fonts that are downloaded when they are picked (font_downloads.py)."""
import hashlib
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import tests._isolation  # Must precede application imports.
import requests

import app_local
import captions
import font_downloads


def answer(content):
    reply = MagicMock()
    reply.__enter__.return_value = reply
    reply.iter_content.side_effect = lambda size: iter([content[at:at + 4] for at in range(0, len(content), 4)])
    return reply


class FetchTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name) / 'Fonts'
        self.content = b'a small font'
        font = dict(label='Test', language='zh', url='https://example.org/Test.ttf', size=len(self.content), sha256=hashlib.sha256(self.content).hexdigest())
        changed = patch.dict(font_downloads.FONTS, {'Test': font})
        changed.start()
        self.addCleanup(changed.stop)

    def files(self):
        return sorted(path.name for path in self.folder.iterdir())

    def test_a_font_is_downloaded_once(self):
        with patch.object(requests, 'get', return_value=answer(self.content)) as get:
            self.assertEqual([font_downloads.fetch('Test', self.folder) for _ in range(2)], ['Test.ttf'] * 2)
        get.assert_called_once()
        self.assertEqual((self.files(), (self.folder / 'Test.ttf').read_bytes()), (['Test.ttf'], self.content))

    def test_another_file_or_no_internet_leaves_nothing_behind(self):
        for content in (b'another font', b'a small font that goes on'):
            with patch.object(requests, 'get', return_value=answer(content)), self.assertRaisesRegex(ValueError, 'not the right file'):
                font_downloads.fetch('Test', self.folder)
        with patch.object(requests, 'get', side_effect=requests.ConnectionError), self.assertRaisesRegex(ValueError, 'Check your internet'):
            font_downloads.fetch('Test', self.folder)
        self.assertEqual(self.files(), [])

    def test_a_download_that_was_cut_off_is_cleared_away(self):
        self.folder.mkdir()
        left, own = self.folder / f".{'a1' * 16}.part", self.folder / 'mine.part'
        for file in (left, own):
            file.write_bytes(b'half')
        with font_downloads._one_at_a_time:  # while a font is downloaded, its file stays
            font_downloads.clear_leftovers(self.folder)
        self.assertTrue(left.exists())
        with patch.object(captions, 'CUSTOM_FONT_DIR', self.folder), patch.dict(captions.CUSTOM_FONTS):
            captions.refresh_custom_fonts()
        self.assertEqual(self.files(), ['mine.part'])


class PickTests(unittest.TestCase):
    def setUp(self):
        self.client = app_local.app.test_client()
        self.client.get('/')
        with self.client.session_transaction() as session:
            self.headers = {'X-Media-Token': session['api_token']}

    def test_a_picked_font_joins_the_fonts(self):
        def bring(family, folder):
            Path(folder, 'LongCang-Regular.ttf').write_bytes(b'a font')
            return 'LongCang-Regular.ttf'
        with tempfile.TemporaryDirectory() as folder, patch.object(captions, 'CUSTOM_FONT_DIR', Path(folder)), \
                patch.object(captions.ImageFont, 'truetype', return_value=MagicMock(getname=lambda: ('Long Cang', 'Regular'))), \
                patch.dict(captions.CUSTOM_FONTS), patch.object(captions, 'FONTS', set(captions.FONTS)), \
                patch.object(font_downloads, 'fetch', side_effect=bring) as fetch:
            page = self.client.get('/captions').get_data(as_text=True)
            self.assertIn('<option value="Long Cang" data-made-for="zh" data-download="Long Cang" translate="no">Long Cang (5.2 MB)</option>', page)
            for _ in range(2):
                reply = self.client.post('/api/captions/fonts/download', json={'family': 'Long Cang'}, headers=self.headers)
                self.assertEqual(reply.get_json(), {'family': 'Long Cang', 'greek': False, 'url': '/api/captions/fonts/file/LongCang-Regular.ttf'})
            fetch.assert_called_once()
            self.assertIn('Long Cang', captions.FONTS)
            self.assertIn('data-made-for="zh" translate="no">Long Cang</option>', self.client.get('/captions').get_data(as_text=True))
            # Its file disappears: the font is offered again, and picking it brings it back.
            Path(folder, 'LongCang-Regular.ttf').unlink()
            self.client.post('/api/captions/fonts/download', json={'family': 'Long Cang'}, headers=self.headers)
            self.assertEqual(fetch.call_count, 2)
            Path(folder, 'LongCang-Regular.ttf').unlink()
            self.assertIn('data-download="Long Cang"', self.client.get('/captions').get_data(as_text=True))
        self.assertEqual(self.client.post('/api/captions/fonts/download', json={'family': '../x'}, headers=self.headers).status_code, 400)

    def test_a_project_is_saved_without_its_font(self):
        with patch.dict(captions.CUSTOM_FONTS, clear=True), patch.object(captions, 'FONTS', captions.FONTS - {'Long Cang', 'My Font (Bold)'}):
            for family in ('Long Cang', 'My Font (Bold)'):
                style = {'font': family, 'rows': {'translation': {'font': family}}}
                self.assertEqual(captions.validate_edit({'cues': [], 'style': style}, 5)['style']['font'], family)
            for wrong in ('a,b', '{x}', '', 'a\nb', 7.5):
                with self.assertRaisesRegex(ValueError, 'supported font'):
                    captions.validate_edit({'cues': [], 'style': {'font': wrong}}, 5)

    def test_the_list_is_whole_while_it_is_read_again(self):
        seen = []
        def slowly():
            seen.append(dict(captions.CUSTOM_FONTS))
            return {'Kept': 'kept.ttf', 'New': 'new.ttf'}
        with patch.dict(captions.CUSTOM_FONTS, {'Kept': 'kept.ttf', 'Gone': 'gone.ttf'}, clear=True), patch.object(captions, 'FONTS', set(captions.FONTS)), \
                patch.object(captions, '_fonts_in_folder', side_effect=slowly):
            captions.refresh_custom_fonts()
            self.assertEqual(seen, [{'Kept': 'kept.ttf', 'Gone': 'gone.ttf'}])
            self.assertEqual(captions.CUSTOM_FONTS, {'Kept': 'kept.ttf', 'New': 'new.ttf'})
            self.assertFalse(captions._fonts_changing.locked())

    def test_a_line_gets_a_font_with_its_letters(self):
        with patch.dict(captions.CUSTOM_FONTS, {'Long Cang': 'a.ttf', 'Reggae One': 'b.ttf'}), \
                patch.object(captions.lyric_layout, 'font_file', return_value=Path(__file__)):
            for text, font, expected in (('你问我爱你', 'Long Cang', 'Long Cang'), ('你问我爱你', 'Reggae One', captions.CHINESE_FONT),
                                         ('君を愛してる', 'Reggae One', 'Reggae One'), ('君を愛してる', 'Long Cang', 'Noto Sans KR'),
                                         ('사랑해', 'Long Cang', 'Long Cang'), ('Baby', 'Reggae One', 'Reggae One')):
                self.assertEqual(captions.line_font(text, font), expected, (text, font))

    def test_the_export_asks_for_a_weight_by_its_own_name(self):
        """The export engine finds a font by the family Windows knows, which has the weight in it."""
        def name(kind, text, language=0x409):
            return kind, language, text.encode('utf-16-be')
        def font(*names):
            strings, records = b'', b''
            for kind, language, text in names:
                records += struct.pack('>6H', 3, 1, language, kind, len(text), len(strings))
                strings += text
            return struct.pack('>4s4H', b'OTTO', 1, 0, 0, 0) + struct.pack('>4sIII', b'name', 0, 28, 0) \
                + struct.pack('>HHH', 0, len(names), 6 + len(records)) + records + strings
        with tempfile.TemporaryDirectory() as folder, patch.object(captions, 'CUSTOM_FONT_DIR', Path(folder)), \
                patch.dict(captions.CUSTOM_FONTS, {'Big Sans': 'black.otf', 'Plain': 'plain.otf', 'Broken': 'broken.otf'}):
            Path(folder, 'black.otf').write_bytes(font(name(1, 'Gros Black', 0x40c), name(1, 'Big Sans Black'), name(16, 'Big Sans')))
            Path(folder, 'plain.otf').write_bytes(font(name(1, 'Plain')))
            Path(folder, 'broken.otf').write_bytes(b'OTTO')
            self.assertEqual([captions.exported_name(family) for family in ('Big Sans', 'Plain', 'Broken', 'Roboto')],
                             ['Big Sans Black', 'Plain', 'Broken', 'Roboto'])


if __name__ == '__main__':
    unittest.main()
