"""The caption fonts: each file answers to its own name, holds the letters it is offered for, and the
preview, the measuring code and the exported video all draw the same file."""
import tests._isolation  # Must precede application imports.
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from flask import Flask
import imageio_ffmpeg
from PIL import ImageFont

from assets import lyric_fonts, lyric_layout, lyric_tracks
import app_local
import captions
import captions_text_layer
from captions import (BUNDLED_FONTS, DEFAULT_STYLE, FONT_DIR, FONT_FILES, HELPER_FONTS, ass_text, font_scale,
                      layout_rows, register_captions, validate_edit)

ROOT = Path(__file__).resolve().parents[1]
GREEK_FONTS = ('TikTok Sans', 'Geom', 'Geologica', 'Commissioner', 'Moderustic', 'Sofia Sans Extra Condensed',
               'Playpen Sans', 'Comic Relief')
KOREAN_FONTS = ('Do Hyeon', 'Jua', 'Bagel Fat One')
GREEK_LETTERS = 'αβγδεζηθικλμνξοπρσςτυφχψωΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡΣΤΥΦΧΨΩάέήίόύώΆΈΉΊΌΎΏϊϋΐΰΪΫ'
SYSTEM_FONTS = ('Arial', 'Verdana', 'Georgia', 'Impact', 'Trebuchet MS')


def locate(name):
    return lyric_layout.font_file(name, FONT_FILES, captions.CUSTOM_FONT_DIR, captions.CUSTOM_FONTS)


def fonts_of(text, family, greek_match=False):
    return [run['font'] for run in lyric_fonts.runs(text, family, locate, greek_match) if run['text'].strip()]


class FontFileTests(unittest.TestCase):
    def test_every_font_ships_with_its_licence(self):
        for family, file_name in FONT_FILES.items():
            with self.subTest(family=family):
                self.assertTrue((FONT_DIR / file_name).is_file())
                self.assertGreater(font_scale(family), 0.9)
        for folder in ('tiktoksans', 'geom', 'geologica', 'commissioner', 'moderustic', 'sofiasansextracondensed',
                       'playpensans', 'comicrelief', 'dohyeon', 'jua', 'bagelfatone'):
            licence = (FONT_DIR / f'{folder}-OFL.txt').read_text(encoding='utf-8')
            self.assertIn('SIL Open Font License, Version 1.1', licence)
            self.assertNotIn('with Reserved Font Name', licence, 'A reserved name would forbid shipping a changed file under it')

    def test_each_file_answers_to_its_own_name_and_to_no_other(self):
        """The exported video finds a font by family name, and also by "family style" as a full name."""
        named = {family: ImageFont.truetype(str(FONT_DIR / file_name), 32).getname() for family, file_name in FONT_FILES.items()}
        for family, (found, style) in named.items():
            with self.subTest(family=family):
                self.assertEqual(found, family)
                others = {f'{other_family} {other_style}' for name, (other_family, other_style) in named.items() if name != family}
                self.assertNotIn(family, others, 'Another file would be drawn in place of this one')

    def test_a_new_font_is_one_fixed_weight(self):
        """A file with a weight axis is drawn at its default weight by the export, which is thin for some of these."""
        for family in (*GREEK_FONTS, *KOREAN_FONTS, *lyric_fonts.GREEK_PARTNERS.values()):
            with self.subTest(family=family), self.assertRaises(OSError):
                ImageFont.truetype(str(FONT_DIR / FONT_FILES[family]), 32).get_variation_axes()

    def test_the_font_menu_and_the_preview_know_every_font(self):
        html = (ROOT / 'templates' / 'captions.html').read_text(encoding='utf-8')
        menu = re.search(r'<select id="font">(.*?)</select>', html, re.S).group(1)
        offered = re.findall(r'<option>([^<]+)</option>', menu)
        self.assertEqual(sorted(offered), sorted([*BUNDLED_FONTS, *SYSTEM_FONTS]))
        self.assertEqual(len(offered), len(set(offered)))
        css = (ROOT / 'static' / 'captions.css').read_text(encoding='utf-8')
        faces = dict(re.findall(r'@font-face\{font-family:"?([^;"]+)"?;src:url\("fonts/([^"]+)"\)', css))
        for family, file_name in FONT_FILES.items():
            with self.subTest(family=family):
                self.assertEqual(faces.get(family, '').replace('%5B', '[').replace('%5D', ']'), file_name)

    def test_a_helper_font_is_drawn_from_the_app_and_never_offered(self):
        self.assertFalse(set(HELPER_FONTS) & set(BUNDLED_FONTS))
        self.assertEqual(locate('Black Han Sans'), FONT_DIR / 'BlackHanSans-Regular.ttf')
        self.assertEqual(fonts_of('안녕 hello', 'Impact'), ['Black Han Sans', 'Impact'])
        for family in HELPER_FONTS:
            with self.assertRaisesRegex(ValueError, 'supported font'):
                validate_edit({'cues': [], 'style': {**DEFAULT_STYLE, 'font': family}}, 5)


class LetterTests(unittest.TestCase):
    def has(self, family, character):
        path = FONT_DIR / FONT_FILES[family]
        return lyric_fonts._has_glyph(str(path), path.stat().st_mtime_ns, character)

    def test_greek_fonts_hold_every_greek_letter(self):
        for family in (*GREEK_FONTS, *lyric_fonts.GREEK_PARTNERS.values()):
            with self.subTest(family=family):
                self.assertEqual([c for c in GREEK_LETTERS if not self.has(family, c)], [])
        for family in GREEK_FONTS:
            with self.subTest(family=family):
                self.assertEqual(fonts_of('Dance with me · Χόρεψε μαζί μου; ΆΝΟΙΞΗ', family), [family])
                self.assertEqual(validate_edit({'cues': [], 'style': {**DEFAULT_STYLE, 'font': family}}, 5)['style']['font'], family)

    def test_korean_fonts_hold_the_common_blocks_and_borrow_the_rare_ones(self):
        common = [bytes([lead, trail]).decode('euc-kr') for lead in range(0xB0, 0xC9) for trail in range(0xA1, 0xFF)]
        self.assertEqual(len(common), 2350)
        for family in KOREAN_FONTS:
            with self.subTest(family=family):
                self.assertEqual([c for c in common if not self.has(family, c)], [])
                self.assertEqual(fonts_of('온 세상이 춤을 춰요 Dance', family), [family])
                self.assertEqual(fonts_of('춤 갂 춤', family), [family, 'Noto Sans KR', family])

    def test_the_greek_question_mark_is_drawn_as_its_twin(self):
        """Sofia Sans and Roboto hold the semicolon but not U+037E, which Unicode treats as the same sign."""
        self.assertFalse(self.has('Sofia Sans Extra Condensed', '\u037e'))
        runs = lyric_fonts.runs('Τι κάνεις\u037e Καλά\u0387', 'Sofia Sans Extra Condensed', locate)
        self.assertEqual(runs, [dict(font='Sofia Sans Extra Condensed', text='Τι κάνεις; Καλά\u00b7')])


class GreekPartnerTests(unittest.TestCase):
    def test_a_font_without_greek_gets_its_partner_only_when_the_project_asks(self):
        for family, partner in lyric_fonts.GREEK_PARTNERS.items():
            with self.subTest(family=family):
                self.assertEqual(fonts_of('Dance Χόρεψε tonight', family), [family, 'Roboto', family])
                self.assertEqual(fonts_of('Dance Χόρεψε tonight', family, True), [family, partner, family])
        self.assertEqual(fonts_of('Dance Χόρεψε', 'Roboto', True), ['Roboto'])
        self.assertEqual(lyric_fonts.fallback_fonts('Impact', True), ('Black Han Sans', 'Roboto', 'Noto Sans KR'))

    def test_a_partner_is_as_tall_as_its_font_and_shares_its_word_space(self):
        for family, partner in lyric_fonts.GREEK_PARTNERS.items():
            with self.subTest(family=family):
                english = ImageFont.truetype(str(FONT_DIR / FONT_FILES[family]), 1000)
                greek = ImageFont.truetype(str(FONT_DIR / FONT_FILES[partner]), 1000)
                english_top, greek_top = english.getbbox('H', anchor='ls')[1], greek.getbbox('Η', anchor='ls')[1]
                self.assertAlmostEqual(greek_top / english_top, 1, delta=.02)
                self.assertAlmostEqual(greek.getlength(' '), english.getlength(' '), delta=1.5)

    def test_the_preview_pairs_the_same_fonts(self):
        script = (ROOT / 'static' / 'captions.js').read_text(encoding='utf-8')
        pairs = re.search(r'const greekPartners=\{([^}]*)\};', script).group(1)
        self.assertEqual(dict(re.findall(r"(\w+):'([^']+)'", pairs)), lyric_fonts.GREEK_PARTNERS)
        self.assertNotIn('fontStack(s.font)', script, 'The font list needs the whole style to know about the partner')

    def test_layout_and_export_use_the_partner(self):
        cue = dict(start=0, end=1, text='Dance Χόρεψε', words=[])
        for match, greek in ((False, 'Roboto'), (True, 'Geom Light Greek')):
            with self.subTest(match=match):
                style = {**DEFAULT_STYLE, 'font': 'Montserrat', 'greek_match': match}
                rows = layout_rows(cue, {**style, 'layout_enabled': True}, 1080, 1920)
                self.assertEqual([run['font'] for run in rows[0]['runs']], ['Montserrat', greek])
                self.assertIn(r'{\fn' + greek, ass_text(dict(cues=[cue], width=1080, height=1920, style=style)))


class ExportWidthTests(unittest.TestCase):
    def test_exported_text_is_as_wide_as_the_measured_layout(self):
        cases = [(family, False) for family in (*GREEK_FONTS, *KOREAN_FONTS)] + [(family, True) for family in lyric_fonts.GREEK_PARTNERS]
        with tempfile.TemporaryDirectory() as directory:
            fonts = Path(directory, 'fonts')
            fonts.mkdir()
            for file_name in FONT_FILES.values():
                (fonts / file_name).write_bytes((FONT_DIR / file_name).read_bytes())
            for family, match in cases:
                text = '춤을 춰요 HOME' if family in KOREAN_FONTS else 'HOME Χόρεψε απόψε'
                with self.subTest(family=family):
                    style = {**DEFAULT_STYLE, 'font': family, 'greek_match': match, 'size': 8, 'layout_enabled': True,
                             'outline': 0, 'shadow': 0, 'position': 60}
                    cue = dict(start=0, end=1, text=text, words=[])
                    expected = layout_rows(cue, style, 1280, 720)[0]['width']
                    Path(directory, 'captions.ass').write_text(ass_text(dict(cues=[cue], width=1280, height=720, style=style)), encoding='utf-8')
                    pixels = subprocess.run(
                        [imageio_ffmpeg.get_ffmpeg_exe(), '-v', 'error', '-f', 'lavfi', '-i', 'color=black:size=1280x720:rate=1:duration=1',
                         '-vf', 'ass=captions.ass:fontsdir=fonts', '-frames:v', '1', '-pix_fmt', 'gray', '-f', 'rawvideo', '-'],
                        cwd=directory, capture_output=True, check=True, timeout=60).stdout
                    columns = [index % 1280 for index, value in enumerate(pixels) if value > 127]
                    self.assertAlmostEqual((max(columns) - min(columns)) / expected, 1, delta=.05)


class RowFontTests(unittest.TestCase):
    """The sing-along line and the translation can have fonts of their own."""
    CUE = dict(start=0, end=2, text='사랑해 baby', words=[dict(text='사랑해', start=0, end=1), dict(text='baby', start=1, end=2)],
               translations={'el': lyric_tracks.make_translation('Σ᾽ αγαπώ μωρό', '사랑해 baby')})

    def style(self, **changes):
        return {**DEFAULT_STYLE, 'font': 'Jua', 'romanize': True, 'track_mode': 'both', 'translation_language': 'el', **changes}

    def test_without_a_choice_every_line_has_the_font_of_the_lyrics(self):
        rows = layout_rows(self.CUE, self.style(), 1080, 1920)
        self.assertEqual([(row['track'], row['font']) for row in rows], [('original', 'Jua'), ('romanized', 'Jua'), ('translation', 'Jua')])

    def test_layout_and_export_use_the_chosen_fonts(self):
        style = self.style(rows={'romanized': {'font': 'Comic Relief'}, 'translation': {'font': 'Montserrat'}})
        plain, rows = layout_rows(self.CUE, self.style(), 1080, 1920), layout_rows(self.CUE, style, 1080, 1920)
        self.assertEqual([row['font'] for row in rows], ['Jua', 'Comic Relief', 'Montserrat'])
        self.assertNotEqual(plain[1]['width'], rows[1]['width'])
        self.assertIn('Geom Light Greek', [run['font'] for run in rows[2]['runs']], 'A font of its own brings its Greek partner')
        written = ass_text(dict(cues=[self.CUE], width=1080, height=1920, style=style))
        self.assertEqual(re.findall(r'^Style: Row\d+,([^,]+),', written, re.M), ['Jua', 'Comic Relief', 'Montserrat'])
        self.assertIn(r'{\fnGeom Light Greek', written)

    def test_one_line_can_differ_and_unknown_looks_are_refused(self):
        cue = {**self.CUE, 'style_override': {'rows': {'translation': {'font': 'Geom'}}}}
        saved = validate_edit({'cues': [cue], 'style': self.style(rows={'translation': {'font': 'Roboto', 'outline': 4}})}, 5)
        self.assertEqual(saved['cues'][0]['style_override'], {'rows': {'translation': {'font': 'Geom'}}})
        look = lyric_layout.row_style(lyric_layout.style_of(saved['style'], saved['cues'][0]), 'translation')
        self.assertEqual((look['font'], look['outline']), ('Geom', 4))
        for rows in ({'romanized': {'font': 'Black Han Sans'}}, {'romanized': {'font': 'Arial,99}'}}, {'romanized': {'track_mode': 'both'}}, {'translation': {'karaoke': True}}, {'other': {}}, [], {'romanized': {'size': 99}}):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                validate_edit({'cues': [], 'style': self.style(rows=rows)}, 5)

    def test_every_part_of_a_look_reaches_the_export(self):
        rows = {'romanized': {'size': 6, 'color': '#00ff00', 'outline': 0, 'background': True, 'background_color': '#112233', 'background_opacity': 100, 'karaoke': False},
                'translation': {'outline': 3, 'outline_color': '#ff0000', 'animation': 'fade', 'position': 20, 'horizontal': 50, 'alignment': 'center'}}
        style = {**self.style(rows=rows), 'karaoke': True, 'position': 80, 'outline': 1}
        rows_laid = layout_rows(self.CUE, style, 1080, 1920)
        self.assertEqual([round(row['y']) for row in rows_laid][2], 384)  # the translation has a place of its own,
        self.assertEqual(round(rows_laid[1]['y']), 1536)  # so the other two stand where the captions stand
        self.assertEqual(rows_laid[1]['size'], 6)
        written = ass_text(dict(cues=[self.CUE], width=1080, height=1920, style=style))
        first, second, third = [line.split(',') for line in written.splitlines() if line.startswith('Style: Row') and 'Glow' not in line]
        self.assertEqual([second[3].upper(), third[5]], ['&H0000FF00', '&H000000FF'])
        self.assertEqual([float(line[16]) for line in (first, second, third)], [1920 / 360, 0, 1920 / 120])
        self.assertIn('&H332211&', written)  # the box behind the sing-along line
        names = re.findall(r'^Style: (Row\d+),', written, re.M)
        spoken = [line for line in written.splitlines() if line.startswith('Dialogue: 0') and f',{names[1]},' in line]
        self.assertEqual(len(spoken), 1)  # its words do not light up
        self.assertIn(r'\alpha&HFF&', next(line for line in written.splitlines() if line.startswith('Dialogue: 0') and f',{names[2]},' in line))

    def test_the_preview_knows_the_same_rows(self):
        script = (ROOT / 'static' / 'captions.js').read_text(encoding='utf-8')
        self.assertEqual(set(re.findall(r"'(\w+)'", re.search(r'const ROW_LOOK=\[([^]]*)\]', script).group(1))), lyric_layout.ROW_KEYS)
        self.assertIn(f'ROMANIZED_SIZE={lyric_layout.ROMANIZED_SIZE}'.replace('=0.', '=.'), script)

    def test_a_row_without_a_look_of_its_own_follows_the_lyrics(self):
        style = {**self.style(), 'outline': 4, 'background': True, 'animation': 'pop', 'karaoke': True}
        self.assertEqual({**lyric_layout.row_style(style, 'romanized'), 'size': 5}, style)
        look = lyric_layout.row_style(style, 'translation')
        self.assertEqual((look['size'], look['color'], look['outline'], look['background'], look['animation'], look['karaoke']), (3.5, '#dddddd', 4, True, 'none', False))

    def test_the_list_suggests_the_greek_and_the_korean_fonts(self):
        page = (ROOT / 'templates' / 'captions.html').read_text(encoding='utf-8')
        for heading, fonts in (('Suggested for Greek', GREEK_FONTS), ('Suggested for Korean', ('Noto Sans KR', *KOREAN_FONTS))):
            group = re.search(rf'<optgroup label="{heading}">(.*?)</optgroup>', page).group(1)
            self.assertEqual(set(re.findall(r'<option>([^<]+)', group)), set(fonts))


class ProjectFlagTests(unittest.TestCase):
    """A project made before the Greek partners keeps Roboto for its Greek until its font is chosen again."""

    def setUp(self):
        artifacts = ROOT / 'audit_artifacts'
        artifacts.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=artifacts)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        source = self.root / 'source.mp4'
        subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-y', '-f', 'lavfi', '-i', 'color=blue:size=320x240:rate=10',
                        '-f', 'lavfi', '-i', 'sine=frequency=440', '-t', '1', '-c:v', 'libx264', '-c:a', 'aac', str(source)],
                       capture_output=True, check=True)
        for target, result in (('captions.asr.detect_language', 'en'), ('captions.asr.transcribe', {'segments': []})):
            patcher = patch(target, return_value=result)
            patcher.start()
            self.addCleanup(patcher.stop)
        app = Flask('caption_font_test')
        register_captions(app, self.root / 'library', lambda: None, lambda: None, lambda: None, lambda p: False)
        self.client = app.test_client()
        self.pid = self.client.post('/api/captions', data={'video': (io.BytesIO(source.read_bytes()), 'sample.mp4')}).json['id']

    def project(self):
        for _ in range(200):
            data = self.client.get('/api/captions/' + self.pid).json
            if data.get('state') != 'busy':
                return data
            time.sleep(.05)
        raise TimeoutError('Caption job timed out')

    def test_new_project_matches_greek_and_an_older_one_keeps_roboto(self):
        data = self.project()
        self.assertIs(data['style']['greek_match'], True)
        saved = self.client.put('/api/captions/' + self.pid, json={**data, 'style': {**data['style'], 'font': 'Montserrat'}}).json
        self.assertIs(saved['style']['greek_match'], True)

        location = self.root / 'library' / 'Caption Projects' / self.pid / 'project.json'
        older = json.loads(location.read_text(encoding='utf-8'))
        del older['style']['greek_match']
        location.write_text(json.dumps(older), encoding='utf-8')
        reopened = self.project()
        self.assertIs(reopened['style']['greek_match'], False)
        kept = self.client.put('/api/captions/' + self.pid, json=reopened).json
        self.assertIs(kept['style']['greek_match'], False)


class TextLayerFontTests(unittest.TestCase):
    """captions_text_layer.py: the ready titles in the languages of the app."""

    def test_wide_letters_are_measured_with_the_font_that_draws_them(self):
        for text in ('はじまり', '팔로우하고'):
            self.assertGreater(captions_text_layer._line_width(text, 'TikTok Sans'), len(text) * 0.85, text)

    def test_a_chinese_line_has_one_font(self):
        with patch.object(captions.lyric_layout, 'font_file', return_value=ROOT / 'app_local.py'):
            self.assertEqual(captions.line_font('你问我爱你有多深 baby', 'Geologica'), captions.CHINESE_FONT)
            for other in ('お気に入り', '사랑 愛', 'Dream on', 'Ονειρέψου', 'Мечтай'):
                self.assertEqual(captions.line_font(other, 'Geologica'), 'Geologica', other)
            self.assertEqual(captions.line_font('今夜', 'Geologica', kana=True), 'Geologica', 'a Japanese song')
            with patch.dict(captions.CUSTOM_FONTS, {'My own': 'own.ttf'}):
                self.assertEqual(captions.line_font('你的标题', 'My own'), 'My own')
        with patch.object(captions.lyric_layout, 'font_file', return_value=ROOT / 'no such font.ttc'):
            self.assertEqual(captions.line_font('你的标题', 'Geologica'), 'Geologica')

    @unittest.skipUnless((Path(captions.os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts' / 'msyh.ttc').is_file(), 'a font of Windows')
    def test_chinese_captions_are_exported_in_one_font(self):
        def script(texts, translation=None, **style):
            cues = [dict(id=f'c{number}', start=number * 2, end=number * 2 + 2, text=text, words=[], translations={} if translation is None else {
                'zh': dict(text=translation, source=lyric_tracks.source_hash(text), status='approved', locked=False, note='')}) for number, text in enumerate(texts)]
            return ass_text(dict(width=1280, height=720, duration=9, style={**DEFAULT_STYLE, 'font': 'Montserrat', **style}, studio={}, composition={}, peaks=[], cues=cues))
        plain = script(['你问我爱你有多深', 'Hello'])
        self.assertRegex(plain, r'Style: Row0,Microsoft YaHei,')
        self.assertNotIn('Noto Sans KR', plain)
        boxed = script(['你问我爱你有多深'], background=True)
        self.assertRegex(boxed, r'Style: Row0,Microsoft YaHei,')
        self.assertNotIn('Noto Sans KR', boxed)
        self.assertNotIn('YaHei', script(['君を愛してる', '今夜']))
        # The language of a translation is known, also under a Japanese line.
        both = script(['君を愛してる'], '我爱着你', layout_enabled=True, track_mode='both', translation_language='zh')
        self.assertRegex(both, r'Style: Row2,Microsoft YaHei,')
        self.assertGreater(font_scale(captions.CHINESE_FONT), 1.2)


class LongLineTests(unittest.TestCase):
    """The export engine breaks lines at spaces only, so a line that cannot be broken there gets its rows from the shared layout."""
    CHINESE, JAPANESE, MIXED = '你问我爱你有多深我爱你有几分你去想一想你去看一看，月亮代表我的心', '君を愛してるって言えなくてずっとひとりで泣いていた夜もあったけど', '我们一起唱 Baby baby 永远不要说再见 forever young 直到世界的尽头'

    def project(self, *texts, **style):
        cues = [dict(id=f'line-{number:04}', start=number * 2, end=number * 2 + 2, text=text, words=[]) for number, text in enumerate(texts)]
        return dict(width=1080, height=1920, duration=20, style={**DEFAULT_STYLE, **style}, studio={}, composition={}, peaks=[], cues=cues)

    def test_lines_without_spaces_are_broken_inside_the_box(self):
        for text in (self.CHINESE, self.JAPANESE, self.MIXED):
            with self.subTest(text=text):
                project = self.project(text)
                rows = layout_rows(project['cues'][0], project['style'], 1080, 1920)
                self.assertGreater(len(rows), 2)
                self.assertEqual(''.join(row['text'] for row in rows).replace(' ', ''), text.replace(' ', ''))
                self.assertLessEqual(max(row['width'] for row in rows), 1080 * .88)
                self.assertEqual({row['size'] for row in rows}, {DEFAULT_STYLE['size']}, 'broken, not made smaller')
                written = re.findall(r'^Dialogue: 0,.*?,Row\d+,.*}([^{}\n]+)', ass_text(project), re.M)
                self.assertEqual(''.join(written).replace(' ', '')[-6:], text.replace(' ', '')[-6:])

    def test_marks_and_words_stay_with_their_neighbours(self):
        self.assertEqual(lyric_layout.pieces('「你好，世界」 Baby你！ずっと'), ['「你', '好，', '世', '界」 ', 'Baby', '你！', 'ずっ', 'と'])
        for text in ('Say hello to me', '사랑해 너를 愛해', 'Πες μου γεια', 'Скажи мне привет'):
            self.assertEqual(lyric_layout.pieces(text), re.findall(r'\S+\s*', text))

    def test_a_timed_word_goes_on_in_the_next_row(self):
        cue = dict(id='line-0001', start=0, end=4, text=self.CHINESE + ' Baby', words=[dict(start=0, end=3, text=self.CHINESE), dict(start=3, end=4, text='Baby')])
        rows = layout_rows(cue, {**DEFAULT_STYLE, 'karaoke': True}, 1080, 1920)
        parts = [word for row in rows for word in row['words']]
        self.assertEqual(''.join(part['text'] for part in parts), self.CHINESE + 'Baby')
        self.assertEqual({(part['start'], part['end']) for part in parts[:-1]}, {(0, 3)})
        self.assertEqual(sum(len(row['word_boxes']) for row in rows), len(parts))
        self.assertIn(',Row2,', ass_text({**self.project(), 'cues': [cue], 'style': {**DEFAULT_STYLE, 'karaoke': True, 'word_box': True}}))

    def test_other_lines_are_written_as_before(self):
        plain = self.project('I will always love you until the end of time', 'Θα σ’ αγαπώ για πάντα', '너를 사랑해 영원히 함께할 거야', 'Я буду любить тебя всегда', karaoke=True, animation='pop')
        self.assertEqual(ass_text(plain), captions._legacy_ass_text({'kana': False, **plain}))
        mixed = self.project('I will always love you until the end of time', self.CHINESE)
        alone = self.project('I will always love you until the end of time')
        self.assertIn(re.search(r'^Dialogue: 0,.*$', ass_text(alone), re.M).group(), ass_text(mixed))

    def test_a_word_wider_than_the_picture_is_made_to_fit(self):
        word = 'Donaudampfschifffahrtsgesellschaft'
        script = ass_text(self.project('Die ' + word, 'Sonnenuntergang'))
        self.assertRegex(script, r'(?m)^Dialogue: 0,.*,Row\d+,.*' + word)
        self.assertRegex(script, r'(?m)^Dialogue: 0,.*,Default,.*Sonnenuntergang')

    def test_lines_are_balanced_as_in_the_preview(self):
        for example in json.loads((ROOT / 'tests' / 'fixtures' / 'line_breaks.json').read_text(encoding='utf-8')):
            lines = lyric_layout.balanced(example['text'], example['widest'], lambda end: end, lambda word: (.1, .1)).split('\n')
            self.assertEqual(lines, example['lines'])

    def test_words_stay_in_their_line_while_they_move(self):
        text = 'I will always love you until the very end of time and beyond'
        words = [dict(start=number * .1, end=number * .1 + .1, text=word) for number, word in enumerate(text.split())]
        for look in ({'word_pop': True}, {'animation': 'pop'}, {'animation': 'zoom_in'}, {'animation': 'bounce'}):
            with self.subTest(look=look):
                project = self.project(text, **look)
                project['cues'][0]['words'] = words
                events = re.findall(r'^Dialogue: 0,.*?,,0,0,0,,(.*)$', ass_text(project), re.M)
                shown = {re.sub(r'\{[^}]*\}', '', event) for event in events}
                self.assertEqual((len(shown), next(iter(shown)).count(r'\N')), (1, 2))
                self.assertTrue(all(r'\q2' in event for event in events))
        typed = re.findall(r'^Dialogue: 0,.*}(.*)$', ass_text(self.project(text, animation='typewriter')), re.M)
        self.assertTrue(all(typed[-1].startswith(step.removesuffix('\\')) for step in typed))

    def test_every_line_that_can_break_is_broken_here_as_in_the_preview(self):
        text = 'I will always love you until the very end of time and beyond'
        event = re.search(r'^Dialogue: 0,.*$', ass_text(self.project(text)), re.M).group()
        self.assertIn(r'\q2', event)
        self.assertEqual(event.count(r'\N'), 2)
        self.assertNotIn(r'\q2', ass_text(self.project('Love')))
        self.assertNotIn(r'\q2', ass_text({**self.project(text), 'own_lines': True}))

    def test_a_font_without_all_greek_letters_is_named_as_such(self):
        with tempfile.TemporaryDirectory(dir=tests._isolation.DATA_ROOT) as folder, patch.object(captions, 'CUSTOM_FONT_DIR', Path(folder)):
            for name, family, greek in (('a.ttf', 'Lobster', False), ('b.ttf', 'Roboto', True)):
                shutil.copy2(ROOT / 'static' / 'fonts' / captions.FONT_FILES[family], Path(folder) / name)
                self.assertEqual(captions.own_font('My font', name), dict(family='My font', url='/api/captions/fonts/file/' + name, greek=greek))

    def test_a_line_with_a_break_of_its_own_is_broken_as_in_the_preview(self):
        text = 'Night\ntonight know extraordinary remember calling were summer summer everything'
        events = [event for event in ass_text(self.project(text)).splitlines() if event.startswith('Dialogue:')]
        self.assertTrue(events and all(r'\q2' in event for event in events))
        self.assertGreater(events[0].count(r'\N'), 1, 'the long part is broken too')

    def test_the_preview_hears_how_high_each_font_is(self):
        client = app_local.app.test_client()
        client.get('/')
        with client.session_transaction() as session:
            headers = {'X-Media-Token': session['api_token']}
        ask = dict(font='Montserrat', greek_match=True, text='aaά 가я')
        found = client.post('/api/captions/fonts/lines', json=ask, headers=headers).get_json()
        self.assertEqual(found['letters'], {'a': 'Montserrat', 'ά': 'Geom Light Greek', '가': 'Noto Sans KR', 'я': 'Montserrat'})
        for family, (above, below) in found['heights'].items():
            self.assertAlmostEqual(above + below, font_scale(family), msg=family)
        self.assertEqual(set(found['heights']), {*found['letters'].values()})
        # A caption of one line stands where it stood, whichever way it is worked out.
        drop = captions.letters_drop('a', {'font': 'Montserrat', 'greek_match': True}, locate, 1.15)
        self.assertAlmostEqual(found['heights']['Montserrat'][1] - drop, 1.15 / 2 + found['middle'])
        for wrong in ({**ask, 'font': 'No such font'}, {**ask, 'text': None}, {}):
            self.assertEqual(client.post('/api/captions/fonts/lines', json=wrong, headers=headers).status_code, 400)

    def test_the_preview_is_told_where_the_export_breaks(self):
        client = app_local.app.test_client()
        client.get('/')
        with client.session_transaction() as session:
            headers = {'X-Media-Token': session['api_token']}
        texts = ['I will always love you until the very end of time and beyond', 'NAME NOBODY US UNBELIEVABLE ABOUT THROUGH', 'Night\ntonight know extraordinary remember calling were summer', 'Two words']
        ask = dict(texts=texts, font='Montserrat', size=5, greek_match=True, width=1080, height=1920)
        for by_word in (False, True):
            told = client.post('/api/captions/fonts/breaks', json={**ask, 'by_word': by_word}, headers=headers).get_json()['texts']
            project = self.project(*texts, font='Montserrat', size=5, greek_match=True, karaoke=by_word)
            for cue in project['cues']:
                words = cue['text'].split()
                step = (cue['end'] - cue['start']) / len(words)
                cue['words'] = [dict(start=cue['start'] + number * step, end=cue['start'] + (number + 1) * step, text=word) for number, word in enumerate(words)] if by_word else []
            shown = list(dict.fromkeys(re.sub(r'\{[^}]*\}', '', event) for event in re.findall(r'^Dialogue: 0,.*?,,0,0,0,,(.*)$', ass_text(project), re.M)))
            self.assertEqual(shown, [text.replace('\n', r'\N') for text in told])
        for wrong in ({**ask, 'font': 'No such font'}, {**ask, 'texts': 'one'}, {**ask, 'size': 0}):
            self.assertEqual(client.post('/api/captions/fonts/breaks', json=wrong, headers=headers).status_code, 400)

    def test_behind_and_in_front_get_their_own_lines(self):
        project = self.project('Hello', self.CHINESE, behind=True)
        front, behind = (ass_text(project, part=part) for part in ('front', 'behind'))
        self.assertNotIn('Dialogue: 0', front)
        self.assertTrue('Hello' in behind and 'Row0' in behind)

    def test_a_text_layer_keeps_the_lines_of_its_writer(self):
        self.assertNotIn('Row0', ass_text({**self.project(self.CHINESE), 'own_lines': True}))


if __name__ == '__main__':
    unittest.main()
