"""Many clips joined into one video: every clip shows the right pictures at the right time, and the sound is with them."""
import tests._isolation  # Must precede application imports.
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import imageio_ffmpeg
import numpy as np
from PIL import Image

import caption_layers
import composition_render
import creator_composition as comp

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
SIZE = (384, 216)
BEEP = 1000  # hertz; the beeping video beeps for the first tenth of every second


def own(start, duration, speed=1.0):
    return dict(asset='background', duration=duration, speed=speed, source_start=start, linked=True)


def picture(duration):
    return dict(asset='clip_red', duration=duration, speed=1.0, source_start=0.0)


# Lengths that do not fall on whole pictures, a picture in between, and pieces that jump back a little and a lot.
CLIPS = [own(20.0, 1.33), own(3.01, 0.77), own(18.5, 1.05), own(17.4, 0.92), picture(0.71), own(17.0, 1.47), own(2.2, 1.9, 2.0), own(24.13, 0.58),
         own(9.9, 0.97), own(8.8, 1.21), picture(1.03), own(8.75, 0.83), own(14.4, 1.31), own(14.0, 0.64), own(1.0, 1.17), own(12.0, 1.0)]


class ClipTimingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.temporary.name)
        # Every picture carries its own number, as twelve bars that are light or dark.
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', f"nullsrc=s={SIZE[0]}x{SIZE[1]}:r=30:d=27,format=gray,geq=lum='235*mod(floor(N/pow(2,floor(X/32))),2)',format=yuv420p",
                        '-f', 'lavfi', '-i', f"aevalsrc='0.5*sin(2*PI*{BEEP}*t)*lt(mod(t,1),0.1)':s=44100:d=27", '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '12', '-c:a', 'aac',
                        str(cls.folder / 'own.mp4')], check=True)
        Image.new('RGB', SIZE, 'red').save(cls.folder / 'red.png')
        cls.assets = {'audio': dict(file='own.mp4', kind='video', duration=27, has_audio=True), 'background': dict(file='own.mp4', kind='video', has_audio=True, length=27),
                      'clip_red': dict(file='red.png', kind='image')}

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def studio(self, clips, **settings):
        clean = comp.validate({'end': 27, 'loop': False, 'shape': 'landscape', **settings, 'sequence': clips}, max(27, settings.get('end', 0)))
        return comp.schema(self.assets, clean, {})

    def numbers(self, args, *rate):
        """The number that each finished picture carries, or None for the red picture."""
        raw = subprocess.run([FFMPEG, '-v', 'error', '-nostdin', *args, '-map', '[out]', *rate, '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], cwd=self.folder, capture_output=True)
        self.assertFalse(raw.returncode, raw.stderr[-500:])
        rows = np.frombuffer(raw.stdout, np.uint8).reshape(-1, SIZE[1], SIZE[0], 3)[:, SIZE[1] // 2, 16::32].astype(int)
        return [None if (row[:, 0] - row[:, 1]).min() > 100 else sum(2 ** bit for bit in range(12) if row[bit].mean() > 110) for row in rows]

    def whole(self, studio, fps=30, size=SIZE):
        args = comp.render_args(studio, self.folder, 'x.mp4', fps=fps, output_size=size)
        return [arg.replace('[mix]anull[aout]', '[mix]anullsink') for arg in args[:args.index('-map')]]  # only the picture is looked at

    def assert_in_place(self, found, studio, fps=30):
        """Every picture of every clip is the one its time asks for, to within a picture and a half of the file."""
        segments, length, _ = comp.timeline(studio['settings'], self.assets)
        self.assertLessEqual(abs(len(found) - round(length * fps)), 1, 'No picture is lost or added')
        for place, segment in enumerate(segments):
            for index in range(round(segment['start'] * fps) + 1, round((segment['start'] + segment['duration']) * fps) - 1):
                if segment['asset'] == 'clip_red':
                    self.assertIsNone(found[index], f'clip {place}, picture {index}')
                else:
                    wanted = (segment['source_start'] + (index / fps - segment['start']) * segment['speed']) * 30
                    self.assertIsNotNone(found[index], f'clip {place}, picture {index}')
                    self.assertLessEqual(abs(found[index] - wanted), 1.5 * segment['speed'] + 0.1, f'clip {place}, picture {index}: {found[index]} instead of {wanted:.1f}')

    def test_no_clip_loses_a_picture_and_none_shows_the_wrong_seconds(self):
        for fps in (30, 60):
            with self.subTest(fps=fps):
                studio = self.studio(CLIPS)
                self.assert_in_place(self.numbers(self.whole(studio, fps)), studio, fps)

    def test_clips_on_a_song_keep_their_time_too(self):
        clips = [{key: value for key, value in clip.items() if key != 'linked'} for clip in CLIPS]
        studio = self.studio(clips, end=round(sum(clip['duration'] for clip in clips), 3), rest='color')
        self.assertFalse(any('linked' in clip for clip in studio['settings']['sequence']))
        self.assert_in_place(self.numbers(self.whole(studio)), studio)

    def test_a_crossfade_ends_on_the_right_picture(self):
        studio = self.studio(CLIPS, sequence_transition='fade', sequence_transition_duration=0.2)
        found, segments = self.numbers(self.whole(studio)), comp.timeline(studio['settings'], self.assets)[0]
        self.assertLessEqual(abs(len(found) - round(sum(segment['duration'] for segment in segments) * 30)), 1)
        for segment in segments:
            index = round((segment['start'] + segment['duration']) * 30) - 3
            if segment['asset'] != 'clip_red':
                self.assertLessEqual(abs(found[index] - (segment['source_start'] + (index / 30 - segment['start']) * segment['speed']) * 30), 1.5 * segment['speed'])

    def test_picture_and_sound_are_together_at_the_end(self):
        studio = self.studio(CLIPS)
        found = self.numbers(self.whole(studio))
        args = composition_render.sound_args(studio, self.folder, '-')
        raw = subprocess.run([FFMPEG, '-v', 'error', '-nostdin', *args[:-1], '-f', 's16le', '-'], cwd=self.folder, capture_output=True, check=True).stdout
        sound = np.abs(np.frombuffer(raw, '<i2').astype(float))
        self.assertAlmostEqual(len(sound) / 16000, len(found) / 30, delta=0.05)
        # The last clip begins on a full second of the file: its first pictures carry 360 and its sound begins with a beep.
        start = comp.timeline(studio['settings'], self.assets)[0][-1]['start']
        beep = np.argmax(sound[int((start - 0.05) * 16000):] > 3000) / 16000 + start - 0.05
        shown = next(index for index in range(len(found) - 45, len(found)) if found[index] is not None and 360 <= found[index] <= 361) / 30
        self.assertAlmostEqual(beep, shown, delta=0.045)

    def test_a_check_shows_the_very_pictures_of_the_export(self):
        for settings, off in (({}, 0), (dict(sequence_transition='fade', sequence_transition_duration=0.2), 1)):  # a crossfade is placed by time, not by picture
            studio = self.studio(CLIPS, **settings)
            found = self.numbers(self.whole(studio))
            subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'anullsrc', '-t', '1', str(self.folder / 'quiet.wav')], check=True)
            for start in (0, 4.1, 9.333, 12.77):
                with self.subTest(start=start, **settings):
                    inputs, graph, _ = composition_render.check_args(studio, self.folder, 'quiet.wav', (start, start + 2.5), output_size=SIZE)
                    seen = self.numbers([*inputs.args, '-filter_complex', graph.replace('[out]', '[timed]') + ';[timed]setpts=PTS-STARTPTS[out]'], '-r', '30')
                    first = next(index for index in range(len(found)) if index / 30 >= start - 1e-6)
                    self.assertAlmostEqual(len(seen), 75, delta=1)
                    if not off:
                        self.assertEqual(seen, found[first:first + len(seen)])
                    wrong = [(one, other) for one, other in zip(seen, found[first:]) if None not in (one, other) and abs(one - other) > off * 2]
                    self.assertLessEqual(len(wrong), 7 * 3 * off, wrong)  # the pictures inside a crossfade carry two numbers at once

    def on_a_song(self, seconds, last=25.5, **settings):
        """Short clips from three places of the file, and one that runs over its end, over and over for as long as the song."""
        clips = [dict(asset='background', duration=long, speed=speed, source_start=begin) for begin, long, speed in ((9.0, 2.13, 1.0), (3.1, 1.7, 1.5), (10.5, 2.4, 1.0), (last, 2.2, 1.0))]
        return self.studio([*clips[:2], picture(0.71), *clips[2:]], end=seconds, loop=True, **settings)

    def test_clips_that_repeat_show_the_right_pictures_each_time(self):
        studio = self.on_a_song(27)
        found, segments = self.numbers(self.whole(studio)), comp.timeline(studio['settings'], self.assets)[0]
        self.assertEqual(len(found), 27 * 30)
        for segment in segments:
            for index in range(round(segment['start'] * 30) + 1, round((segment['start'] + segment['duration']) * 30) - 1):
                if segment['asset'] == 'clip_red':
                    self.assertIsNone(found[index])
                else:
                    wanted = (segment['source_start'] + (index / 30 - segment['start']) * segment['speed']) * 30
                    # A file starts again when its sound, which is a little longer than its picture, has ended.
                    apart = abs(found[index] - wanted) % (27 * 30)
                    self.assertLessEqual(min(apart, 27 * 30 - apart), 4 if wanted > 27 * 30 - 4 else 2.6, index)

    def test_parts_show_the_very_pictures_of_the_whole(self):
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'anullsrc', '-t', '1', str(self.folder / 'quiet.wav')], check=True)
        jumpy = self.studio([{key: value for key, value in clip.items() if key != 'linked'} for clip in CLIPS], end=16.98)
        for studio in (jumpy, self.on_a_song(24, 21.5, sequence_transition='fade', sequence_transition_duration=0.3)):
            with patch.object(composition_render, 'ROOM', SIZE[0] * SIZE[1] * 1.5 * 40):
                windows = composition_render.parts(studio, self.folder, SIZE)
            self.assertGreater(len(windows), 2)
            pictures = []
            for begin, end in windows:
                inputs, graph, _ = composition_render.check_args(studio, self.folder, 'quiet.wav', (begin, end), output_size=SIZE)
                pictures += self.numbers([*inputs.args, '-filter_complex', graph.replace('[out]', '[timed]') + ';[timed]setpts=PTS-STARTPTS[out]'], '-r', '30', '-frames:v', str(round((end - begin) * 30)))
            whole = self.numbers(self.whole(studio))
            self.assertEqual(len(pictures), len(whole))
            different = [(index, one, other) for index, (one, other) in enumerate(zip(pictures, whole)) if one != other]
            self.assertLessEqual(len(different), 4, different)  # of a faster clip now and then the picture beside it is taken
            self.assertTrue(all(None not in pair and abs(pair[0] - pair[1]) == 1 for _, *pair in different), different)

    def test_a_clip_that_starts_again_keeps_picture_and_sound_together_in_parts(self):
        # The sound of a file is hardly ever exactly as long as its picture, and FFmpeg starts it again when the longer one ends.
        for seconds in (1.6, 2.5):
            with self.subTest(sound=seconds):
                subprocess.run([FFMPEG, '-v', 'error', '-y', '-i', str(self.folder / 'own.mp4'), '-filter_complex', f'[0:v]trim=duration=2[v];[0:a]atrim=duration={seconds}[a]', '-map', '[v]', '-map', '[a]',
                                '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '12', '-c:a', 'aac', str(self.folder / 'short.mp4')], check=True)
                assets = {**self.assets, 'clip_short': dict(file='short.mp4', kind='video', has_audio=True, length=max(2, seconds))}
                clips = [dict(asset='clip_short', duration=9, speed=1.0, source_start=start) for start in (0, 0.5)]
                studio = comp.schema(assets, comp.validate({'end': 18, 'loop': True, 'shape': 'landscape', 'background_volume': 1, 'volume': 0, 'sequence': clips}, 27), {})
                args = composition_render.render_args(studio, self.folder, 'x.mp4', True, output_size=SIZE)
                whole = self.numbers([arg.replace('[mix]anull[aout]', '[mix]anullsink') for arg in args[:args.index('-map')]])
                parts = []
                for begin, end in ((0, 9), (9, 18)):
                    inputs, graph, _ = composition_render.check_args(studio, self.folder, 'own.mp4', (begin, end), output_size=SIZE, beside=True)
                    self.assertIn('[beside]', graph)
                    parts += self.numbers([*inputs.args, '-filter_complex', graph.replace('[out]', '[timed]').replace('anull[beside]', 'anullsink') + ';[timed]setpts=PTS-STARTPTS[out]'], '-r', '30', '-frames:v', '270')
                self.assertEqual(len(parts), len(whole))
                self.assertLessEqual(sum(one != other for one, other in zip(parts, whole)), 4)
                self.assertGreater(whole.count(whole[0]), 2, 'it did start again')
                sounds = []
                for made in (composition_render.sound_args(studio, self.folder, 'part.wav', True, window=(0, 18)), [*args[:-1], 'whole.mp4']):
                    subprocess.run([FFMPEG, '-v', 'error', '-nostdin', '-y', *made], cwd=self.folder, check=True)
                    raw = subprocess.run([FFMPEG, '-v', 'error', '-i', made[-1], '-f', 'f32le', '-ac', '1', '-ar', '8000', '-'], cwd=self.folder, capture_output=True, check=True).stdout
                    sounds.append(np.abs(np.frombuffer(raw, '<f4')[:140000]).reshape(-1, 400).max(axis=1) > 0.2)
                self.assertLessEqual(int((sounds[0] != sounds[1]).sum()), 6, 'the beeps are where they were')

    def test_things_on_top_and_the_person_are_the_same_in_every_part(self):
        Image.new('RGB', (200, 200), '#30a060').save(self.folder / 'top.jpg')
        for name, colours in (('colours.mp4', 'testsrc2=s=384x216:r=30:d=27,format=rgb24,scale=out_color_matrix=bt709,format=yuv420p,setparams=colorspace=unknown'), ('top.mp4', 'testsrc=s=384x216:r=25:d=27')):
            subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', colours, '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast', '-g', '30', name], cwd=self.folder, check=True)
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'anullsrc', '-t', '1', 'quiet.wav'], cwd=self.folder, check=True)
        media = {'m_jpg': dict(file='top.jpg', kind='image', name='Top', width=200, height=200), 'm_clip': dict(file='top.mp4', kind='video', name='Clip', width=384, height=216, duration=27.0)}
        layers = caption_layers.validate([dict(id='ly_moving01', kind='video', media='m_clip', start=0.4, duration=18.0, x=45, y=50, width=70, behind=True),
                                          dict(id='ly_picture1', kind='image', media='m_jpg', start=1.013, duration=9.0, x=80, y=50, width=20, behind=True),
                                          dict(id='ly_blended1', kind='image', media='m_jpg', start=2.2, duration=9.0, x=20, y=80, width=20, blend='multiply')], media, 24)
        # Half of the picture belongs to the person, as after a cut-out.
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', f"color=black:s={SIZE[0]}x{SIZE[1]}:r=30:d=27,drawbox=w=iw/2:color=white:t=fill", '-pix_fmt', 'yuv420p', 'mask.mp4'], cwd=self.folder, check=True)
        person = dict(entries={'colours.mp4': dict(kind='video', begin=0.0, length=27.0, mask='mask.mp4')}, subtitles=None)
        look = dict(output_size=SIZE, layers=layers, layer_media=media, matrix='bt709', person=person)
        studio = self.on_a_song(24, 21.5)
        studio = {**studio, 'assets': {**studio['assets'], 'background': dict(file='colours.mp4', kind='video', has_audio=False, length=27)}}

        def pictures(args, count):
            raw = subprocess.run([FFMPEG, '-v', 'error', '-nostdin', *args, '-map', '[out]', '-r', '30', '-frames:v', str(count), '-f', 'rawvideo', '-pix_fmt', 'yuv420p', '-'], cwd=self.folder, capture_output=True)
            self.assertFalse(raw.returncode, raw.stderr[-500:])
            return np.frombuffer(raw.stdout, np.uint8).reshape(-1, SIZE[0] * SIZE[1] * 3 // 2).astype(int)

        def whole(**changed):
            args = comp.render_args(studio, self.folder, 'x.mp4', **{**look, **changed})
            return pictures([arg.replace('[mix]anull[aout]', '[mix]anullsink') for arg in args[:args.index('-map')]], 24 * 30)
        full = whole()
        with patch.object(composition_render, 'ROOM', SIZE[0] * SIZE[1] * 1.5 * 70):
            windows = composition_render.parts(studio, self.folder, SIZE, person=True)
        self.assertGreater(len(windows), 2)
        parts = []
        for begin, end in windows:
            inputs, graph, _ = composition_render.check_args(studio, self.folder, 'quiet.wav', (begin, end), **look)
            parts.append(pictures([*inputs.args, '-filter_complex', graph.replace('[out]', '[timed]') + ';[timed]setpts=PTS-STARTPTS[out]'], round((end - begin) * 30)))
        apart = np.abs(np.concatenate(parts) - full).mean(axis=1)
        self.assertLess(apart.max(), 1, 'Nothing is missing, not even on the first picture of a part')
        # Where nothing lies on top any more, the picture has the colours it always had: a JPG and a cut-out person change none.
        bare = whole(layers=[], person=None)[20 * 30:]
        for changed in ({}, dict(person=None)):
            self.assertLess(np.abs(whole(**changed)[20 * 30:] - bare).mean(axis=1).max(), 2.5)

    def test_a_jpg_on_top_does_not_change_how_the_video_stores_its_colours(self):
        Image.new('RGB', (200, 200), '#30a060').save(self.folder / 'top.jpg')
        media = {'m_jpg': dict(file='top.jpg', kind='image', name='Top', width=200, height=200)}
        layers = caption_layers.validate([dict(id='ly_picture1', kind='image', media='m_jpg', start=0.2, duration=1.0, x=50, y=50, width=40)], media, 24)
        with patch('assets.hwaccel.get_video_encoder_args', return_value=['-c:v', 'libx264', '-preset', 'ultrafast']):
            args = comp.render_args(self.on_a_song(2), self.folder, 'jpg.mp4', output_size=SIZE, layers=layers, layer_media=media, matrix='bt709')
        subprocess.run([FFMPEG, '-v', 'error', '-nostdin', '-y', *args], cwd=self.folder, check=True)
        told = subprocess.run([FFMPEG, '-hide_banner', '-i', 'jpg.mp4'], cwd=self.folder, capture_output=True, text=True).stderr
        self.assertIn('yuv420p(tv', told)

    def test_a_long_song_takes_no_more_memory_than_its_clips(self):
        """The pictures of clips that come again must not wait in memory from the first time to the last: a song of 4 minutes took 19 GB."""
        def peak(seconds):
            args = self.whole(self.on_a_song(seconds), size=(576, 324))  # another size than the file, or all clips could share its pictures
            place = args.index('-filter_complex')
            (self.folder / 'long.graph').write_text(args[place + 1], encoding='utf-8')  # too long for a command
            args[place:place + 2] = ['-/filter_complex', 'long.graph']
            done = subprocess.run([FFMPEG, '-nostdin', '-hide_banner', '-benchmark', *args, '-map', '[out]', '-f', 'null', '-'], cwd=self.folder, capture_output=True, text=True)
            self.assertFalse(done.returncode, done.stderr[-500:])
            return int(re.search(r'maxrss=(\d+)', done.stderr)[1]) / 1024
        self.assets['audio']['duration'] = 240
        self.addCleanup(self.assets['audio'].update, duration=27)
        short, long = peak(24), peak(240)
        self.assertLess(long - short, 1000, 'MB more for ten times as many clips; it is about 500, and was 2100')


if __name__ == '__main__':
    unittest.main()
