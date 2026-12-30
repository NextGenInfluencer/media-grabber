"""Subtitles that the creator uploaded with a YouTube video: which ones are kept, and how Captions Studio reads them."""
import tests._isolation  # Must precede application imports.
import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import app_local
import own_subtitles

VTT = b'''WEBVTT
Kind: captions
Language: en

NOTE made by hand

00:01.000 --> 00:03.500 align:start position:0%
<i>Hello</i> &amp;
welcome

00:00:03.000 --> 00:00:05.000
<c.yellow>Second</c> line

00:00:06.000 --> 00:00:06.050
too short

00:00:07.000 --> 00:01:30.000
The end\xe2\x80\x8b
'''


def track(ext='vtt', **more):
    return {'ext': ext, 'url': f'https://yt/{ext}', **more}


class ChoiceTests(unittest.TestCase):
    def test_only_the_creators_own_and_in_the_language_of_the_video(self):
        for subtitles, spoken, expected in (
                ({'el': [track()], 'en': [track()]}, 'el-GR', 'el'),
                ({'fr': [track()], 'en-nP7-2PuUl7o': [track()]}, None, 'en'),
                ({'ko': [track('json3'), track('srt')]}, 'en', 'ko'),
                ({'live_chat': [track('json')]}, 'en', None),
                ({'en': [track(protocol='m3u8_native')]}, 'en', None),
                ({}, 'en', None)):
            found = own_subtitles._track({'subtitles': subtitles, 'language': spoken, 'automatic_captions': {'en': [track()]}})
            self.assertEqual(found and found[0], expected, subtitles)


class FileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='mg-own-', dir=app_local.DEFAULT_SAVE_DIR))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.video = self.tmp / 'A [good] video_dQw4w9WgXcQ.mp4'
        self.video.write_bytes(b'x')
        self.info = {'subtitles': {'en': [track()]}}

    def test_kept_beside_the_video_and_found_again(self):
        self.assertIsNone(own_subtitles.of(self.video))
        file = own_subtitles.keep(self.info, self.video, lambda address: io.BytesIO(VTT))
        self.assertEqual(file.parent.name, 'Details')
        self.assertEqual(own_subtitles.of(self.video), (file, 'en'))
        self.assertEqual(own_subtitles.of(self.tmp / 'A [good] video (H.264)_dQw4w9WgXcQ.mp4'), (file, 'en'))
        self.assertIsNone(own_subtitles.of(self.tmp / 'Another_dQw4w9WgXcQ.mp4'))
        self.assertIsNone(own_subtitles.of(None))

    def test_a_refusal_never_fails_the_download(self):
        def refused(address):
            raise OSError('HTTP Error 429')
        with patch('builtins.print'):
            self.assertIsNone(own_subtitles.keep(self.info, self.video, refused))
        for answer in (b'<html>Sorry</html>', b'-->' * own_subtitles.LARGEST):
            self.assertIsNone(own_subtitles.keep(self.info, self.video, lambda address: io.BytesIO(answer)))
        self.assertIsNone(own_subtitles.keep({}, self.video, refused))

    def test_lines_are_plain_and_never_two_at_once(self):
        lines = own_subtitles.lines(VTT.decode(), 10)
        self.assertEqual([(line['start'], line['end'], line['text']) for line in lines],
                         [(1.0, 3.0, 'Hello & welcome'), (3.0, 5.0, 'Second line'), (7.0, 10, 'The end')])
        self.assertEqual(own_subtitles.lines('nothing timed', 10), [])

    def test_captions_studio_offers_them(self):
        client = app_local.app.test_client()
        client.get('/')
        own_subtitles.keep({'subtitles': {'el': [track()]}}, self.video, lambda address: io.BytesIO(VTT))
        folder = Path(app_local.DEFAULT_SAVE_DIR) / 'Caption Projects' / ('a' * 32)
        folder.mkdir(parents=True, exist_ok=True)
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        project = {'id': 'a' * 32, 'name': 'x', 'state': 'ready', 'status': '', 'revision': 0, 'cues': [], 'style': {}, 'duration': 9.0,
                   'width': 640, 'height': 360, 'source': 'original.mp4', 'exports': [], 'layers': [], 'layer_media': {}, 'timing': 'manual', 'origin_path': str(self.video)}

        def ask(**changes):
            (folder / 'project.json').write_text(json.dumps({**project, **changes}), encoding='utf-8')
            return client.get(f"/api/captions/{'a' * 32}/own-subtitles").get_json()
        answer = ask()
        self.assertEqual((answer['language'], answer['name'], len(answer['cues'])), ('el', 'Greek', 3))
        self.assertEqual(answer['cues'][-1]['end'], 9.0)
        self.assertIsNone(ask(origin_path='')['language'])
        self.assertIsNone(ask(state='busy')['language'])

    def test_a_youtube_download_keeps_them(self):
        info = {'_type': 'video', 'filepath': str(self.video), 'subtitles': {'en': [track()]}}
        for link, more, kept in (('https://www.youtube.com/watch?v=dQw4w9WgXcQ', {}, 1), ('https://vimeo.com/1', {}, 0)):
            with patch.object(app_local, 'YOUTUBE_PAUSE', (0, 0)), patch.object(app_local, '_youtube_ready_at', 0.0), \
                    patch.object(app_local.yt_dlp, 'YoutubeDL') as ydl, patch.object(own_subtitles, 'keep') as keep, \
                    patch.object(app_local, 'postprocess_download', return_value=(str(self.video), [])):
                ydl.return_value.__enter__.return_value.extract_info.return_value = {**info, 'webpage_url': link}
                ydl.return_value.__enter__.return_value.prepare_filename.return_value = str(self.tmp / 'none.mp4')
                ydl.return_value.__enter__.return_value.process_ie_result.return_value = info
                messages = list(app_local.download_messages({'url': link, 'processing_options': {}}))
            self.assertEqual(keep.call_count, kept, messages)


if __name__ == '__main__':
    unittest.main()
