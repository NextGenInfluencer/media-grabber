"""Captions Studio v5: storyboard bridge, disk hygiene, preview/export parity and rendering."""
import tests._isolation  # Must precede application imports.
import inspect
import io
import json
import re
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import captions
import captions_layer_media
import captions_live
import imageio_ffmpeg
import numpy as np
from PIL import Image

from assets import hwaccel
import composition_render
import creator_composition
import media_export
from captions import ANIM, DEFAULT_STYLE, adopt_composition_visualizer, ass_text, prune_renders
from tests import test_captions

ROOT = Path(__file__).resolve().parents[1]


def make_clip(path, seconds=1, color='red'):
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-y', '-f', 'lavfi', '-i', f'color={color}:size=160x120:rate=10',
                    '-t', str(seconds), '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(path)], capture_output=True, check=True)


class DiskHygieneTests(unittest.TestCase):
    def test_prune_keeps_referenced_renders_last_three_checks_and_user_media(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            names = ['original.mp4', 'song.wav', 'background.png', 'asset_' + 'a' * 32 + '.mp4', 'preview.mp4',
                     'composition_aaaaaaaaaaaa.mp4', 'preview_aaaaaaaaaaaa.mp4',      # two applies ago
                     'composition_bbbbbbbbbbbb.mp4', 'preview_bbbbbbbbbbbb.mp4',      # restore point
                     'composition_cccccccccccc.mp4', 'preview_cccccccccccc.mp4',      # current
                     'captioned_dddddddddddd.mp4', 'composition_notes.mp4', 'project.json']
            checks = [f'check_{c * 12}.mp4' for c in '12345']
            for name in names + checks:
                (folder / name).write_bytes(b'x')
            project = dict(source='composition_cccccccccccc.mp4', preview='preview_cccccccccccc.mp4',
                           composition_backup=dict(source='composition_bbbbbbbbbbbb.mp4', preview='preview_bbbbbbbbbbbb.mp4'),
                           exports=[checks[0], 'captioned_dddddddddddd.mp4', *checks[1:]], last_render=checks[-1])
            removed = prune_renders(project, folder)
            self.assertEqual(sorted(removed), sorted(['composition_aaaaaaaaaaaa.mp4', 'preview_aaaaaaaaaaaa.mp4', *checks[:2]]))
            self.assertEqual(project['exports'], ['captioned_dddddddddddd.mp4', *checks[2:]])
            remaining = {p.name for p in folder.iterdir()}
            for name in names:
                if name not in removed:
                    self.assertIn(name, remaining)
            self.assertEqual(prune_renders(project, folder), [])


class PreviewExportParityTests(unittest.TestCase):
    def test_editor_loads_the_layer_sums_before_the_editor_and_at_the_same_version(self):
        html = (ROOT / 'templates' / 'captions.html').read_text(encoding='utf-8')
        scripts = re.findall(r'<script src="/static/(captions\w*\.js)\?v=([\d.]+)" defer>', html)
        self.assertEqual([name for name, _ in scripts], ['captions_layers.js', 'captions_colour.js', 'captions_sound.js', 'captions_person.js', 'captions_curve.js', 'captions_crop.js', 'captions_framing.js', 'captions_player.js', 'captions_better.js', 'captions_layer_key.js', 'captions_titles.js', 'captions_drawing.js', 'captions_follow.js', 'captions_layer_editor.js', 'captions_colour_panel.js', 'captions_layout.js', 'captions_toolbar.js', 'captions_undo.js', 'captions.js'],
                         'The editor uses the layer sums, the layer editor and the toolbar as it starts')
        self.assertEqual(len({version for _, version in scripts}), 1, 'One version for all of them, so a window never mixes an old and a new one')

    def test_the_page_has_every_element_the_layer_editor_reaches_for(self):
        html = (ROOT / 'templates' / 'captions.html').read_text(encoding='utf-8')
        script = (ROOT / 'static' / 'captions_layer_editor.js').read_text(encoding='utf-8')
        # Named one by one, and the boxes of the panel, which the script lists with the number each one shows.
        wanted = set(re.findall(r"\$\('(\w+)'\)", script)) | set(re.findall(r"(layer_\w+): \{key:", script))
        self.assertGreater(len(wanted), 25)
        self.assertEqual(sorted(name for name in wanted if f'id="{name}"' not in html), [])
        self.assertEqual(len(re.findall(r'class="grip" data-corner="(?:nw|ne|sw|se)"', html)), 4, 'One corner to drag at each corner of the frame')
        self.assertIn('id="toolbar"', html)
        self.assertIn('data-dock-pane="layer"', html)

    def test_picture_on_top_is_gone_from_the_page_and_layers_took_its_place(self):
        for name in ('templates/captions.html', 'static/captions.js', 'static/captions.css'):
            self.assertNotIn('broll', (ROOT / name).read_text(encoding='utf-8').lower(), name)

    def test_animation_constants_are_shared_by_preview_and_export(self):
        shared = json.loads((ROOT / 'static' / 'anim_constants.json').read_text(encoding='utf-8'))
        self.assertEqual(ANIM, shared)
        result = subprocess.run(['node', '-e', 'console.log(JSON.stringify(require("./static/captions.js").ANIM_DEFAULTS))'],
                                cwd=ROOT, capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(result.stdout), shared, 'Embedded JS fallback must equal anim_constants.json')
        source = (ROOT / 'static' / 'captions.js').read_text(encoding='utf-8')
        start = source.index('function drawCaption()')
        body = source[start:source.index('function drawTranslationReview(', start)]
        for legacy in ('0.32', '0.30', '0.55 + 0.59', '0.45 + 0.55', '* 0.05)', 'animElapsed/0.25'):
            self.assertNotIn(legacy, body, 'Single-line preview must use the shared export curves')

    def test_glow_is_a_halo_layer_under_sharp_text(self):
        cue = dict(start=0, end=1, text='Glow', words=[])
        style = {**DEFAULT_STYLE, 'glow': 6, 'highlight': '#ff0000', 'size': 12, 'outline': 0}
        script = ass_text(dict(cues=[cue], width=320, height=180, style=style))
        halos = [l for l in script.splitlines() if l.startswith('Dialogue: -1,') and ',Glow,' in l]
        texts = [l for l in script.splitlines() if l.startswith('Dialogue: 0,')]
        self.assertEqual(len(halos), 1)
        self.assertIn(r'\1a&HFF&\blur', halos[0])
        self.assertNotIn(r'\blur', texts[0])
        self.assertIn('Style: Glow,', script)

        def red_pixels(glow):
            with tempfile.TemporaryDirectory() as directory:
                Path(directory, 'c.ass').write_text(ass_text(dict(cues=[cue], width=320, height=180, style={**style, 'glow': glow})), encoding='utf-8')
                frame = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-v', 'error', '-f', 'lavfi', '-i',
                                        'color=black:size=320x180:rate=10:duration=0.5', '-vf', 'ass=c.ass', '-frames:v', '1', '-ss', '0.3',
                                        '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-'], cwd=directory, capture_output=True, check=True, timeout=30).stdout
            return sum(1 for i in range(0, len(frame), 3) if frame[i] > 60 and frame[i + 1] < 40 and frame[i + 2] < 40)
        self.assertEqual(red_pixels(0), 0)
        self.assertGreater(red_pixels(6), 200, 'Glow renders as a visible highlight halo')

    def test_background_captions_use_the_shared_rounded_layout(self):
        cue = dict(start=0, end=1, text='Boxed line', words=[])
        script = ass_text(dict(cues=[cue], width=1080, height=1920, style={**DEFAULT_STYLE, 'background': True}))
        self.assertIn('Style: Row0,', script)
        self.assertTrue(any(l.startswith('Dialogue: -1,') and r'\p1' in l and r'\c&H140C0A&' in l for l in script.splitlines()))

    def test_single_visualizer(self):
        project = dict(style=dict(DEFAULT_STYLE), studio=dict(settings=dict(visualizer=True, visualizer_style='spectrum', visualizer_color='#00ff00')))
        adopt_composition_visualizer(project)
        self.assertTrue(project['style']['visualizer'])
        self.assertEqual(project['style']['visualizer_color'], '#00ff00')
        self.assertFalse(project['studio']['settings']['visualizer'])
        html = (ROOT / 'templates' / 'captions.html').read_text(encoding='utf-8')
        self.assertNotIn('comp_visualizer', html)
        self.assertIn('Animated bars', html)
        self.assertNotIn('Spectrum EQ', html)
        source = (ROOT / 'static' / 'captions.js').read_text(encoding='utf-8')
        keys = source[source.index('const compositionKeys='):source.index('function fillComposition')]
        self.assertNotIn('visualizer', keys)

    def test_futuristic_styles_word_box_bounce_blur_and_visualizer_parity(self):
        from captions import layout_rows, validate_edit, visualizer_bars
        cue = dict(
            start=0.0, end=2.0, text='Kinetic viral pill',
            words=[
                dict(start=0.0, end=0.6, text='Kinetic'),
                dict(start=0.6, end=1.2, text='viral'),
                dict(start=1.2, end=2.0, text='pill'),
            ],
        )
        style = {
            **DEFAULT_STYLE,
            'outline_color': '#112233',
            'shadow': 3,
            'shadow_color': '#445566',
            'background': True,
            'background_color': '#abcdef',
            'background_opacity': 50,
            'word_box': True,
            'word_pop': True,
            'karaoke': True,
            'animation': 'bounce',
            'highlight': '#ffdc55',
            'visualizer': True,
            'visualizer_style': 'mirror',
        }
        checked = validate_edit(dict(cues=[cue], style=style), 5.0)
        self.assertEqual(checked['style']['outline_color'], '#112233')
        self.assertTrue(checked['style']['word_box'])
        self.assertEqual(checked['style']['visualizer_style'], 'mirror')

        # Ensure layout_rows word_boxes never mutates row['words'] dicts.
        rows = layout_rows(cue, style, 1080, 1920)
        self.assertTrue(rows and 'word_boxes' in rows[0])
        self.assertEqual([set(w.keys()) for w in rows[0]['words']], [{'start', 'end', 'text'}] * 3)

        bounce_ass = ass_text(dict(cues=[cue], width=1080, height=1920, duration=3.0, peaks=[0.2, 0.8, 0.5], style=style))
        self.assertIn('332211', bounce_ass)
        self.assertIn('665544', bounce_ass)
        self.assertIn('EFCDAB', bounce_ass)
        self.assertIn(r'\fscx112\fscy112', bounce_ass)
        self.assertIn(r'\alpha&H18&\p1', bounce_ass)

        blur_ass = ass_text(dict(cues=[cue], width=1080, height=1920, duration=3.0, style={**style, 'animation': 'blur_in', 'word_box': False}))
        self.assertIn(r'\blur', blur_ass)

        # Verify Python and Node visualizer_bars parity for mirror and pulse.
        peaks = [0.1, 0.5, 0.9, 0.3, 0.7]
        for vstyle, vpos in (('mirror', 'center'), ('pulse', 'bottom')):
            st = {**DEFAULT_STYLE, 'visualizer_style': vstyle, 'visualizer_position': vpos, 'visualizer_height': 20, 'visualizer_sensitivity': 1.2}
            py_bars = [list(r) for r in visualizer_bars(peaks, 4.0, 1.5, 640, 360, st)]
            js_cmd = f"const {{visualizerBars}}=require('./static/captions.js');console.log(JSON.stringify(visualizerBars({json.dumps(peaks)},4,1.5,640,360,{json.dumps(st)})));"
            js_res = subprocess.run(['node', '-e', js_cmd], cwd=ROOT, capture_output=True, text=True, check=True)
            self.assertEqual(json.loads(js_res.stdout), py_bars, f'{vstyle} bars must match between Python and JS')


class RenderingTests(unittest.TestCase):
    setUp = test_captions.CaptionWorkflowTests.setUp
    tearDown = test_captions.CaptionWorkflowTests.tearDown
    wait = test_captions.CaptionWorkflowTests.wait
    j = test_captions.CaptionWorkflowTests.j
    karaoke_project = test_captions.CaptionWorkflowTests.karaoke_project

    def white_pixels(self, video, at):
        frame = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-v', 'error', '-ss', str(at), '-i', str(video), '-frames:v', '1',
                                '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-'], capture_output=True, check=True, timeout=30).stdout
        self.assertTrue(frame)
        return sum(1 for i in range(0, len(frame), 3) if min(frame[i], frame[i + 1], frame[i + 2]) > 200)

    def frame_size(self, video):
        capture = cv2.VideoCapture(str(video))
        try:
            return int(capture.get(cv2.CAP_PROP_FRAME_WIDTH)), int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
        finally:
            capture.release()

    def test_a_change_is_there_at_once_without_a_new_video_and_the_export_is_full_size(self):
        pid, project = self.karaoke_project()
        folder = self.root / 'library' / 'Caption Projects' / pid
        for shape, full in (('portrait', (1080, 1920)), ('landscape', (1920, 1080))):
            with self.subTest(shape=shape):
                settings = {**project['studio']['settings'], 'shape': shape}
                response = self.client.post(f'/api/captions/{pid}/composition', data=dict(revision=project['revision'], settings=json.dumps(settings)))
                self.assertEqual(response.status_code, 200, response.json)
                project = response.json
                self.assertEqual((project['source'], project['live'], project['state']), ('original.mp4', True, 'ready'))
                self.assertFalse(list(folder.glob('composition_*.mp4')), 'No video is made')
                self.assertEqual((project['width'], project['height']), full)
                self.assertEqual(project['studio']['assets']['background']['view'], 'preview.mp4')
        self.assertEqual(self.client.post(f'/api/captions/{pid}/render', json={'preview': True, 'force_cpu': True}).status_code, 202)
        rendered = self.wait(pid)
        self.assertEqual(self.frame_size(folder / rendered['last_render']), (1920, 1080), 'The export is built from the original media')

    def test_a_change_that_fails_leaves_the_project_as_it_was(self):
        pid, before = self.karaoke_project()
        with patch('clip_follow.follow', side_effect=ValueError('The captions could not be moved.')):
            response = self.client.post(f'/api/captions/{pid}/composition', data=dict(revision=before['revision'], settings=json.dumps(before['studio']['settings'])))
        self.assertEqual((response.status_code, response.json['error']), (400, 'The captions could not be moved.'))
        after = self.client.get('/api/captions/' + pid).json
        for key in ('source', 'studio', 'cues', 'duration', 'peaks', 'revision', 'state'):
            self.assertEqual(after[key], before[key], key)

    def test_a_clip_moved_in_front_of_the_own_video_leaves_the_own_video_in_place(self):
        pid, project = self.karaoke_project()
        picture = io.BytesIO()
        Image.new('RGB', (64, 64), 'red').save(picture, 'PNG')

        def update(sequence, **files):
            settings = {**project['studio']['settings'], 'sequence': sequence}
            response = self.client.post(f'/api/captions/{pid}/composition', data=dict(revision=project['revision'], settings=json.dumps(settings), **files))
            self.assertIn(response.status_code, (200, 202), response.json)
            return self.wait(pid)

        project = update([dict(asset='background', duration=1), dict(upload_index=0, name='Red', duration=1)], clip_files=(io.BytesIO(picture.getvalue()), 'red.png'))
        own, red = project['studio']['settings']['sequence']
        for order in ([red, own], [own, red], [red, own]):
            project = update(order)
            shown = [project['studio']['assets'][clip['asset']]['file'] for clip in project['studio']['settings']['sequence']]
            self.assertEqual([name == 'original.mp4' for name in shown], [clip is own for clip in order])

    def duration(self, video):
        probe = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-i', str(video)], capture_output=True, text=True)
        h, m, s = re.search(r'Duration: (\d+):(\d+):([\d.]+)', probe.stderr).groups()
        return int(h) * 3600 + int(m) * 60 + float(s)

    def test_check_render_seeks_on_input_and_keeps_caption_timing(self):
        source = self.root / 'long.mp4'
        subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-y', '-f', 'lavfi', '-i', 'color=blue:size=320x240:rate=10', '-f', 'lavfi',
                        '-i', 'sine=frequency=440', '-t', '6', '-c:v', 'libx264', '-c:a', 'aac', str(source)], capture_output=True, check=True)
        pid = self.j(self.client.post('/api/captions', data={'video': (io.BytesIO(source.read_bytes()), 'long.mp4')}))['id']
        data = self.wait(pid)
        data['cues'] = [dict(start=3.0, end=4.0, text='HELLO', words=[])]
        data['style'] = {**data['style'], 'size': 12, 'position': 60}
        saved = self.j(self.client.put('/api/captions/' + pid, json=data))
        from assets import hwaccel
        with patch.object(hwaccel, 'run_render', wraps=hwaccel.run_render) as run_render:
            self.assertEqual(self.client.post(f'/api/captions/{pid}/render', json={'preview': True, 'start': 2.5, 'force_cpu': True}).status_code, 202)
            rendered = self.wait(pid)
        command = run_render.call_args.args[0]
        self.assertLess(command.index('-ss'), command.index('-i'), 'Check renders seek on the input')
        self.assertEqual(run_render.call_args.kwargs['runner'].__qualname__, 'progress_runner.<locals>.run',
                         'Renders stream FFmpeg -progress into the project status')
        video = self.root / 'library' / 'Caption Projects' / pid / rendered['last_render']
        self.assertAlmostEqual(self.duration(video), 3.5, delta=.25)
        self.assertEqual(self.white_pixels(video, .2), 0, 'Caption must not appear before its start (source 2.7 s)')
        self.assertGreater(self.white_pixels(video, 1.0), 50, 'Caption must appear at source 3.5 s')
        self.assertEqual(self.white_pixels(video, 2.0), 0, 'Caption must end at source 4.0 s')

    def test_shapes_of_the_frame_and_the_blurred_copy_around_a_whole_picture(self):
        """Every shape is exported in its size, the original shape follows the video, and around a whole picture lies its own blurred copy."""
        self.assertEqual([creator_composition.fitting_size(*size) for size in ((320, 240), (720, 1280), (3840, 1600), (1080, 1080))],
                         [[1440, 1080], [1080, 1920], [1920, 800], [1080, 1080]])
        wide = self.root / 'wide.mp4'
        subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-y', '-f', 'lavfi', '-i', 'color=red:size=320x180:rate=10', '-f', 'lavfi', '-i', 'sine=300',
                        '-t', '1', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(wide)], capture_output=True, check=True)
        pid = self.j(self.client.post('/api/captions', data={'video': (io.BytesIO(wide.read_bytes()), 'wide.mp4')}))['id']
        project = self.wait(pid)
        for shape, size in (('original', (1920, 1080)), ('tall', (1080, 1440)), ('classic', (1440, 1080))):
            settings = {**project['studio']['settings'], 'shape': shape, 'fit': 'blur', 'color': '#0000ff'}
            answer = self.client.post(f'/api/captions/{pid}/composition', data={'revision': project['revision'], 'settings': json.dumps(settings)})
            self.assertIn(answer.status_code, (200, 202), answer.data)
            project = self.wait(pid)
            self.assertEqual((project['width'], project['height']), size, shape)
        self.assertNotIn('own_size', project['studio']['settings'], 'Only the original shape needs a size of its own')
        self.client.post(f'/api/captions/{pid}/render', json={'preview': True, 'start': 0})
        project = self.wait(pid)
        capture = cv2.VideoCapture(str(self.root / 'library' / 'Caption Projects' / pid / project['last_render']))
        ok, frame = capture.read()
        capture.release()
        self.assertTrue(ok)
        for y in (0.03, 0.5, 0.97):  # red above, in and below the picture, where the plain colour would be blue
            blue, _, red = frame[int(frame.shape[0] * y), frame.shape[1] // 2]
            self.assertTrue(red > 200 and blue < 40, (y, red, blue))

    def test_a_clip_gets_small_pictures_for_the_timeline(self):
        """One picture with 60 frames side by side, made once, and nothing for a clip that is not there."""
        from PIL import Image
        pid = self.j(self.client.post('/api/captions', data={'video': (io.BytesIO(self.source.read_bytes()), 'clip.mp4')}))['id']
        self.wait(pid)
        answer = self.client.get(f'/api/captions/{pid}/strip/background')
        self.assertEqual((answer.status_code, answer.mimetype), (200, 'image/jpeg'))
        self.assertAlmostEqual(float(answer.headers['X-Clip-Length']), 2, delta=.2)
        width, height = Image.open(io.BytesIO(answer.data)).size
        answer.close()
        self.assertEqual((width % captions_live.STRIP_CELLS, height), (0, 80))
        folder = self.root / 'library' / 'Caption Projects' / pid
        made = list(folder.glob('strip_*.jpg'))
        self.assertEqual(len(made), 1)
        with patch('captions_live.os.replace', side_effect=AssertionError('It was made again')):
            self.client.get(f'/api/captions/{pid}/strip/background').close()
        for name in ('nothing', 'music'):
            self.assertEqual(self.client.get(f'/api/captions/{pid}/strip/{name}').status_code, 404, name)

    def test_composition_check_render_after_five_seconds_is_not_empty(self):
        audio = self.root / 'song.wav'
        subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-y', '-f', 'lavfi', '-i', 'sine=frequency=330', '-t', '7', str(audio)], capture_output=True, check=True)
        pid = self.j(self.client.post('/api/captions', data={'audio': (io.BytesIO(audio.read_bytes()), 'song.wav'), 'shape': 'square', 'color': '#102040'}))['id']
        data = self.wait(pid)
        data['cues'] = [dict(start=6.0, end=6.8, text='LATE', words=[])]
        data['style'] = {**data['style'], 'size': 12, 'position': 60}
        self.j(self.client.put('/api/captions/' + pid, json=data))
        self.assertEqual(self.client.post(f'/api/captions/{pid}/render', json={'preview': True, 'start': 5.5, 'quality': 'draft', 'force_cpu': True}).status_code, 202)
        rendered = self.wait(pid)
        video = self.root / 'library' / 'Caption Projects' / pid / rendered['last_render']
        self.assertAlmostEqual(self.duration(video), 1.5, delta=.3)
        self.assertEqual(self.white_pixels(video, .2), 0)
        self.assertGreater(self.white_pixels(video, .9), 50)

    def test_a_video_with_very_many_clips_is_exported_in_parts_that_nobody_notices(self):
        pid, project = self.karaoke_project()
        folder = self.root / 'library' / 'Caption Projects' / pid
        project = self.j(self.client.put('/api/captions/' + pid, json={**project, 'cues': []}))
        clips = [dict(asset='background', duration=0.31, source_start=begin, speed=1.0, linked=True) for begin in (1.2, 0.4, 1.5, 0.1, 0.9, 1.1, 0.0, 1.4)]
        response = self.client.post(f'/api/captions/{pid}/composition', data=dict(revision=project['revision'], settings=json.dumps({**project['studio']['settings'], 'sequence': clips, 'loop': False})))
        self.assertLess(response.status_code, 300, response.json)
        project = self.wait(pid)
        project['cues'] = [dict(start=0.2, end=2.3, text='HELLO', words=[])]
        project = self.j(self.client.put('/api/captions/' + pid, json=project))

        def export():
            self.assertEqual(self.client.post(f'/api/captions/{pid}/render', json={'quality': 'draft', 'force_cpu': True}).status_code, 202)
            video = folder / self.wait(pid)['last_render']
            raw = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-v', 'error', '-i', str(video), '-vf', 'extractplanes=y', '-f', 'rawvideo', '-'], capture_output=True, check=True).stdout
            sound = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-v', 'error', '-i', str(video), '-f', 's16le', '-ac', '1', '-'], capture_output=True, check=True).stdout
            return np.frombuffer(raw, np.uint8).reshape(-1, 720 * 406).astype(int), np.frombuffer(sound, '<i2').astype(int), self.duration(video)
        whole = export()

        def alike(parts):
            self.assertEqual(len(whole[0]), len(parts[0]))
            self.assertLess(np.abs(whole[0] - parts[0]).mean(axis=1).max(), 3, 'every picture is where it was')
            self.assertEqual(len(whole[1]), len(parts[1]))
            self.assertLess(np.abs(whole[1] - parts[1]).mean(), 60)
            self.assertAlmostEqual(whole[2], parts[2], delta=0.01)
            self.assertEqual([path.name for path in folder.glob('.working_*')], [], 'The parts are gone')
        # Three stretches at the same time, as a strong PC does with a long video. The graphics card refuses one of them at first.
        real, made = hwaccel.run_render, []

        def refusing(command, **more):
            result = real(command, **more)
            part = re.search(r'captioned_[0-9a-f]+_(\d)\.mp4$', command[-1])
            if part:
                made.append(int(part[1]))
                result.video_encoder = 'libx264' if made.count(1) == 1 and part[1] == '1' else 'h264_nvenc'
            return result
        with patch.object(composition_render, 'at_once', return_value=3), patch.object(hwaccel, 'run_render', side_effect=refusing):
            alike(export())
        self.assertEqual(sorted(made), [0, 1, 1, 2])
        with patch.object(composition_render, 'ROOM', 1), patch.object(composition_render, 'sound_args', side_effect=composition_render.sound_args) as sound:
            parts = export()
        self.assertTrue(sound.called, 'it was made in parts')
        alike(parts)

        # When one stretch fails, or the person stops the export, the others stop too and nothing stays behind.
        def failing(command, **more):
            if re.search(r'captioned_[0-9a-f]+_1\.mp4$', command[-1]):
                return SimpleNamespace(returncode=1, stderr=b'No space left on device')
            return real(command, **more)
        with patch.object(composition_render, 'at_once', return_value=3), patch.object(hwaccel, 'run_render', side_effect=failing):
            self.assertEqual(self.client.post(f'/api/captions/{pid}/render', json={'quality': 'draft', 'force_cpu': True}).status_code, 202)
            self.assertEqual(self.wait(pid, 'error')['status'], media_export.NO_SPACE)
        self.assertEqual([path.name for path in folder.glob('.working_*')], [])

    def test_how_many_stretches_are_drawn_at_once(self):
        for cores, free, size, wanted in ((16, 12e9, (1080, 1920), 3), (16, 7e9, (1080, 1920), 2), (16, 12e9, (2160, 3840), 1), (4, 12e9, (1080, 1920), 1), (2, 1e9, (1080, 1920), 1), (12, None, (1080, 1920), 3)):
            with patch.object(composition_render.os, 'cpu_count', return_value=cores), patch.object(composition_render, '_free_memory', return_value=free):
                self.assertEqual(composition_render.at_once(size, 60), wanted, (cores, free, size))
                self.assertEqual(composition_render.at_once(size, 20), 1, 'not worth it')
        self.assertGreater(composition_render._free_memory() or 1e9, 1e8)

    GREEN = 60, 180, 70

    def test_parts_are_made_once_and_keep_their_colours_whatever_the_clips_say_about_theirs(self):
        ff = imageio_ffmpeg.get_ffmpeg_exe()
        for name, matrix, marks in (('named', 'bt709', 'colorspace=bt709:color_primaries=bt709:color_trc=bt709'), ('plain', 'bt709', 'colorspace=unknown:color_primaries=unknown:color_trc=unknown'),
                                    ('older', 'smpte170m', 'colorspace=smpte170m:color_primaries=smpte170m:color_trc=smpte170m')):
            subprocess.run([ff, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=0x%02x%02x%02x:s=406x720:r=30:d=2,format=gbrp' % self.GREEN, '-vf', f'scale=out_color_matrix={matrix}:out_range=tv,format=yuv420p,setparams=range=tv:{marks}',
                            '-c:v', 'libx264', '-preset', 'ultrafast', str(self.root / f'{name}.mp4')], check=True)
        subprocess.run([ff, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=frequency=330', '-t', '6', str(self.root / 'song.wav')], check=True)
        Image.new('RGB', (64, 64), 'black').save(self.root / 'black.jpg')
        for used in (('named', 'plain'), ('plain', 'older'), ('older', 'named')):
            with self.subTest(used):
                pid = self.j(self.client.post('/api/captions', data={'audio': (io.BytesIO((self.root / 'song.wav').read_bytes()), 'song.wav'), 'shape': 'portrait', 'color': '#102040'}))['id']
                project = self.wait(pid)
                for files in ([(io.BytesIO((self.root / f'{name}.mp4').read_bytes()), f'{name}.mp4') for name in used], []):
                    known = [clip['asset'] for clip in project['studio']['settings']['sequence']]
                    clips = [dict(duration=0.75, source_start=0, speed=1, **(dict(asset=known[number % 2]) if known else dict(upload_index=number))) for number in range(8 if known else 2)]
                    settings = {**project['studio']['settings'], 'sequence': clips, 'loop': True, 'sequence_transition': 'fade', 'sequence_transition_duration': 0.3}
                    response = self.client.post(f'/api/captions/{pid}/composition', data=dict(revision=project['revision'], settings=json.dumps(settings), clip_files=files))
                    self.assertLess(response.status_code, 300, response.json)
                    project = self.wait(pid)
                self.assertLess(self.client.post(f'/api/captions/{pid}/layers', data=dict(revision=str(project['revision']), time='0', file=(io.BytesIO((self.root / 'black.jpg').read_bytes()), 'black.jpg'))).status_code, 300)
                project = self.wait(pid)
                layer = {**project['layers'][0], 'start': 0, 'duration': project['duration'], 'blend': 'screen'}  # black changes nothing
                self.j(self.client.put('/api/captions/' + pid, json={**project, 'layers': [layer]}))
                real, made = hwaccel.run_render, []
                with patch.object(composition_render, 'ROOM', 1), patch.object(hwaccel, 'run_render', side_effect=lambda command, **more: made.append(command[-1]) or real(command, **more)):
                    self.assertEqual(self.client.post(f'/api/captions/{pid}/render', json={'quality': 'draft', 'force_cpu': True}).status_code, 202)
                    done = self.wait(pid)
                self.assertEqual(len([name for name in made if re.search(r'captioned_[0-9a-f]+_\d+\.mp4$', name)]), 2, made)
                self.assertEqual(len(made), 4, 'Each part once, the sound and the join')
                video = self.root / 'library' / 'Caption Projects' / pid / done['last_render']
                line = captions_layer_media.video_line(video)[1]
                self.assertIn('(tv, bt709, progressive)', line)
                raw = subprocess.run([ff, '-v', 'error', '-i', str(video), '-vf', f"scale=16:16:in_color_matrix=bt709:in_range=tv,format=rgb24", '-f', 'rawvideo', '-'], capture_output=True, check=True).stdout
                colours = np.frombuffer(raw, np.uint8).reshape(-1, 256, 3).mean(axis=1)
                self.assertGreater(len(colours), 170)
                self.assertLess(np.abs(colours - self.GREEN).max(), 10, (line, colours[::15].round().tolist()))

    def test_parts_with_a_clip_that_starts_again_join_without_a_gap(self):
        ff = imageio_ffmpeg.get_ffmpeg_exe()
        subprocess.run([ff, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc=s=406x720:r=30:d=1', '-f', 'lavfi', '-i', 'sine=frequency=500:d=1.3', '-c:v', 'libx264', '-preset', 'ultrafast', '-c:a', 'aac', str(self.root / 'loud.mp4')], check=True)
        subprocess.run([ff, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=frequency=330', '-t', '6', str(self.root / 'song.wav')], check=True)
        pid = self.j(self.client.post('/api/captions', data={'audio': (io.BytesIO((self.root / 'song.wav').read_bytes()), 'song.wav'), 'shape': 'portrait', 'color': '#102040'}))['id']
        project = self.wait(pid)
        for files in ([(io.BytesIO((self.root / 'loud.mp4').read_bytes()), 'loud.mp4')], []):
            known = [clip['asset'] for clip in project['studio']['settings']['sequence']]
            clips = [dict(duration=3, source_start=0, speed=1, **(dict(asset=known[0]) if known else dict(upload_index=0))) for _ in range(2 if known else 1)]
            settings = {**project['studio']['settings'], 'sequence': clips, 'loop': True, 'background_volume': 0.5}
            self.assertLess(self.client.post(f'/api/captions/{pid}/composition', data=dict(revision=project['revision'], settings=json.dumps(settings), clip_files=files)).status_code, 300)
            project = self.wait(pid)
        real, made = hwaccel.run_render, []

        def run(command, **more):
            made.append(command)
            if refuse and '[beside]' in command:
                return refuse.pop()
            return real(command, **more)
        for refuse in ([], [SimpleNamespace(returncode=1, stderr=b'Resource temporarily unavailable')]):  # the second time it is too much for the PC at first
            made.clear()
            with patch.object(composition_render, 'at_once', return_value=2), patch.object(hwaccel, 'run_render', side_effect=run):
                self.assertEqual(self.client.post(f'/api/captions/{pid}/render', json={'quality': 'draft', 'force_cpu': True}).status_code, 202)
                done = self.wait(pid)
            self.assertIn(sum('[beside]' in command for command in made), (2,) if len(made) == 4 else (3, 4), 'picture and sound are read together')
        self.assertGreater(len(made), 4, 'one after the other when together did not work')
        video = self.root / 'library' / 'Caption Projects' / pid / done['last_render']
        listed = subprocess.run([ff, '-v', 'error', '-i', str(video), '-map', '0:v', '-c', 'copy', '-f', 'framecrc', '-'], capture_output=True, text=True, check=True).stdout
        times = sorted(int(line.split(',')[2]) for line in listed.splitlines() if not line.startswith('#'))
        self.assertEqual((len(times), times[0], set(np.diff(times).tolist())), (180, 0, {3000}))

    def test_when_the_video_engine_fails_the_person_reads_plain_words(self):
        pid, project = self.karaoke_project()
        for said, told in ((b'[Parsed_ass_3 @ 000001] Error while filtering: Invalid argument', captions.VIDEO_STOPPED), (b'av_interleaved_write_frame(): No space left on device', media_export.NO_SPACE)):
            with patch.object(hwaccel, 'run_render', return_value=SimpleNamespace(returncode=1, stderr=said)):
                self.assertEqual(self.client.post(f'/api/captions/{pid}/render', json={'quality': 'draft'}).status_code, 202)
                self.assertEqual(self.wait(pid, 'error')['status'], told)

    def test_stop_cancels_only_this_projects_job(self):
        pid_a, a = self.karaoke_project()
        pid_b, b = self.karaoke_project()
        entered, release = threading.Event(), threading.Event()
        result = {'segments': [{'words': [dict(word='Γεια', start=.05, end=.3), dict(word=' σου', start=.4, end=.7)]}]}

        def blocked(*args):
            entered.set()
            release.wait(5)
            return result
        with patch('captions.asr.align_words', side_effect=blocked):
            self.client.post(f'/api/captions/{pid_a}/karaoke', json={'revision': a['revision'], 'index': 1, 'language': 'el'})
            try:
                self.assertTrue(entered.wait(5))
                other = self.j(self.client.post(f'/api/captions/{pid_b}/cancel', json={}))
                self.assertFalse(other['cancelled'])
                self.assertEqual(self.j(self.client.get('/api/captions/' + pid_a))['state'], 'busy')
                stopped = self.j(self.client.post(f'/api/captions/{pid_a}/cancel', json={}))
                self.assertTrue(stopped['cancelled'])
            finally:
                release.set()
            cancelled = self.wait(pid_a, 'error')
        self.assertIn('Cancelled', cancelled['status'])
        self.assertEqual(cancelled['cues'], a['cues'])
        self.assertEqual(self.j(self.client.get('/api/captions/' + pid_b))['state'], 'ready')
        self.assertFalse(self.j(self.client.post(f'/api/captions/{pid_a}/cancel', json={}))['cancelled'])


class RenderHelperTests(unittest.TestCase):
    def test_progress_runner_streams_encoded_seconds(self):
        from captions import progress_runner
        seen = []
        command = [imageio_ffmpeg.get_ffmpeg_exe(), '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc=d=2:s=64x64:r=10', '-f', 'null', '-']
        result = progress_runner(seen.append)(command, cwd=None, capture_output=True)
        self.assertEqual(result.returncode, 0)
        self.assertTrue(seen)
        self.assertEqual(seen, sorted(seen))
        self.assertGreaterEqual(seen[-1], 1.5)

    def test_fonts_copy_only_when_changed_and_dead_code_removed(self):
        from captions import match_lyrics_to_transcription, sync_file
        with tempfile.TemporaryDirectory() as directory:
            source, target = Path(directory, 'a.ttf'), Path(directory, 'b.ttf')
            source.write_bytes(b'font')
            self.assertTrue(sync_file(source, target))
            self.assertFalse(sync_file(source, target))
            source.write_bytes(b'font v2')
            self.assertTrue(sync_file(source, target))
            self.assertEqual(target.read_bytes(), b'font v2')
        self.assertEqual(list(inspect.signature(match_lyrics_to_transcription).parameters), ['cues', 'lyrics', 'duration'])
        source_code = (ROOT / 'captions.py').read_text(encoding='utf-8')
        self.assertNotIn('subprocess.run(', source_code, 'All captions processes go through the cancellable job runner')
        js = (ROOT / 'static' / 'captions.js').read_text(encoding='utf-8')
        self.assertNotIn('/api/cancel_all', js)


class StoryboardBridgeTests(unittest.TestCase):
    setUp = test_captions.CaptionWorkflowTests.setUp
    tearDown = test_captions.CaptionWorkflowTests.tearDown
    wait = test_captions.CaptionWorkflowTests.wait
    j = test_captions.CaptionWorkflowTests.j
    karaoke_project = test_captions.CaptionWorkflowTests.karaoke_project

    def test_multi_audio_composition_adds_music_track_without_replacing_primary_audio(self):
        pid, data = self.karaoke_project()
        orig_audio = data['studio']['assets']['audio']['file']
        with tempfile.TemporaryDirectory() as td:
            beat = Path(td) / 'beat.wav'
            subprocess.run([
                imageio_ffmpeg.get_ffmpeg_exe(), '-y', '-f', 'lavfi',
                '-i', 'sine=frequency=520:duration=2', '-ar', '44100', str(beat)
            ], capture_output=True, check=True)
            settings = {**data['studio']['settings'], 'music_volume': 0.4, 'music_offset': 0.5, 'music_ducking': True}
            resp = self.client.post(f'/api/captions/{pid}/composition', data={
                'revision': str(data['revision']),
                'settings': json.dumps(settings),
                'music': (io.BytesIO(beat.read_bytes()), 'beat.wav'),
                'clear_music': 'false',
            }, content_type='multipart/form-data')
            self.assertIn(resp.status_code, (200, 202), resp.data)
            after = self.wait(pid)
            self.assertEqual(after['state'], 'ready', after.get('status'))
            self.assertEqual(after['studio']['assets']['audio']['file'], orig_audio)
            self.assertIn('music', after['studio']['assets'])
            self.assertEqual([c['asset'] for c in after['studio']['tracks'][1]['clips']], ['audio', 'music'])

            # Clearing the added music track keeps primary audio intact
            clear_resp = self.client.post(f'/api/captions/{pid}/composition', data={
                'revision': str(after['revision']),
                'settings': json.dumps(after['studio']['settings']),
                'clear_music': 'true',
            }, content_type='multipart/form-data')
            self.assertIn(clear_resp.status_code, (200, 202), clear_resp.data)
            cleared = self.wait(pid)
            self.assertEqual(cleared['state'], 'ready', cleared.get('status'))
            self.assertEqual(cleared['studio']['assets']['audio']['file'], orig_audio)
            self.assertNotIn('music', cleared['studio']['assets'])
            self.assertEqual([c['asset'] for c in cleared['studio']['tracks'][1]['clips']], ['audio'])


if __name__ == '__main__':
    unittest.main()
