"""Captions of Media Tools: what is said, a few words at a time, corrected by hand, in one of the ready looks."""
import tests._isolation  # Must precede application imports.
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import imageio_ffmpeg
import numpy as np
from PIL import Image

import app_local
import export_size
import media_captions
import media_tools

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
ROOT = Path(__file__).resolve().parents[1]
CASES = json.loads((ROOT / 'tests' / 'fixtures' / 'caption_chunks.json').read_text(encoding='utf-8'))


def said(start, end, text, words=None):
    words = text.split() if words is None else words
    step = (end - start) / max(1, len(words))
    return {'start': start, 'end': end, 'text': text, 'words': [{'start': start + step * n, 'end': start + step * (n + 1), 'word': f' {word}'} for n, word in enumerate(words)]}


HEARD = {'segments': [said(0.2, 2.2, 'Hello there my friends, welcome back'), said(2.5, 3.8, 'to the show')]}


class LineTests(unittest.TestCase):
    def listen(self, heard=HEARD):
        with tempfile.TemporaryDirectory() as folder, patch.object(media_captions.asr, 'transcribe', return_value=heard):
            sound = Path(folder) / 'a.wav'
            subprocess.run([FFMPEG, '-y', '-f', 'lavfi', '-i', 'sine', '-t', '1', str(sound)], check=True, capture_output=True)
            return media_captions.listen(str(sound), [], folder, lambda text: None)

    def test_a_few_words_at_a_time(self):
        shown = media_captions.short(self.listen())
        self.assertEqual([cue['text'] for cue in shown], ['Hello there my', 'friends, welcome', 'back', 'to the show'])
        for before, after in zip(shown, shown[1:]):
            self.assertLessEqual(before['end'], after['start'] + 1e-6)

    def test_the_page_does_the_same(self):
        for case in CASES:
            self.assertEqual([cue['text'] for cue in media_captions.short(case['lines'])], case['shown'])

    def test_corrected_words_keep_their_times(self):
        line = self.listen()[1]
        same = media_captions.timed({**line, 'text': 'to the snow'})
        self.assertEqual([word['start'] for word in same['words']], [word['start'] for word in line['words']])
        more = media_captions.timed({**line, 'text': 'to the very big show'})
        self.assertEqual((len(more['words']), more['words'][0]['start'], more['words'][-1]['end']), (5, 2.5, 3.8))

    def test_words_without_a_length(self):
        import captions

        def heard(start, end, *words):
            return {'start': start, 'end': end, 'text': ' '.join(word for word, _, _ in words), 'words': [{'word': word, 'start': a, 'end': b} for word, a, b in words]}
        many = [(f'w{number}', 2, 2) for number in range(9)]
        for name, segments in {
                'together at the end': [heard(0, 2, ('one', 0, 1), *many), heard(2, 3, ('next', 2, 3))],
                'together at the start': [heard(1, 3, *((word, 1, 1) for word, _, _ in many), ('last', 1, 3))],
                'at the same time after a sentence': [heard(0, 1, ('So.', .5, .5), ('Yes!', .5, .5), ('No?', .5, .5), ('Well', .5, 1))],
                'in a moment': [heard(5, 5.004, *many), heard(5.004, 6, ('next', 5.004, 6))]}.items():
            with self.subTest(name):
                lines = self.listen({'segments': segments})
                lines = media_captions.read(json.dumps(lines))  # as the page sends them back
                self.assertEqual(' '.join(line['text'] for line in lines), ' '.join(segment['text'] for segment in segments))
                cues = captions.validate_edit({'cues': media_captions.short(lines), 'style': {}}, 10)['cues']
                self.assertEqual(' '.join(cue['text'] for cue in cues), ' '.join(segment['text'] for segment in segments))

    def test_a_language_without_spaces(self):
        line = self.listen({'segments': [said(0, 4, 'これはとても長い日本語の文です', ['これは', 'とても', '長い', '日本語の', '文です'])]})
        shown = media_captions.short(line)
        self.assertEqual(''.join(cue['text'] for cue in shown), 'これはとても長い日本語の文です')
        self.assertTrue(all(len(cue['text']) <= 10 for cue in shown))

    def test_a_trim_keeps_what_is_still_heard(self):
        kept = media_captions.within(self.listen(), 1, 3)
        self.assertEqual([line['text'] for line in kept], ['my friends, welcome back', 'to the'])
        self.assertEqual((kept[0]['start'], kept[-1]['end']), (0, 2))
        self.assertEqual(media_captions.within(self.listen(), 10, None), [])

    def test_what_the_page_sends(self):
        lines = self.listen()
        self.assertEqual(media_captions.read(json.dumps(lines)), lines)
        self.assertEqual([line['text'] for line in media_captions.read(json.dumps([{**lines[0], 'text': '  '}, lines[1]]))], ['to the show'], 'an emptied line is left out')
        for wrong in ('{}', '[1]', 'x', '[{"start":3,"end":1,"text":"a"}]', '[{"start":"nan","end":1,"text":"a"}]'):
            with self.subTest(wrong), self.assertRaises(media_tools.ChoiceError):
                media_tools.read_choices({'captions': wrong})

    def test_nothing_said(self):
        with self.assertRaisesRegex(RuntimeError, 'Nobody speaks'):
            self.listen({'segments': []})


class ExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.folder = Path(temp.name)
        cls.video = cls.folder / 'dark.mp4'
        subprocess.run([FFMPEG, '-y', '-f', 'lavfi', '-i', 'color=#102030:s=360x640:r=25', '-f', 'lavfi', '-i', 'sine', '-t', '4', '-c:v', 'libx264',
                        '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(cls.video)], check=True, capture_output=True)

    def export(self, heard=HEARD, **form):
        work = Path(tempfile.mkdtemp(dir=self.folder))
        choices = media_tools.read_choices({'format': 'mp4', **form})
        with patch.object(media_captions.asr, 'transcribe', return_value=heard) as listening:
            saved = Path(media_tools.export_file(str(self.video), choices, str(self.folder), 'made', str(work)))
        return saved, listening.call_count

    def rows(self, path, seconds):
        """The rows of the picture that have something bright on them, in percent of the height, and the share of yellow."""
        still = path.with_suffix('.png')
        subprocess.run([FFMPEG, '-y', '-ss', str(seconds), '-i', str(path), '-frames:v', '1', str(still)], check=True, capture_output=True)
        with Image.open(still) as opened:
            picture = opened.convert('RGB')
        pixels = picture.load()
        bright = [y * 100 / picture.height for y in range(picture.height) if any(max(pixels[x, y]) > 170 for x in range(picture.width))]
        yellow = sum(pixels[x, y][0] > 200 and pixels[x, y][1] > 180 and pixels[x, y][2] < 125 for x in range(picture.width) for y in range(picture.height))
        return bright, yellow / picture.width / picture.height

    def test_every_look_is_drawn_where_it_was_chosen(self):
        for look in media_captions.LOOKS:
            with self.subTest(look):
                bright, yellow = self.rows(self.export(burn_subtitles='true', caption_look=look)[0], .7)
                self.assertAlmostEqual(max(bright), 76, delta=3)
                self.assertGreater(min(bright), 55)
                self.assertEqual(yellow > .002, look in {'hormozi_box', 'mrbeast_bold', 'bold_pop'})
        for place, wanted in (('top', 26), ('middle', 56)):
            bright, _ = self.rows(self.export(burn_subtitles='true', caption_place=place)[0], .7)
            self.assertAlmostEqual(max(bright), wanted, delta=3)
            self.assertGreater(min(bright), 5)
        self.assertEqual(self.rows(self.export(burn_subtitles='true')[0], 3.95)[0], [], 'nothing stays when nobody speaks')

    def test_a_long_word_is_not_cut_off(self):
        words = ['extraordinarily', 'ευχαριστούμε', 'ενδιαφέροντα', 'wahrscheinlich', 'Donaudampfschifffahrtsgesellschaft', 'so', 'unbelievable things']
        lines = [media_captions.timed({'start': n, 'end': n + 1, 'text': text, 'words': []}) for n, text in enumerate(words)]
        for look in media_captions.LOOKS:
            with self.subTest(look), tempfile.TemporaryDirectory() as folder:
                told = []
                shown = media_captions.drawn(lines, look, 'bottom', 540, 960, folder, told.append)
                self.assertEqual(told[-1], 'Preparing the captions... 100%')
                raw = subprocess.run([FFMPEG, '-v', 'error', '-f', 'lavfi', '-i', f'color=0x406040:s=540x960:r=25:d={len(words)}', '-vf', f'{shown},format=gray', '-f', 'rawvideo', '-'],
                                     cwd=folder, capture_output=True, check=True).stdout
                pictures = np.frombuffer(raw, np.uint8).reshape(-1, 960, 540).astype(int)
                changed = abs(pictures - pictures[0, 5, 5]) > 12
                self.assertTrue(changed.any(axis=(1, 2)).mean() > .9)
                self.assertFalse(changed[:, :, [0, 1, -2, -1]].any(), 'something touches the edge')

    def test_the_page_makes_long_words_as_small(self):
        fixtures = ROOT / 'tests' / 'fixtures'
        cases = json.loads((fixtures / 'caption_fit.json').read_text(encoding='utf-8'))
        parts = [round(media_captions.shrink(case['rows'], case['em'], media_captions.LOOKS[case['look']], case['width'], case['height']), 3) for case in cases]
        self.assertEqual(parts, json.loads((fixtures / 'caption_fit_parts.json').read_text(encoding='utf-8')))

    def test_checked_words_are_used_and_nobody_listens_again(self):
        line = {'start': 1.0, 'end': 2.0, 'text': 'Corrected words', 'words': []}
        saved, listened = self.export(burn_subtitles='true', export_subtitles='true', captions=json.dumps([line]), trimStart='0.5')
        self.assertEqual(listened, 0)
        text = saved.with_name(saved.stem + '_subtitles.srt').read_text(encoding='utf-8')
        self.assertIn('00:00:00,500 --> 00:00:01,500\nCorrected words', text)
        self.assertTrue(self.rows(saved, .8)[0])
        self.assertFalse(self.rows(saved, 2)[0])

    def test_a_plain_video_gets_room_for_the_letters(self):
        info = export_size.inspect(self.video)
        plain, written = (export_size.plan(info, 'mp4', 'none', captions=captions)['bytes'] for captions in (False, True))
        self.assertAlmostEqual((written - plain) * 8 / info['seconds'] / 1000, 360 * 640 * 25 * .03 / 1000, delta=1)

    def test_the_translation_is_written(self):
        from ai_core import translate
        answer = lambda lines, language, context: {line['id']: {'text': f"{language} {line['id']}"} for line in lines}
        with patch.object(translate, 'translate_lines', side_effect=answer) as translating:
            saved, _ = self.export(translate_lang='Greek')
            self.assertIn('Greek 1', saved.with_name(saved.stem + '_subtitles.srt').read_text(encoding='utf-8'))
            line = {'start': 0, 'end': 1, 'text': 'Γεια', 'words': []}
            translating.reset_mock()
            self.export(translate_lang='Greek', captions=json.dumps([line]), captions_language='Greek')
            translating.assert_not_called()

    def test_checking_the_words_through_the_page(self):
        client = app_local.app.test_client()
        client.get('/')
        with client.session_transaction() as session:
            headers = {'X-Media-Token': session['api_token']}

        def post(heard=HEARD, **form):
            with patch.object(media_captions.asr, 'transcribe', return_value=heard), patch('traceback.print_exc'):
                answer = client.post('/api/convert/captions', data=form, headers=headers, buffered=True)
            return [json.loads(line[6:]) for line in answer.data.decode().splitlines() if line.startswith('data: ')][-1] if answer.status_code == 200 else answer.get_json()
        with open(self.video, 'rb') as file:
            done = post(files=(file, 'a.mp4'), trimStart='1')
        self.assertEqual((done['done'], done['language'], done['lines'][0]['start']), (True, 'none', 1.2), 'the times are those of the whole file')
        with open(self.video, 'rb') as file:
            self.assertIn('Nobody speaks', post({'segments': []}, files=(file, 'a.mp4'))['error'])
        from ai_core import translate
        with patch.object(translate, 'translate_lines', return_value={'0': {'text': 'Γεια'}, '1': {'text': 'σου'}}):
            again = post(captions=json.dumps(done['lines']), translate_lang='Greek')
        self.assertEqual(([line['text'] for line in again['translated']], again['language'], again['lines']), (['Γεια', 'σου'], 'Greek', done['lines']))
        self.assertIn('No selected file', post()['error'])


if __name__ == '__main__':
    unittest.main()
