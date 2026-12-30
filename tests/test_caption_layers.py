import tests._isolation  # Must precede application imports.
import json
from pathlib import Path
import unittest

import caption_layers as layers

EXAMPLES = json.loads((Path(__file__).resolve().parent / 'fixtures' / 'layer_examples.json').read_text(encoding='utf-8'))
PICTURE = dict(file='layer_a.png', kind='image', name='logo.png', width=400, height=200)
CLIP = dict(file='layer_b.mp4', kind='video', name='clip.mp4', width=1920, height=1080, duration=10.0, has_audio=True,
            preview='layerview_b.mp4')
MEDIA = {'m_picture': PICTURE, 'm_clip': CLIP}


def full(values, media=None):
    """An example layer with every value it left out, the way the page and the server fill them in."""
    return {**layers.defaults(), 'kind': (media or {}).get('kind', 'image'), 'media': 'file', **values}


def sent(**values):
    """A layer as the page sends it when it saves."""
    return {'id': 'ly_abc123', 'kind': 'image', 'media': 'm_picture', **values}


class SharedExampleTests(unittest.TestCase):
    """The same list that tests/test_caption_layers.js checks the preview against."""

    def test_the_rules_are_the_ones_the_page_uses(self):
        self.assertEqual({key: list(value) for key, value in layers.NUMBERS.items()}, EXAMPLES['limits'])
        self.assertEqual(layers.SWITCHES, EXAMPLES['switches'])
        self.assertEqual({key: [list(allowed), missing] for key, (allowed, missing) in layers.CHOICES.items()}, EXAMPLES['choices'])
        self.assertEqual(layers.COLOURS, EXAMPLES['colours'])
        self.assertEqual(dict(soft=layers.SHADOW_SOFT, fall=layers.SHADOW_FALL, darkest=layers.SHADOW_DARKEST), EXAMPLES['shadow'])
        self.assertEqual(layers.BLUR_STRONGEST, EXAMPLES['blur_strongest'])
        self.assertEqual(layers.MOST_POINTS, EXAMPLES['most_points'])
        self.assertEqual(layers.MAX_LAYERS, EXAMPLES['most_layers'])
        self.assertEqual(layers.MAX_VIDEOS_AT_ONCE, EXAMPLES['most_videos_at_once'])
        self.assertEqual(layers.MIN_SECONDS, EXAMPLES['shortest'])

    def test_where_a_layer_sits(self):
        for example in EXAMPLES['boxes']:
            with self.subTest(example['name']):
                layer = full(example['layer'])
                box = layers.box(layer, layers.file_of(layer, {'file': example['media']}, *example['frame']), *example['frame'])
                for side, expected in example['box'].items():
                    self.assertAlmostEqual(getattr(box, side), expected, places=6)
                for side, expected in example.get('turned', example['box']).items():
                    self.assertAlmostEqual(getattr(layers.turned(box, full(example['layer'])['rotation']), side), expected, places=6)

    def test_what_a_layer_shows_at_one_moment(self):
        for example in EXAMPLES['moments']:
            with self.subTest(example['name']):
                layer = full(example['layer'])
                self.assertEqual(layers.visible(layer, example['time']), example['visible'])
                if 'opacity' in example:
                    self.assertAlmostEqual(layers.opacity(layer, example['time']), example['opacity'], places=6)
                if 'media_time' in example:
                    self.assertAlmostEqual(layers.media_time(layer, example['media'], example['time']), example['media_time'], places=6)

    def test_where_a_moving_layer_is(self):
        for example in EXAMPLES['poses']:
            with self.subTest(example['name']):
                pose = layers.pose(full(example['layer']), dict(kind='image', width=200, height=100), 1000, 2000, example['time'])
                for key, value in example['pose'].items():
                    self.assertAlmostEqual(pose[key], value, places=5)

    def test_how_a_key_colour_is_taken_away(self):
        for example in EXAMPLES['keys']:
            with self.subTest(example['name']):
                self.assertEqual(layers.key_of(full(example['layer'])), example['key'])

    def test_how_round_a_corner_is_and_where_a_shadow_falls(self):
        for example in EXAMPLES['corners']:
            with self.subTest(example['name']):
                self.assertAlmostEqual(layers.corner(full(example['layer']), layers.Box(0, 0, **example['box'])), example['corner'])
        for example in EXAMPLES['falls']:
            with self.subTest(example['name']):
                for found, side in zip(layers.shadow_fall(full(example['layer']), example['width']), 'xy'):
                    self.assertAlmostEqual(found, example[side])

    def test_how_loud_a_layer_is_at_one_moment(self):
        for example in EXAMPLES['sounds']:
            with self.subTest(example['name']):
                self.assertAlmostEqual(layers.loudness(full(example['layer']), example['media'], example['time']), example['loud'], places=6)

    def test_a_layer_is_kept_inside_the_video_and_its_clip(self):
        for example in EXAMPLES['fitted']:
            with self.subTest(example['name']):
                layer = layers.fit_time(full(example['layer']), example['media'], example['duration'])
                self.assertEqual({key: layer[key] for key in example['fits']}, example['fits'])

    def test_how_many_videos_play_at_once(self):
        for example in EXAMPLES['at_once']:
            with self.subTest(example['name']):
                self.assertEqual(layers.most_videos_at_once([full(layer) for layer in example['layers']]), example['most'])


class ValidateTests(unittest.TestCase):
    def test_a_saved_layer_comes_back_whole_and_keeps_only_known_values(self):
        clean = layers.validate([sent(x=10, width=25.12345, made_up='x')], MEDIA, 30)
        self.assertEqual(clean, [dict(id='ly_abc123', kind='image', media='m_picture', name='logo.png', start=0.0, duration=4.0,
                                      source_start=0.0, x=10.0, y=50.0, width=25.123, crop_left=0.0, crop_right=0.0,
                                      crop_top=0.0, crop_bottom=0.0, opacity=1.0, fade_in=0.0, fade_out=0.0, rotation=0.0, volume=1.0,
                                      height=20.0, radius=0.0, border=0.0, shadow=0.0, brightness=1.0, contrast=1.0, saturation=1.0, blur=40.0, key_strength=40.0, key_soft=20.0,
                                      speed=1.0, enter_time=0.4, leave_time=0.4, enter='none', leave='none', points=[],
                                      loop=False, hidden=False, locked=False, mirror=False, muted=True, key=False, behind=False, noise_cancel=False, voice_isolation=False, audio_effect='none', filter='none', blend='normal',
                                      border_color='#ffffff', key_color='#00ff00')])

    def test_a_layer_from_an_earlier_version_gets_the_values_it_lacks_and_keeps_its_own(self):
        clean, = layers.validate([sent(x=10, hidden=True)], MEDIA, 30)
        older = {key: value for key, value in clean.items() if key not in ('rotation', 'mirror')}
        self.assertEqual(layers.filled(older), clean)

    def test_the_order_is_kept_because_it_is_back_to_front(self):
        clean = layers.validate([sent(id='ly_front1'), sent(id='ly_behind')][::-1], MEDIA, 30)
        self.assertEqual([layer['id'] for layer in clean], ['ly_behind', 'ly_front1'])

    def test_a_name_is_one_short_line(self):
        self.assertEqual(layers.validate([sent(name='My\nlogo\t' + 'x' * 200)], MEDIA, 30)[0]['name'], ('My logo ' + 'x' * 200)[:120])

    def test_values_the_app_cannot_use_are_refused(self):
        for values in (dict(x='50'), dict(x=float('nan')), dict(x=151), dict(width=0), dict(opacity=1.5), dict(start=-1),
                       dict(duration=0), dict(hidden='yes'), dict(loop=1), dict(x=True), dict(crop_left=96)):
            with self.subTest(values), self.assertRaises(ValueError):
                layers.validate([sent(**values)], MEDIA, 30)

    def test_something_must_be_left_after_cropping(self):
        with self.assertRaisesRegex(ValueError, 'cropped away'):
            layers.validate([sent(crop_left=50, crop_right=46)], MEDIA, 30)
        self.assertEqual(layers.validate([sent(crop_top=50, crop_bottom=45)], MEDIA, 30)[0]['crop_bottom'], 45.0)

    def test_what_is_not_a_list_of_layers_is_refused(self):
        for value in (None, {}, 'layers', [1], [None]):
            with self.subTest(value=value), self.assertRaises(ValueError):
                layers.validate(value, MEDIA, 30)

    def test_every_layer_needs_its_own_plain_id(self):
        for group in ([sent(id='abc')], [sent(id='ly_../x')], [sent(id=7)], [sent(), sent()]):
            with self.subTest(group=group), self.assertRaises(ValueError):
                layers.validate(group, MEDIA, 30)

    def test_a_layer_whose_file_is_gone_names_itself(self):
        with self.assertRaisesRegex(ValueError, 'The file for the layer "Old logo" is no longer in this project'):
            layers.validate([sent(media='m_gone', name='Old logo')], MEDIA, 30)
        with self.assertRaisesRegex(ValueError, 'no longer in this project'):
            layers.validate([sent(kind='video')], MEDIA, 30)  # says video, but the file is a picture
        with self.assertRaises(ValueError):
            layers.validate([sent(media=['m_picture'])], MEDIA, 30)

    def test_points_are_checked_and_put_in_order(self):
        point = dict(t=1, x=20, y=30, width=40, rotation=0)
        clean, = layers.validate([sent(points=[dict(point, t=3), dict(point, extra=1), dict(point, t=3, x=70)])], MEDIA, 30)
        self.assertEqual([(one['t'], one['x']) for one in clean['points']], [(1.0, 20.0), (3.0, 70.0)])
        self.assertEqual(set(clean['points'][0]), {'t', 'x', 'y', 'width', 'rotation'})
        for wrong in ('x', [1], [dict(point, x=900)], [dict(t=1)], [dict(point, t=n) for n in range(41)]):
            with self.subTest(str(wrong)[:40]), self.assertRaises(ValueError):
                layers.validate([sent(points=wrong)], MEDIA, 30)
        # When the video is trimmed they stay with what they were set on.
        cut, = layers.shift([{**clean, 'start': 1.0, 'duration': 8.0}], MEDIA, -3, 30)
        self.assertEqual((cut['start'], [one['t'] for one in cut['points']]), (0.0, [-1.0, 1.0]))

    def test_words_and_colours_are_checked_and_a_blur_box_needs_no_file(self):
        for wrong in (dict(filter='sparkles'), dict(blend='burn'), dict(border_color='red'), dict(border_color='#ffffff;x'), dict(filter=['bw'])):
            with self.subTest(wrong), self.assertRaises(ValueError):
                layers.validate([sent(**wrong)], MEDIA, 30)
        box, = layers.validate([sent(kind='blur', media=None, name='Blur box', height=12, blur=70)], MEDIA, 30)
        self.assertEqual((box['kind'], box['media'], box['height'], box['blur'], box['duration']), ('blur', None, 12.0, 70.0, 4.0))
        moved, = layers.shift([{**box, 'start': 5.0}], MEDIA, -2, 30)
        self.assertEqual(moved['start'], 3.0)

    def test_a_clips_sound_can_be_a_layer_of_its_own_and_only_what_has_sound_can(self):
        media = {**MEDIA, 'm_song': dict(file='layer_c.mp3', kind='audio', name='song.mp3', duration=60.0), 'm_mute': dict(CLIP, has_audio=False)}
        clean = layers.validate([sent(id='ly_sound1', kind='audio', media='m_clip'), sent(id='ly_song01', kind='audio', media='m_song', duration=90)], media, 30)
        self.assertEqual([layer['kind'] for layer in clean], ['audio', 'audio'])
        self.assertEqual(clean[1]['duration'], 30.0)
        for wrong in ('m_picture', 'm_mute'):
            with self.subTest(wrong), self.assertRaises(ValueError):
                layers.validate([sent(kind='audio', media=wrong)], media, 30)
        with self.assertRaises(ValueError):
            layers.validate([sent(kind='video', media='m_song')], media, 30)
        # Sounds are not among the videos that play at once.
        many = [sent(id=f'ly_sound{number}', kind='audio', media='m_clip') for number in range(6)]
        self.assertEqual(len(layers.validate(many, media, 30)), 6)

    def test_no_more_than_forty_layers(self):
        forty = [sent(id=f'ly_number{n}') for n in range(40)]
        self.assertEqual(len(layers.validate(forty, MEDIA, 30)), 40)
        with self.assertRaisesRegex(ValueError, 'up to 40 layers'):
            layers.validate([*forty, sent(id='ly_onemore')], MEDIA, 30)

    def test_no_more_than_four_videos_at_the_same_moment(self):
        clip = dict(kind='video', media='m_clip', start=0, duration=5)
        four = [sent(id=f'ly_video{n}', **clip) for n in range(4)]
        self.assertEqual(len(layers.validate(four, MEDIA, 30)), 4)
        with self.assertRaisesRegex(ValueError, 'Up to 4 videos can play at the same moment'):
            layers.validate([*four, sent(id='ly_video4', **clip)], MEDIA, 30)
        # A fifth one later on, or a hidden one, is fine.
        self.assertEqual(len(layers.validate([*four, sent(id='ly_video4', **{**clip, 'start': 5})], MEDIA, 30)), 5)
        self.assertEqual(len(layers.validate([*four, sent(id='ly_video4', hidden=True, **clip)], MEDIA, 30)), 5)

    def test_a_save_is_fitted_into_the_video_not_refused(self):
        clean = layers.validate([sent(kind='video', media='m_clip', start=25, duration=20, source_start=2)], MEDIA, 30)[0]
        self.assertEqual((clean['start'], clean['duration'], clean['source_start']), (25.0, 5.0, 2.0))


class NewLayerTests(unittest.TestCase):
    def test_a_picture_lands_in_the_middle_at_the_red_line_for_four_seconds(self):
        layer = layers.new_layer('ly_new001', 'm_picture', PICTURE, 12.3456, 60, 1080, 1920)
        self.assertEqual((layer['x'], layer['y'], layer['start'], layer['duration']), (50.0, 50.0, 12.346, 4.0))
        self.assertEqual((layer['id'], layer['media'], layer['kind'], layer['name']), ('ly_new001', 'm_picture', 'image', 'logo.png'))
        self.assertEqual(layers.validate([layer], MEDIA, 60), [layer])

    def test_a_dropped_file_lands_where_it_was_dropped_with_its_middle_on_the_picture(self):
        dropped = layers.new_layer('ly_new001', 'm_picture', PICTURE, 0, 60, 1080, 1920, centre=(12.34, 90))
        self.assertEqual((dropped['x'], dropped['y']), (12.3, 90.0))
        beside = layers.new_layer('ly_new001', 'm_picture', PICTURE, 0, 60, 1080, 1920, centre=(-5, 130))
        self.assertEqual((beside['x'], beside['y']), (0.0, 100.0))

    def test_it_fits_inside_sixty_percent_of_the_frame_both_ways(self):
        wide = layers.new_layer('ly_new001', 'm_picture', PICTURE, 0, 60, 1080, 1920)
        self.assertEqual(wide['width'], 60.0)
        tall = dict(PICTURE, width=500, height=2000)
        box = layers.box(layers.new_layer('ly_new001', 'm_picture', tall, 0, 60, 1920, 1080), tall, 1920, 1080)
        self.assertAlmostEqual(box.height, 1080 * 0.6, places=0)
        self.assertLess(box.width, 1920 * 0.6)

    def test_a_new_clip_is_silent_and_a_new_sound_is_heard(self):
        song = dict(file='layer_c.mp3', kind='audio', name='song.mp3', duration=12.0)
        self.assertTrue(layers.new_layer('ly_new001', 'm_clip', CLIP, 5, 60, 1080, 1920)['muted'])
        layer = layers.new_layer('ly_new001', 'm_song', song, 5, 60, 1080, 1920)
        self.assertEqual((layer['kind'], layer['muted'], layer['duration']), ('audio', False, 12.0))

    def test_a_clip_plays_whole_or_until_the_video_ends(self):
        self.assertEqual(layers.new_layer('ly_new001', 'm_clip', CLIP, 5, 60, 1080, 1920)['duration'], 10.0)
        self.assertEqual(layers.new_layer('ly_new001', 'm_clip', CLIP, 55, 60, 1080, 1920)['duration'], 5.0)


class ShiftTests(unittest.TestCase):
    """What "Update video" does to layers when it trims the main video or delays its start."""

    def setUp(self):
        self.picture = layers.validate([sent(start=10, duration=4)], MEDIA, 60)[0]
        self.clip = layers.validate([sent(id='ly_clip01', kind='video', media='m_clip', start=10, duration=6, source_start=1)], MEDIA, 60)[0]

    def test_layers_move_with_the_video(self):
        moved = layers.shift([self.picture, self.clip], MEDIA, -3, 50)
        self.assertEqual([(layer['start'], layer['duration']) for layer in moved], [(7.0, 4.0), (7.0, 6.0)])
        self.assertEqual(self.picture['start'], 10.0)  # the layers handed in are not changed

    def test_a_layer_outside_the_new_video_is_left_out(self):
        self.assertEqual(layers.shift([self.picture], MEDIA, -14, 50), [])
        self.assertEqual(layers.shift([self.picture], MEDIA, 0, 10), [])

    def test_a_layer_cut_at_the_start_keeps_in_step(self):
        picture, clip = layers.shift([self.picture, self.clip], MEDIA, -12, 50)
        self.assertEqual((picture['start'], picture['duration']), (0.0, 2.0))
        # Two seconds of the clip fall before the new start, so it begins two seconds further in.
        self.assertEqual((clip['start'], clip['duration'], clip['source_start']), (0.0, 4.0, 3.0))

    def test_a_layer_cut_at_the_end(self):
        clip = layers.shift([self.clip], MEDIA, 0, 13)[0]
        self.assertEqual((clip['start'], clip['duration'], clip['source_start']), (10.0, 3.0, 1.0))

    def test_a_repeating_clip_cut_at_the_start_wraps_round(self):
        looping = layers.validate([sent(kind='video', media='m_clip', start=2, duration=30, source_start=9, loop=True)], MEDIA, 60)[0]
        moved = layers.shift([looping], MEDIA, -5, 60)[0]
        self.assertEqual((moved['start'], moved['duration'], moved['source_start']), (0.0, 27.0, 2.0))


class PictureOnTopTests(unittest.TestCase):
    """An older project's "Picture on top" becomes a layer in the same place, at the same size and time."""

    SETTINGS = dict(broll_start=3, broll_duration=5, broll_x=50, broll_y=50, broll_scale=100, broll_opacity=1, broll_fade=0)

    def old_box(self, settings, frame_width, frame_height):
        """Where the export used to put it: a share of the frame, placed by its top left corner."""
        width, height = frame_width * settings['broll_scale'] / 100, frame_height * settings['broll_scale'] / 100
        return ((frame_width - width) * settings['broll_x'] / 100, (frame_height - height) * settings['broll_y'] / 100, width, height)

    def test_it_sits_where_it_used_to(self):
        shapes = [(1080, 1920), (1920, 1080), (1080, 1080)]
        files = [dict(PICTURE, width=1920, height=1080), dict(PICTURE, width=600, height=1500), dict(PICTURE, width=800, height=800)]
        places = [dict(), dict(broll_scale=40, broll_x=0, broll_y=100), dict(broll_scale=65, broll_x=80, broll_y=15)]
        for frame in shapes:
            for media in files:
                for place in places:
                    settings = {**self.SETTINGS, **place}
                    with self.subTest(frame=frame, media=(media['width'], media['height']), place=place):
                        layer = layers.from_picture_on_top(settings, 'ly_old001', 'm_picture', media, *frame, 60)
                        for now, before in zip(layers.box(layer, media, *frame), self.old_box(settings, *frame)):
                            self.assertAlmostEqual(now, before, delta=0.05)
                        self.assertEqual(layers.validate([layer], {'m_picture': media}, 60), [layer])

    def test_a_wide_file_loses_its_sides_and_a_tall_one_its_ends(self):
        wide = layers.from_picture_on_top(self.SETTINGS, 'ly_old001', 'm_picture', dict(PICTURE, width=1920, height=1080), 1080, 1920, 60)
        self.assertAlmostEqual(wide['crop_left'], (1 - (1080 / 1920) / (1920 / 1080)) * 50, places=2)
        self.assertEqual((wide['crop_left'], wide['crop_top'], wide['crop_bottom']), (wide['crop_right'], 0.0, 0.0))
        tall = layers.from_picture_on_top(self.SETTINGS, 'ly_old001', 'm_picture', dict(PICTURE, width=500, height=2000), 1920, 1080, 60)
        self.assertEqual((tall['crop_left'], tall['crop_right']), (0.0, 0.0))
        self.assertGreater(tall['crop_top'], 0)

    def test_it_keeps_its_time_opacity_and_fade(self):
        settings = {**self.SETTINGS, 'broll_opacity': 0.6, 'broll_fade': 4}
        layer = layers.from_picture_on_top(settings, 'ly_old001', 'm_picture', PICTURE, 1080, 1920, 60)
        self.assertEqual((layer['start'], layer['duration'], layer['opacity']), (3.0, 5.0, 0.6))
        # The old fade was never longer than half the time on screen.
        self.assertEqual((layer['fade_in'], layer['fade_out']), (2.5, 2.5))

    def test_a_clip_keeps_repeating_and_a_picture_does_not(self):
        self.assertTrue(layers.from_picture_on_top({**self.SETTINGS, 'broll_duration': 30}, 'ly_old001', 'm_clip', CLIP, 1080, 1920, 60)['loop'])
        self.assertFalse(layers.from_picture_on_top(self.SETTINGS, 'ly_old001', 'm_picture', PICTURE, 1080, 1920, 60)['loop'])


class SweepTests(unittest.TestCase):
    """A file that no layer shows is kept for a week, so undo can bring its layer back."""

    def test_an_unused_file_is_noted_then_dropped_after_a_week(self):
        media = {'m_picture': dict(PICTURE), 'm_clip': dict(CLIP)}
        used = layers.validate([sent()], media, 30)
        self.assertEqual(layers.sweep_media(media, used, now=1000), [])
        self.assertEqual(media['m_clip']['unused_since'], 1000)
        self.assertNotIn('unused_since', media['m_picture'])
        self.assertEqual(layers.sweep_media(media, used, now=1000 + layers.UNUSED_MEDIA_SECONDS), [])
        dropped = layers.sweep_media(media, used, now=1001 + layers.UNUSED_MEDIA_SECONDS)
        self.assertEqual([entry['file'] for entry in dropped], ['layer_b.mp4'])
        self.assertEqual(list(media), ['m_picture'])

    def test_a_file_that_is_used_again_starts_fresh(self):
        media = {'m_picture': dict(PICTURE)}
        layers.sweep_media(media, [], now=1000)
        layers.sweep_media(media, layers.validate([sent()], media, 30), now=2000)
        self.assertNotIn('unused_since', media['m_picture'])
        self.assertEqual(layers.sweep_media(media, [], now=5000 + layers.UNUSED_MEDIA_SECONDS), [])
        self.assertEqual(media['m_picture']['unused_since'], 5000 + layers.UNUSED_MEDIA_SECONDS)


if __name__ == '__main__':
    unittest.main()
