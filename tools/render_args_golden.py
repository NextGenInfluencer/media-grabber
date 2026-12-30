"""Record the exact FFmpeg command the composition builder writes for a spread of projects.

``tests/fixtures/render_args_golden.json`` pins those commands, so a rewrite of the builder can be
proven to change nothing. Rebuild the file only when an export is *meant* to change, and read the
diff before committing it.

Usage: python tools/render_args_golden.py [--count 60] [--seed 20261229] [--out tests/fixtures/render_args_golden.json]
"""
import argparse
import json
from pathlib import Path
import random
import sys
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import caption_layers  # noqa: E402  (the project folder has to be on the path first)

FILTERS = ('none', 'vintage', 'cyberpunk', 'noir')
EFFECTS = ('none', 'concert_hall', 'nightcore')
TRANSITIONS = ('none', 'fade', 'dissolve', 'fadeblack', 'fadewhite', 'slideleft', 'slideright', 'circlecrop', 'wipeleft', 'wiperight')


def stub_encoder(codec='h264', quality='high'):
    """Stand in for the machine's encoder choice, which differs between a GPU desktop and CI."""
    return ['-c:v', f'stub-{codec}', '-quality', quality]


def _chance(rng, probability):
    return rng.random() < probability


def _amount(rng, low, high, digits=2):
    return round(rng.uniform(low, high), digits)


LAYER_FILES = {  # the files the recorded layers show, with the sizes a real project would have measured
    'm_wide': dict(file='layer_wide.mp4', kind='video', name='Wide clip', width=1920, height=1080, duration=12.0),
    'm_tall': dict(file='layer_tall.jpg', kind='image', name='Tall picture', width=600, height=1500),
    'm_logo': dict(file='layer_logo.png', kind='image', name='Logo', width=400, height=400),
    'm_talk': dict(file='layer_talk.mp4', kind='video', name='Someone talks', width=1080, height=1920, duration=9.5, has_audio=True),
    'm_see': dict(file='layer_see.webm', kind='video', name='See-through', width=400, height=300, duration=3.0, see_through=True, decoder='libvpx-vp9'),
    'm_song': dict(file='layer_song.m4a', kind='audio', name='A song', duration=120.0),
}


def make_case(rng):
    """One random but valid project: (raw settings, assets, source duration, render keyword arguments)."""
    source_duration = _amount(rng, 8, 240, 1)
    start = _amount(rng, 0, source_duration / 4, 1) if _chance(rng, .4) else 0
    end = _amount(rng, start + 4, source_duration, 1) if _chance(rng, .4) else source_duration
    length = end - start
    offset = _amount(rng, 0, 6, 1) if _chance(rng, .3) else 0
    duration = length + offset
    settings = dict(start=start, end=end, offset=offset, shape=rng.choice(('portrait', 'square', 'landscape')),
                    fit=rng.choice(('fill', 'fit')), loop=_chance(rng, .6))
    if _chance(rng, .4):
        settings.update(x=rng.choice((0, 30, 50, 100)), y=rng.choice((0, 50, 75, 100)))
    if _chance(rng, .3):
        settings.update(volume=_amount(rng, 0, 2))
    if _chance(rng, .3):
        settings.update(fade_in=_amount(rng, 0, min(3, length)), fade_out=_amount(rng, 0, min(3, length)))
    if _chance(rng, .3):
        settings.update(video_filter=rng.choice(FILTERS), vignette=_chance(rng, .5), film_grain=rng.choice((0, 12)),
                        sharpen=rng.choice((0, .8)), chromatic=rng.choice((0, 3)))
    if _chance(rng, .3):
        settings.update(audio_effect=rng.choice(EFFECTS), noise_cancel=_chance(rng, .4), voice_isolation=_chance(rng, .3))
    if _chance(rng, .3):
        settings.update(zoom=rng.choice((0, .08)), keyframe_end_x=rng.choice((50, 20)), keyframe_end_y=rng.choice((50, 80)))
    if _chance(rng, .3):
        settings.update(brightness=rng.choice((0, .1)), contrast=rng.choice((1, 1.2)), saturation=rng.choice((1, 1.4)))
    if _chance(rng, .3):
        settings.update(blur=rng.choice((0, 6)), dim=rng.choice((0, .3)), opacity=rng.choice((0, .25)), overlay='#102030')
    if _chance(rng, .3):
        settings.update(transition_in=rng.choice((0, 1.5)), transition_out=rng.choice((0, 2)))
    if _chance(rng, .25):
        settings.update(background_speed=rng.choice((.5, 1, 1.5)), background_start=rng.choice((0, 3.5)),
                        background_duration=rng.choice((0, 5)))
    if _chance(rng, .25):
        settings.update(visualizer=True, visualizer_style=rng.choice(('waveform', 'spectrum', 'mirror', 'pulse')),
                        visualizer_position=rng.choice(('bottom', 'center', 'top')), visualizer_height=rng.choice((10, 20, 33)),
                        visualizer_sensitivity=rng.choice((.5, 1, 2.5)), visualizer_color='#33ccff')

    primary_is_video = _chance(rng, .5)
    audio = dict(file='main.mp4' if primary_is_video else 'song.mp3', kind='video' if primary_is_video else 'audio',
                 duration=source_duration)
    if primary_is_video and _chance(rng, .5):
        audio['has_audio'] = _chance(rng, .6)
    assets = dict(audio=audio)
    background = rng.choice(('none', 'image', 'video', 'video'))
    if background != 'none':
        assets['background'] = dict(file='background.png' if background == 'image' else 'background.mp4', kind=background)
        if background == 'video' and _chance(rng, .6):
            assets['background']['has_audio'] = _chance(rng, .7)
    if _chance(rng, .4):
        settings.update(background_volume=_amount(rng, 0, 1.5), ducking=_chance(rng, .5))

    if background != 'none' and _chance(rng, .45):
        clips = ['background']
        for name in ('clip_a', 'clip_b', 'clip_c')[:rng.randrange(1, 4)]:
            kind = rng.choice(('image', 'video', 'video'))
            assets[name] = dict(file=f'{name}.png' if kind == 'image' else f'{name}.mp4', kind=kind, name=f'Clip {name[-1]}')
            if kind == 'video' and _chance(rng, .6):
                assets[name]['has_audio'] = _chance(rng, .6)
            clips.append(name)
        sequence = []
        for _ in range(rng.randrange(1, 6)):
            item = dict(asset=rng.choice(clips), duration=rng.choice((0, 0, 1.5, 3, 4.25)))
            if _chance(rng, .4):
                item['speed'] = rng.choice((.25, .4, .5, 1, 1.5, 2))
            if _chance(rng, .3):
                item['source_start'] = rng.choice((0, 1.5, 12))
            sequence.append(item)
        settings.update(sequence=sequence, sequence_transition=rng.choice(TRANSITIONS),
                        sequence_transition_duration=rng.choice((.1, .5, 1.2, 2)))

    picture = None
    if _chance(rng, .35):
        # Drawn the way an older project's "Picture on top" was; turned into a layer below, as the app does.
        picture_file = 'm_tall' if rng.choice(('image', 'video')) == 'image' else 'm_wide'
        picture = dict(broll_start=_amount(rng, 0, duration / 2, 1), broll_duration=rng.choice((0, 2, 6.5)),
                       broll_x=rng.choice((0, 50, 100)), broll_y=rng.choice((10, 50)), broll_scale=rng.choice((20, 45, 100)),
                       broll_opacity=rng.choice((.4, 1)), broll_fade=rng.choice((0, .5, 5)))
    sticker = None
    if _chance(rng, .35):
        # Drawn the way an older project's sticker was, and turned into a layer below too.
        kind = rng.choice(('image', 'image', 'video', 'other'))
        sticker_file = 'm_wide' if kind == 'video' else 'm_logo'
        sticker = dict(sticker_start=_amount(rng, 0, duration / 2, 1), sticker_duration=rng.choice((0, 1.5, 8)),
                       sticker_x=rng.choice((0, 50, 85)), sticker_y=rng.choice((15, 50, 100)), sticker_scale=rng.choice((5, 25, 60)),
                       sticker_opacity=rng.choice((.5, 1, 80)), sticker_fade=rng.choice((0, .2, 3)),
                       sticker_anim=rng.choice(('none', 'fade', 'pop', 'slide')))
    if _chance(rng, .35):
        assets['music'] = dict(file='music.mp3', kind='audio', name='Music')
        settings.update(music_volume=rng.choice((0, .35, 1.2)), music_start=rng.choice((0, 4)),
                        music_duration=rng.choice((0, 3, 500)), music_offset=rng.choice((0, 2.5, 1100)),
                        music_loop=_chance(rng, .6), music_fade_in=rng.choice((0, 1, 30)),
                        music_fade_out=rng.choice((0, 2)), music_ducking=_chance(rng, .6))
    _chance(rng, .2)  # was a title; the draw stays, so that every other case stays what it was

    keywords = {}
    if _chance(rng, .5):
        keywords['background_has_audio'] = _chance(rng, .7)
    if _chance(rng, .3):
        keywords['bake_fx'] = False
    if _chance(rng, .3):
        sticker = None
    if _chance(rng, .2):
        keywords['fps'] = rng.choice((24, 25, 60))
    if _chance(rng, .2):
        keywords['output_size'] = rng.choice(([406, 720], [720, 720], [1280, 720]))
    if _chance(rng, .4):
        keywords['quality'] = rng.choice(('draft', 'standard', 'high'))
    layers = []
    import creator_composition
    width, height = keywords.get('output_size') or creator_composition.SHAPES[settings['shape']]
    if picture and picture['broll_duration'] > 0:
        layers.append(caption_layers.from_picture_on_top(picture, 'ly_ontop01', picture_file, LAYER_FILES[picture_file], width, height, duration))
    if sticker and sticker['sticker_duration'] > 0:
        layers.append(caption_layers.from_sticker(sticker, 'ly_sticker', sticker_file, LAYER_FILES[sticker_file], width, height, duration))
    return dict(settings=settings, assets=assets, source_duration=source_duration, keywords=keywords, layers=layers)


def render(composition, case):
    """The command for one case, through the same steps the app takes: validate, schema, check the layers, render."""
    clean = composition.validate(case['settings'], case['source_duration'])
    studio = composition.schema(case['assets'], clean, {})
    keywords = dict(case['keywords'])
    if 'output_size' in keywords:
        keywords['output_size'] = tuple(keywords['output_size'])
    layers = caption_layers.validate(case['layers'], LAYER_FILES, clean['end'] - clean['start'] + clean['offset'])
    with mock.patch('assets.hwaccel.get_video_encoder_args', stub_encoder):
        return composition.render_args(studio, ROOT, 'out.mp4', layers=layers, layer_media=LAYER_FILES, **keywords)


def hand_picked():
    """Rare combinations the random draws seldom reach: sped-up and slowed clips that keep their own sound."""
    clips = dict(audio=dict(file='song.mp3', kind='audio', duration=40),
                 background=dict(file='background.mp4', kind='video', has_audio=True),
                 clip_a=dict(file='clip_a.mp4', kind='video', has_audio=True, name='Clip a'),
                 clip_b=dict(file='clip_b.mp4', kind='video', name='Clip b'))
    sequence = [dict(asset='background', duration=4, speed=2), dict(asset='clip_a', duration=5, speed=.4),
                dict(asset='clip_b', duration=3), dict(asset='clip_a', duration=6, speed=.25, source_start=2),
                dict(asset='clip_a', duration=2)]
    base = dict(end=40, sequence=sequence, background_volume=.8)
    plain = dict(audio=dict(file='main.mp4', kind='video', duration=30), background=dict(file='main.mp4', kind='video'))
    layer = lambda ident, media, **values: dict(dict(id=ident, kind=LAYER_FILES[media]['kind'], media=media), **values)  # noqa: E731
    stack = [  # several layers at once: cut, see-through, faded, off the edge, a later second of a clip, a repeating clip, a hidden one
        layer('ly_back01', 'm_wide', start=2, duration=8, source_start=3.5, width=100, y=25),
        layer('ly_cut001', 'm_tall', start=0, duration=30, x=12.5, y=80, width=22, crop_top=10, crop_bottom=35, crop_left=5),
        layer('ly_faded1', 'm_logo', start=4.2, duration=6, x=97, y=3, width=30, opacity=.55, fade_in=.8, fade_out=2.5),
        layer('ly_loop01', 'm_wide', start=10, duration=19.5, source_start=7, width=45, x=70, y=60, loop=True, fade_out=1),
        layer('ly_hidden', 'm_logo', start=1, duration=5, hidden=True),
        layer('ly_front1', 'm_logo', start=12, duration=3, width=250),
    ]
    sounds = [  # a silent clip, one that is heard, its sound alone from a later second, a song that repeats and fades, and two that add nothing
        layer('ly_silent', 'm_talk', start=1, duration=4),
        layer('ly_talks1', 'm_talk', start=3, duration=6, width=50, muted=False, volume=.6, fade_out=1.5),
        layer('ly_sound1', 'm_talk', kind='audio', start=11, duration=5, source_start=2.5, muted=False),
        layer('ly_song01', 'm_song', start=5, duration=25, source_start=118, loop=True, muted=False, volume=.35, fade_in=2, fade_out=3),
        layer('ly_song02', 'm_song', start=5, duration=5),
        layer('ly_hidden', 'm_talk', start=1, duration=5, hidden=True, muted=False),
    ]
    looks = [  # corners, border, shadow, filters, colours, each way to blend, and a blur box
        layer('ly_round01', 'm_wide', start=1, duration=6, width=50, radius=40, border=1.5, border_color='#ff8800', shadow=60, rotation=12, filter='warm'),
        layer('ly_round02', 'm_logo', start=1, duration=6, width=30, radius=100, border=2, shadow=100, filter='bw', mirror=True, crop_left=10),
        layer('ly_colour1', 'm_tall', start=2, duration=6, width=30, brightness=1.2, contrast=.8, saturation=1.5),
        layer('ly_screen1', 'm_wide', start=3, duration=6, width=100, blend='screen', opacity=.8, fade_out=1),
        layer('ly_multip1', 'm_logo', start=3, duration=6, blend='multiply'),
        layer('ly_overla1', 'm_logo', start=3, duration=6, blend='overlay'),
        dict(id='ly_blur001', kind='blur', media=None, start=2, duration=9, x=30, y=40, width=30, height=12, rotation=20, radius=50, blur=70, fade_in=1),
    ]
    keys = [  # a green screen in a clip with round corners and a shadow, a blue one in a picture, white in a see-through clip that repeats
        layer('ly_green01', 'm_wide', start=1, duration=6, width=80, key=True, key_color='#14dc28', radius=20, shadow=40),
        layer('ly_blue001', 'm_logo', start=1, duration=6, width=30, key=True, key_color='#1030e0', key_strength=60, filter='warm'),
        layer('ly_white01', 'm_see', start=2, duration=9, width=30, key=True, key_color='#ffffff', key_soft=0, loop=True, radius=50),
        layer('ly_seethr1', 'm_see', start=2, duration=2, source_start=1),
    ]
    marks = [dict(t=0.5, x=20, y=30, width=30, rotation=0), dict(t=3, x=70, y=60, width=80, rotation=-170), dict(t=4, x=70, y=60, width=80, rotation=170)]
    motion = [  # marks with a border and a shadow, a slide in and a pop out, a clip at half speed, one that repeats at double speed, and a blur box that follows
        layer('ly_glides1', 'm_tall', start=1, duration=6, width=40, border=1, shadow=50, radius=20, points=marks),
        layer('ly_slides1', 'm_logo', start=1, duration=6, width=20, rotation=15, enter='left', leave='pop', leave_time=.8),
        layer('ly_slow001', 'm_talk', start=2, duration=9, width=30, speed=.4, source_start=1, muted=False),
        layer('ly_fast001', 'm_wide', start=2, duration=9, width=30, speed=2, loop=True, source_start=1, blend='screen', enter='zoom'),
        dict(id='ly_blur001', kind='blur', media=None, start=2, duration=9, width=30, height=12, radius=50, opacity=.9, points=marks),
    ]
    levels = [dict(asset='background', duration=4, volume=.4), dict(asset='clip_a', duration=5, muted=True), dict(asset='clip_a', duration=6)]
    return [
        dict(settings={**base, 'ducking': True, 'sequence_transition': 'dissolve'}, assets=clips, source_duration=40,
             keywords=dict(background_has_audio=True), layers=[]),
        dict(settings={**base, 'loop': False, 'offset': 2, 'background_speed': 1.5}, assets=clips, source_duration=40,
             keywords=dict(background_has_audio=True, quality='draft', output_size=[406, 720]), layers=[]),
        dict(settings=dict(end=30, loop=False), assets=plain, source_duration=30, keywords={}, layers=stack),
        dict(settings=dict(end=30, loop=False, shape='landscape', zoom=.08, video_filter='noir'),
             assets={**plain, 'music': dict(file='music.mp3', kind='audio', name='Music')},
             source_duration=30, keywords=dict(fps=60, output_size=[3840, 2160]), layers=stack[:3]),
        dict(settings=dict(end=30, loop=False), assets=plain, source_duration=30, keywords={}, layers=sounds),
        dict(settings=dict(end=30, loop=False), assets=plain, source_duration=30, keywords={}, layers=looks),
        dict(settings=dict(end=30, loop=False), assets=plain, source_duration=30, keywords={}, layers=keys),
        dict(settings=dict(end=30, loop=False), assets=plain, source_duration=30, keywords={}, layers=motion),
        dict(settings=dict(end=20, color='#3070c0'), assets=dict(audio=clips['audio']), source_duration=40, keywords=dict(matrix='bt709'), layers=[]),
        dict(settings=dict(end=20, fit='fit', sequence=[dict(asset='clip_p', duration=4), dict(asset='clip_a', duration=5)]), source_duration=40,
             assets={**clips, 'clip_p': dict(file='clip_p.png', kind='image', name='Picture')}, keywords=dict(matrix='bt709'), layers=[]),
        dict(settings=dict(end=30, loop=False, rest='color', background_volume=.5, sequence=[dict(asset='clip_a', duration=4, source_start=2), dict(asset='clip_b', duration=5)]),
             assets=clips, source_duration=40, keywords=dict(matrix='bt709', background_has_audio=True), layers=[]),  # clips on a song; the rest stays open
        dict(settings={**base, 'end': 30}, assets=clips, source_duration=40, keywords=dict(matrix='bt709'), layers=[]),  # clips only: nothing is named
        dict(settings={**base, 'end': 30, 'sequence': levels}, assets={**clips, 'music': dict(file='music.mp3', kind='audio', name='Music')},
             source_duration=40, keywords=dict(background_has_audio=True), layers=sounds[1:3]),
    ]


def cases(seed, count, composition):
    """``count`` valid cases; a draw the validator or scheduler rejects is skipped, as the app would refuse it."""
    rng = random.Random(seed)
    found = []
    while len(found) < count:
        case = make_case(rng)
        try:
            case['expected'] = render(composition, case)
        except ValueError:
            continue
        found.append(case)
    for case in hand_picked():
        case['expected'] = render(composition, case)
        found.append(case)
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--count', type=int, default=60)
    parser.add_argument('--seed', type=int, default=20261229)
    parser.add_argument('--out', type=Path, default=ROOT / 'tests' / 'fixtures' / 'render_args_golden.json')
    options = parser.parse_args()
    import creator_composition
    found = cases(options.seed, options.count, creator_composition)
    options.out.parent.mkdir(parents=True, exist_ok=True)
    recorded = dict(seed=options.seed, layer_files=LAYER_FILES, cases=found)
    options.out.write_text(json.dumps(recorded, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
    print(f'{len(found)} cases written to {options.out}')


if __name__ == '__main__':
    main()
