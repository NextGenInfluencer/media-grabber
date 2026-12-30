"""Captions and layers that follow the clips: what is cut comes back, and everything after a cut moves up together."""
import tests._isolation  # Must precede application imports.
import copy
from pathlib import Path
import unittest

import caption_layers
import clip_follow
import composition_render
import creator_composition as comp

OWN = {'audio': dict(file='original.mp4', kind='video', duration=60.0), 'background': dict(file='original.mp4', kind='video', length=60.0),
       'clip_red': dict(file='red.png', kind='image'), 'clip_sea': dict(file='sea.mp4', kind='video', length=30.0)}
SONG = {**OWN, 'audio': dict(file='song.mp3', kind='audio', duration=60.0)}
MEDIA = {'m_logo': dict(kind='image', file='logo.png', name='Logo', width=100, height=100),
         'm_clip': dict(kind='video', file='top.mp4', name='Top', width=100, height=100, duration=40.0, has_audio=True)}


def own(start, end, speed=1.0):
    """A clip of your own video, from one second of it to another, that takes its sound with it."""
    return dict(asset='background', name='Mine', duration=round((end - start) / speed, 3), speed=speed, source_start=float(start), linked=True)


def picture(duration):
    return dict(asset='clip_red', name='Red', duration=float(duration), speed=1.0, source_start=0.0)


def settings(*clips, **more):
    return comp.validate({'end': 60, 'loop': False, **more, 'sequence': list(clips)}, 60)


def cue(key, start, end, text='one two', words=True):
    middle = (start + end) / 2
    return dict(id='cue_' + key * 8, start=start, end=end, text=text, words=[dict(start=start, end=middle, text='one'), dict(start=middle, end=end, text='two')] if words else [])


def layer(key, media, start, duration, **more):
    base = {**caption_layers.defaults(), 'id': 'ly_' + (key * 12)[:12], 'kind': MEDIA[media]['kind'], 'media': media, 'name': key, 'start': start, 'duration': duration, **more}
    return caption_layers.validate([base], MEDIA, 60)[0]


class Editor:
    """A project whose clips are changed one time after another, as the app does it."""

    def __init__(self, cues=(), layers=(), clips=(own(0, 60),), assets=OWN, **more):
        self.project = dict(cues=list(cues), layers=list(layers), layer_media=MEDIA, studio=comp.schema(assets, settings(*clips, **more), {}))

    def change(self, *clips, assets=None, **more):
        assets, chosen = assets or self.project['studio']['assets'], settings(*clips, **more)
        cues, layers, held = clip_follow.follow(self.project, chosen, assets)
        self.project.update(cues=cues, layers=layers, held=held, studio=comp.schema(assets, chosen, {}))
        return self

    @property
    def cues(self):
        return [(one['id'][4], one['start'], one['end']) for one in self.project['cues']]

    @property
    def layers(self):
        return [(one['name'], one['start'], one['duration'], one['source_start']) for one in self.project['layers']]


class CaptionsFollowTests(unittest.TestCase):
    def setUp(self):
        self.lines = [cue('a', 2, 4), cue('b', 9, 11), cue('c', 14, 16), cue('d', 19, 21), cue('e', 40, 42)]

    def test_captions_of_a_trimmed_part_come_back_with_their_words(self):
        editor = Editor(self.lines).change(own(0, 10))
        self.assertEqual(editor.cues, [('a', 2, 4), ('b', 9, 10)])
        self.assertEqual(editor.project['cues'][1]['karaoke']['state'], 'review')
        self.assertEqual(editor.project['cues'][1]['words'], [])
        editor.change(own(0, 15)).change(own(0, 60))
        self.assertEqual(editor.project['cues'], self.lines, 'Every line is as it was, word times included')
        self.assertEqual(editor.project['held'], dict(cues={}, layers={}))

    def test_captions_of_a_trimmed_start_come_back(self):
        editor = Editor(self.lines).change(own(10, 60))
        self.assertEqual(editor.cues, [('b', 0, 1), ('c', 4, 6), ('d', 9, 11), ('e', 30, 32)])
        self.assertEqual(editor.change(own(0, 60)).project['cues'], self.lines)

    def test_cutting_the_middle_moves_everything_after_it_up(self):
        editor = Editor(self.lines).change(own(0, 10), own(20, 60))
        self.assertEqual(editor.cues, [('a', 2, 4), ('b', 9, 10), ('d', 10, 11), ('e', 30, 32)])
        self.assertEqual(comp.timeline(editor.project['studio']['settings'], OWN)[1], 50)
        self.assertEqual(editor.change(own(0, 60)).project['cues'], self.lines)

    def test_a_line_that_runs_over_a_cut_stays_one_line(self):
        editor = Editor([cue('a', 5, 25)]).change(own(0, 10), own(20, 60))
        self.assertEqual(editor.cues, [('a', 5, 15)])

    def test_splitting_changes_nothing_and_swapping_takes_the_lines_along(self):
        editor = Editor(self.lines).change(own(0, 12), own(12, 60))
        self.assertEqual(editor.project['cues'], self.lines)
        editor.change(own(12, 60), own(0, 12))
        self.assertEqual(editor.cues, [('c', 2, 4), ('d', 7, 9), ('e', 28, 30), ('a', 50, 52), ('b', 57, 59)])
        self.assertEqual(editor.project['cues'][0]['words'][1], dict(start=3, end=4, text='two'))
        self.assertEqual(editor.change(own(0, 60)).project['cues'], self.lines)

    def test_a_clip_put_in_between_pushes_the_rest_back(self):
        editor = Editor(self.lines).change(own(0, 12), picture(5), own(12, 60))
        self.assertEqual(editor.cues, [('a', 2, 4), ('b', 9, 11), ('c', 19, 21), ('d', 24, 26), ('e', 45, 47)])
        # A line written over the picture goes where the picture goes.
        editor.project['cues'].insert(2, cue('p', 13, 15))
        self.assertIn(('p', 1, 3), editor.change(picture(5), own(0, 60)).cues)

    def test_a_faster_clip_takes_its_lines_and_words_with_it(self):
        editor = Editor(self.lines).change(own(0, 60, speed=2))
        self.assertEqual(editor.cues[-1], ('e', 20, 21))
        self.assertEqual(editor.project['cues'][-1]['words'][0], dict(start=20, end=20.5, text='one'))
        self.assertEqual(editor.change(own(0, 60)).project['cues'], self.lines)

    def test_edits_made_while_a_part_was_cut_are_kept(self):
        editor = Editor(self.lines).change(own(0, 10))
        first, second = editor.project['cues']
        first['text'], second['text'] = 'new text', 'cut line'
        first['words'] = []
        editor.change(own(0, 60))
        self.assertEqual([one['text'] for one in editor.project['cues'][:2]], ['new text', 'cut line'])
        self.assertEqual(editor.cues[1], ('b', 9, 11))
        self.assertEqual(editor.project['cues'][1]['words'], [], 'The old word times do not fit the new words')
        # A shortened line that was deleted, or timed anew, is not brought back over that.
        editor.change(own(0, 10))
        editor.project['cues'] = editor.project['cues'][:1]
        self.assertNotIn('b', [key for key, *_ in editor.change(own(0, 60)).cues])

    def test_a_returning_line_never_lies_over_one_written_since(self):
        editor = Editor([cue('a', 30, 32)]).change(own(0, 20))
        self.assertEqual(editor.cues, [])
        # The hidden seconds can also be shown by another clip, where a new line was written meanwhile.
        editor.project['held']['cues']['cue_aaaaaaaa']['parts'][0].update(begin=10, stop=12)
        editor.project['cues'] = [cue('n', 11, 13)]
        editor.change(own(0, 25))
        self.assertEqual(editor.cues, [('n', 11, 13)])
        self.assertEqual(list(editor.project['held']['cues']), ['cue_aaaaaaaa'], 'It still waits')

    def test_the_same_seconds_twice_show_the_line_once(self):
        editor = Editor(self.lines).change(own(0, 12), own(12, 60)).change(own(0, 17), own(12, 60))
        self.assertEqual([key for key, *_ in editor.cues].count('c'), 1)
        self.assertIn(('c', 19, 21), editor.cues, 'It stays with the clip it was on')

    def test_a_song_keeps_its_captions_whatever_the_clips_do(self):
        editor = Editor(self.lines, assets=SONG, clips=(dict(asset='clip_sea', duration=20), picture(10)))
        editor.change(picture(10)).change(dict(asset='clip_sea', duration=3), rest='color')
        self.assertEqual(editor.project['cues'], self.lines)

    def test_trimming_and_delaying_a_song_moves_its_captions_and_brings_them_back(self):
        editor = Editor(self.lines, assets=SONG, clips=()).change(start=10, offset=2)
        self.assertEqual(editor.cues, [('b', 2, 3), ('c', 6, 8), ('d', 11, 13), ('e', 32, 34)])
        self.assertEqual(editor.change().project['cues'], self.lines)


class LayersFollowTests(unittest.TestCase):
    def test_layers_after_a_cut_move_up_and_cut_ones_come_back(self):
        layers = [layer('whole', 'm_logo', 0, 60), layer('inside', 'm_logo', 12, 5), layer('after', 'm_clip', 30, 10), layer('across', 'm_clip', 15, 10)]
        editor = Editor(layers=layers).change(own(0, 10), own(20, 60))
        self.assertEqual(editor.layers, [('whole', 0, 50, 0), ('after', 20, 10, 0), ('across', 10, 5, 5)])
        editor.change(own(0, 60))
        self.assertEqual({one['name']: one for one in editor.project['layers']}, {one['name']: one for one in layers})
        self.assertEqual(editor.project['held']['layers'], {})

    def test_a_layer_moves_with_the_clip_under_it(self):
        editor = Editor(layers=[layer('top', 'm_logo', 30, 4)], clips=(own(0, 20), own(20, 60))).change(own(20, 60), own(0, 20))
        self.assertEqual(editor.layers, [('top', 10, 4, 0)])

    def test_too_many_videos_at_one_moment_are_refused(self):
        layers = [layer(name, 'm_clip', start, 4) for name, start in (('a', 8), ('b', 8), ('c', 8), ('d', 20), ('e', 20))]
        editor = Editor(layers=layers, clips=(own(0, 10), own(10, 20), own(20, 30)))
        with self.assertRaisesRegex(ValueError, '4 videos'):
            editor.change(own(0, 10), own(20, 30), own(10, 20))


class MainSoundTests(unittest.TestCase):
    def test_your_own_video_is_ready_to_be_cut_and_a_song_is_not(self):
        plain = comp.schema(OWN, settings(start=5, background_start=5), {})
        self.assertEqual(plain['as_linked'], [dict(asset='background', name='', duration=55, speed=1.0, source_start=5, linked=True)])
        split = [dict(asset='background', duration=20), dict(asset='background', duration=40, source_start=20)]
        self.assertEqual([clip['duration'] for clip in comp.schema(OWN, settings(*split), {})['as_linked']], [20, 40])
        for assets, chosen in ((SONG, settings()), (OWN, settings(offset=1)), (OWN, settings(split[1], split[0])), (OWN, settings(split[0], picture(40))),
                               (OWN, settings(own(0, 60)))):
            self.assertNotIn('as_linked', comp.schema(assets, chosen, {}))

    def test_the_last_own_clip_leaves_its_sound_behind_as_it_was_heard(self):
        old = comp.schema(OWN, settings(own(5, 30)), {})
        kept = settings(picture(5), rest='color')
        comp.keep_sound(old, kept)
        self.assertEqual((kept['start'], kept['end'], kept['offset'], kept['sound']), (5, 30, 0, []))
        old = comp.schema(OWN, settings(own(0, 10), picture(2), own(20, 60)), {})
        comp.keep_sound(old, kept)
        self.assertEqual([(p['start'], p['duration'], p['source_start']) for p in kept['sound']], [(0, 10, 0), (12, 40, 20)])
        self.assertEqual(comp.timeline(comp.validate(kept, 60), OWN)[1], 52)
        self.assertEqual(comp.schema(OWN, comp.validate(kept, 60), {})['tracks'][1]['clips'][1]['source_offset'], 20)

    def test_the_sound_is_cut_with_the_clips(self):
        studio = comp.schema(OWN, settings(own(0, 10), picture(2), own(20, 60, speed=2), fade_in=1, fade_out=1), {})
        args = comp.render_args(studio, Path('.'), 'out.mp4')
        graph = args[args.index('-filter_complex') + 1]
        for step in ('[0:a]asplit=2[cut0][cut1]', '[cut0]atrim=start=0.0:duration=10.0', '[gap1]', '[cut1]atrim=start=20.0:duration=40.0,asetpts=PTS-STARTPTS,atempo=2.0000',
                     '[part0][gap1][part1]concat=n=3:v=0:a=1', 'afade=t=out:st=31.0:d=1'):
            self.assertIn(step, graph)
        self.assertEqual(args[args.index('-t', args.index('-filter_complex')) + 1], '32.0')
        sound = composition_render.sound_args(studio, Path('.'), 'out.wav')
        self.assertEqual(sound.count('-i'), 1, 'Only the sound is read')

    def test_a_piece_moved_to_the_front_is_read_on_its_own(self):
        studio = comp.schema(OWN, settings(own(30, 60), own(0, 30)), {})
        args = comp.render_args(studio, Path('.'), 'out.mp4')
        self.assertEqual(args.count('original.mp4'), 3)
        studio = comp.schema(OWN, settings(own(0, 30), own(32, 60), own(0, 30), own(20, 30)), {})
        args = comp.render_args(studio, Path('.'), 'out.mp4')
        self.assertIn('-ss', args)
        graph = args[args.index('-filter_complex') + 1]
        self.assertIn('trim=start=20.0', graph)

    def test_bad_pieces_and_too_long_videos_are_refused(self):
        for pieces in ('x', [1], [dict(start=0, duration=5, source_start=0), dict(start=4, duration=5, source_start=0)], [dict(start=0, duration=0)]):
            with self.assertRaises((ValueError, TypeError)):
                comp.validate_sound(pieces)
        with self.assertRaisesRegex(ValueError, '20 minutes'):
            comp.timeline(settings(*[own(0, 60)] * 21), OWN)
        with self.assertRaisesRegex(ValueError, 'at least'):
            comp.timeline(settings(own(0, 60), dict(asset='clip_red', duration=0)), OWN)
        with self.assertRaises(ValueError):
            comp.validate_sequence([dict(asset='background', linked='yes')])


if __name__ == '__main__':
    unittest.main()
