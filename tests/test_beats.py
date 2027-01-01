"""The beats of a song: found in made-up click tracks, and laid out as a project plays the sound."""
import tests._isolation  # Must precede application imports.
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import wave

import numpy as np

import beats
import captions_live
import creator_composition


def clicks(tempo, seconds, noise=0.0, first=0.5):
    """A short hit on every beat, and when the beats are."""
    count = int(seconds * beats.RATE)
    values = np.random.default_rng(1).normal(0, noise, count).astype('f4') if noise else np.zeros(count, dtype='f4')
    times, moment = np.arange(first, seconds - 0.2, 60 / tempo), np.arange(1100) / beats.RATE
    hit = (0.8 * np.exp(-80 * moment) * np.sin(2 * np.pi * 900 * moment)).astype('f4')
    for time in times:
        at = round(time * beats.RATE)
        values[at:at + len(hit)] += hit
    return values, times


def write(path, values):
    with wave.open(str(path), 'wb') as sound:
        sound.setnchannels(1)
        sound.setsampwidth(2)
        sound.setframerate(beats.RATE)
        sound.writeframes((np.clip(values, -1, 1) * 32767).astype('<i2').tobytes())


class FinderTests(unittest.TestCase):
    def test_every_beat_of_a_click_track(self):
        for tempo in (70, 97.3, 120, 143):
            for noise in (0, 0.1):
                with self.subTest(tempo=tempo, noise=noise):
                    values, times = clicks(tempo, 40, noise)
                    found = np.array(beats.find(values))
                    self.assertAlmostEqual(len(found), len(times), delta=1)
                    self.assertLess(max(np.min(np.abs(found - time)) for time in times), 0.02)

    def test_under_loud_noise_nearly_every_beat(self):
        """The hits are hardly louder than the noise, as drums are in a loud mix."""
        values, times = clicks(120, 40, 0.3)
        found = np.array(beats.find(values))
        self.assertGreater(np.mean([np.min(np.abs(found - time)) < 0.04 for time in times]), 0.9)

    def test_no_beat_where_there_is_none(self):
        quiet, noise = np.zeros(20 * beats.RATE), np.random.default_rng(2).normal(0, 0.2, 60 * beats.RATE)
        for name, values in dict(silence=quiet, noise=noise, short=clicks(120, 2)[0], nothing=np.zeros(0)).items():
            self.assertEqual(beats.find(values), [], name)

    def test_silence_around_a_song_gets_no_beats(self):
        values, times = clicks(110, 20)
        quiet = np.zeros(6 * beats.RATE, dtype='f4')
        found = beats.find(np.concatenate([quiet, values, quiet]))
        self.assertAlmostEqual(found[0], 6 + times[0], delta=0.03)
        self.assertAlmostEqual(found[-1], 6 + times[-1], delta=0.03)


class ProjectTests(unittest.TestCase):
    def setUp(self):
        place = tempfile.TemporaryDirectory()
        self.addCleanup(place.cleanup)
        self.folder = Path(place.name)
        write(self.folder / 'song.wav', clicks(120, 20)[0])  # a beat every half second, from 0.5 on
        self.studio = dict(assets=dict(audio=dict(file='song.wav', kind='audio', duration=20, has_audio=True)),
                           settings={**creator_composition.DEFAULTS, 'start': 0, 'end': 20})

    def found(self, **settings):
        self.studio['settings'].update(settings)
        return captions_live.beats(self.studio, self.folder)

    def near(self, found, expected):
        self.assertEqual(len(found), len(expected), found)
        self.assertLess(max(abs(a - b) for a, b in zip(found, expected)), 0.03)

    def test_they_follow_where_the_sound_begins_and_ends(self):
        self.near(self.found(), np.arange(0.5, 19.8, 0.5))
        self.near(self.found(start=4.25, end=9, offset=1), np.arange(1.25, 5.7, 0.5))

    def test_they_follow_cuts_and_speeds(self):
        pieces = [dict(start=0, duration=2, source_start=3.25, speed=1.0), dict(start=2, duration=2, source_start=10.2, speed=2.0)]
        self.near(self.found(sound=pieces), [0.25, 0.75, 1.25, 1.75, 2.15, 2.4, 2.65, 2.9, 3.15, 3.4, 3.65, 3.9])

    def test_added_music_gives_the_beat_and_starts_over(self):
        write(self.folder / 'music.wav', clicks(100, 6.05, first=0.3)[0])  # every 0.6 seconds
        self.studio['assets']['music'] = dict(file='music.wav', kind='audio')
        once = np.arange(0.3, 5.9, 0.6)
        self.near(self.found(music_offset=1, music_loop=False), once + 1)
        again = np.concatenate([once - 0.5, once + 6.05 - 0.5, once + 2 * 6.05 - 0.5])
        self.near(self.found(music_offset=0, music_start=0.5, music_duration=14, music_loop=True), [time for time in again if 0 <= time < 14])
        self.near(self.found(music_volume=0), np.arange(0.5, 19.8, 0.5))

    def test_a_sound_that_is_not_heard_has_no_beats(self):
        self.assertEqual(self.found(volume=0), [])
        self.studio['assets']['audio']['has_audio'] = False
        self.assertEqual(self.found(volume=1), [])

    def test_worked_out_once_and_again_after_the_finder_changed(self):
        first, kept = self.found(), self.folder / 'beats_song.json'
        with patch('beats.find', side_effect=AssertionError('It was worked out again')):
            self.assertEqual(self.found(), first)
        for spoiled in ('', '[1]', json.dumps(dict(way=0, beats=[1]))):
            kept.write_text(spoiled, encoding='utf-8')
            self.assertEqual(self.found(), first)
        self.assertEqual([path.name for path in self.folder.glob('.working_*')], [])

    def test_a_file_that_is_no_sound_is_refused(self):
        (self.folder / 'song.wav').write_bytes(b'nothing')
        with self.assertRaisesRegex(ValueError, 'could not be read'):
            self.found()


if __name__ == '__main__':
    unittest.main()
