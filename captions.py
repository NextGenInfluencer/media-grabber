from assets import lyric_tracks, lyric_layout, lyric_fonts, lyric_match, romanize
"""Local caption projects, validated subtitle data and non-destructive rendering."""
import io
import hashlib
import copy
from collections.abc import Callable
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import re
import shutil
import statistics
import struct
import threading
import time
import urllib.parse
import uuid
import wave
import sys
import tempfile
from typing import Any

import unicodedata
from difflib import SequenceMatcher
from functools import lru_cache

import cv2
import imageio_ffmpeg
import numpy as np
from PIL import ImageFont
from flask import Blueprint, jsonify, request, send_file, render_template, session
import job_process as process
from ai_core import asr, catalog as ai_catalog, hardware as ai_hardware, llm as ai_llm, translate as ai_translate
from ai_core.errors import AIUnavailable, ConsentRequired, ModelMissing
import caption_layers
import captions_layer_media as layer_media
import creator_composition as composition_model
import face_track
import font_downloads
import hdr
import languages
import library_files
import media_export
import my_sounds
import own_subtitles
import person_mask

# rows: what the sing-along line and the translation have on their own (lyric_layout.ROW_KINDS).
DEFAULT_STYLE = dict(font='Arial', rows={}, size=5, color='#ffffff', highlight='#ffdc55',
                     outline=2, outline_color='#000000', shadow=0, shadow_color='#000000',
                     position=85, background=False, background_color='#0a0c14', background_opacity=78,
                     karaoke=False, cumulative=False, word_pop=False, word_box=False,
                     layout_enabled=False, line_spacing=1.2, letter_spacing=0, box_width=88, horizontal=50, alignment='center',
                     box_padding=1.2, box_radius=.3, track_mode='original', translation_language='en',
                     translation_size=3.5, translation_color='#dddddd', translation_gap=1.5, hide_duplicate_translation=True, romanize=False,
                     visualizer=False, visualizer_style='spectrum', visualizer_position='bottom',
                     visualizer_height=18, visualizer_sensitivity=1, visualizer_color='#bba6ff',
                     animation='none', glow=0, greek_match=False, behind=False,
                     video_filter='none', vignette=False, film_grain=0, sharpen=0, chromatic=0,
                     noise_cancel=False, voice_isolation=False, audio_effect='none')
SONG_FILES = {'.mp3', '.wav', '.m4a', '.flac', '.ogg'}
VIDEO_FILES = {'.mp4', '.mkv', '.mov', '.webm', '.avi', '.m4v'}
FONTS = {'Arial', 'Verdana', 'Georgia', 'Impact', 'Trebuchet MS'}
BUNDLED_FONTS = {
    'Oswald': 'Oswald[wght].ttf',
    'Lobster': 'Lobster-Regular.ttf',
    'Bangers': 'Bangers-Regular.ttf',
    'Montserrat': 'Montserrat[wght].ttf',
    'Roboto': 'Roboto[wdth,wght].ttf',
    'Noto Sans KR': 'NotoSansKR[wght].ttf',
    # One plain file per font, at the weight it is offered in (tools/make_caption_fonts.py). Every Greek letter:
    'TikTok Sans': 'TikTokSans-ExtraBold.ttf',
    'Geom': 'Geom-ExtraBold.ttf',
    'Geologica': 'Geologica-ExtraBold.ttf',
    'Commissioner': 'Commissioner-ExtraBold.ttf',
    'Moderustic': 'Moderustic-ExtraBold.ttf',
    'Sofia Sans Extra Condensed': 'SofiaSansExtraCondensed-ExtraBold.ttf',
    'Playpen Sans': 'PlaypenSans-ExtraBold.ttf',
    'Comic Relief': 'ComicRelief-Bold.ttf',
    # Korean. A rare letter block they leave out is drawn in Noto Sans KR.
    'Do Hyeon': 'DoHyeon-Regular.ttf',
    'Jua': 'Jua-Regular.ttf',
    'Bagel Fat One': 'BagelFatOne-Regular.ttf',
}
FONTS.update(BUNDLED_FONTS)
# Fonts the app draws with but does not offer: Korean for Impact, and Greek for the fonts that have none
# (assets/lyric_fonts.py decides when each one is used).
HELPER_FONTS = {
    'Black Han Sans': 'BlackHanSans-Regular.ttf',
    'Geom Light Greek': 'Geom-Light-Greek.ttf',
    'Sofia Sans Extra Condensed SemiBold Greek': 'SofiaSansExtraCondensed-SemiBold-Greek.ttf',
    'Playpen Sans SemiBold Greek': 'PlaypenSans-SemiBold-Greek.ttf',
    'Comic Relief Bold Greek': 'ComicRelief-Bold-Greek.ttf',
}
FONT_FILES = {**BUNDLED_FONTS, **HELPER_FONTS}
# A font of Windows. Noto Sans KR has only some Chinese characters, so a Chinese line would change its letters halfway.
CHINESE_FONT = 'Microsoft YaHei'
LONG_WORD = 12  # letters; shorter ones in very large letters are meant to be that large
HAN, KANA, KOREAN = re.compile(r'[\u3400-\u9fff]'), re.compile(r'[\u3040-\u30ff]'), re.compile(r'[\uac00-\ud7af]')
FONT_NAME = re.compile(r"\w[\w .&'+()-]{0,99}")
FONT_DIR = Path(__file__).resolve().parent / 'static' / 'fonts'
CUSTOM_FONT_DIR = Path(os.environ.get('MEDIA_GRABBER_DATA_DIR') or Path.home() / 'Documents' / 'Media Grabber') / 'Fonts'
CUSTOM_FONTS = {}
_fonts_changing = threading.Lock()


def listening_words(model, seconds):
    """What is said while a model listens, with about how long it takes. Measured on an RTX 3080, with the time to load the model."""
    if not model:
        return 'Listening to the sound…'
    if not ai_hardware.current_profile().startswith('gpu'):
        return f'Listening to the sound with {model}. Without a graphics card this can take as long as the video…'
    about = 12 + seconds * (0.03 if 'cohere' in model.lower() else 0.08)
    if about < 80:
        return f'Listening to the sound with {model}. It usually takes about {max(15, round(about / 5) * 5)} seconds…'
    return f'Listening to the sound with {model}. It usually takes about {max(2, round(about / 60))} minutes…'


def _speech_name():
    try:
        return asr.speech_model_name()
    except Exception:
        return None


def _whisper_name():
    try:
        return asr.whisper_model_name()
    except Exception:
        return None


def own_font(family, filename):
    """What the page needs to show a font of the Fonts folder. Without all Greek letters the export draws Greek in another font, and so does the page."""
    try:
        path = CUSTOM_FONT_DIR / filename
        greek = lyric_fonts.has_greek(str(path), path.stat().st_mtime_ns)
    except OSError:
        greek = True
    return dict(family=family, url=f'/api/captions/fonts/file/{filename}', greek=greek)


def refresh_custom_fonts():
    """Read the person's Fonts folder again. Other requests use the list meanwhile, so it is never empty on the way."""
    font_downloads.clear_leftovers(CUSTOM_FONT_DIR)
    with _fonts_changing:
        found = _fonts_in_folder()
        CUSTOM_FONTS.update(found)
        FONTS.update(found)
        for family in set(CUSTOM_FONTS) - set(found):
            del CUSTOM_FONTS[family]


def _fonts_in_folder():
    found = {}
    legacy = FONT_DIR / 'custom'
    if legacy.is_dir():
        for old in legacy.glob('*.*'):
            if old.suffix.lower() in ('.ttf', '.otf'):
                CUSTOM_FONT_DIR.mkdir(parents=True, exist_ok=True)
                target = CUSTOM_FONT_DIR / old.name
                if not target.exists():
                    shutil.copy2(old, target)
    if CUSTOM_FONT_DIR.is_dir():
        for font_file in CUSTOM_FONT_DIR.glob('*.*'):
            if font_file.suffix.lower() in ('.ttf', '.otf'):
                family = None
                try:
                    f = ImageFont.truetype(str(font_file), 32)
                    name_tuple = f.getname()
                    if name_tuple and name_tuple[0]:
                        family = str(name_tuple[0]).strip()
                except Exception:
                    pass
                if not family:
                    stem = font_file.stem
                    family = re.sub(r'[_\-]+', ' ', stem).strip()
                if family:
                    found[family] = font_file.name
    return found


refresh_custom_fonts()


WORD_TIME_TOLERANCE = 0.01  # seconds of edge drift absorbed when validating word timings
# Shared with static/captions.js so the live preview and the ASS export animate identically.
ANIM = json.loads((Path(__file__).resolve().parent / 'static' / 'anim_constants.json').read_text(encoding='utf-8'))


def entrance_scale(animation, elapsed):
    """Pop/zoom/bounce entrance scale in percent at ``elapsed`` seconds (100 once finished)."""
    spec = ANIM[animation]
    progress = min(1.0, max(0.0, elapsed) / spec['duration'])
    if 'peak_scale' in spec:
        peak_at = spec['peak_at']
        if progress <= peak_at:
            scale = spec['from_scale'] + (spec['peak_scale'] - spec['from_scale']) * (progress / peak_at)
        else:
            scale = spec['peak_scale'] + (1.0 - spec['peak_scale']) * ((progress - peak_at) / (1.0 - peak_at))
        return 100 * scale
    return 100 * (spec['from_scale'] + (1 - spec['from_scale']) * progress)


def _contrast_hex(hexcolor):
    """Return dark or white text color for crisp legibility over a highlight pill."""
    r = int(hexcolor[1:3], 16)
    g = int(hexcolor[3:5], 16)
    b = int(hexcolor[5:7], 16)
    return '#090a0f' if (0.299 * r + 0.587 * g + 0.114 * b) > 150 else '#ffffff'


def fade_opacity(instant, start, end):
    ramp = ANIM['fade']['duration']
    return max(0.0, min(1.0, (instant - start) / ramp, (end - instant) / ramp))


def rounded_rect_path(x, y, w, h, r):
    return (f'm {x+r} {y} l {x+w-r} {y} b {x+w} {y} {x+w} {y} {x+w} {y+r} l {x+w} {y+h-r} '
            f'b {x+w} {y+h} {x+w} {y+h} {x+w-r} {y+h} l {x+r} {y+h} b {x} {y+h} {x} {y+h} {x} {y+h-r} '
            f'l {x} {y+r} b {x} {y} {x} {y} {x+r} {y}')


def number(value, low, high):
    value = float(value)
    if not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f'Value must be between {low} and {high}.')
    return value


def clean_rows(rows, duration):
    """The checked looks of the sing-along line and the translation: only what each has on its own."""
    if not isinstance(rows, dict) or not set(rows) <= set(lyric_layout.ROW_KINDS):
        raise ValueError('Invalid line style override.')
    clean = {}
    for kind, look in rows.items():
        if not isinstance(look, dict) or not set(look) <= lyric_layout.ROW_KINDS[kind]:
            raise ValueError('Invalid line style override.')
        checked = validate_edit(dict(cues=[], style=look), duration)['style']
        if look:
            clean[kind] = {key: checked[key] for key in look}
    return clean


def validate_edit(data, duration):
    if not isinstance(data, dict):
        raise ValueError('Invalid project data.')
    cues = data.get('cues', [])
    if not isinstance(cues, list) or len(cues) > 5000:
        raise ValueError('Use at most 5,000 caption lines.')
    clean = []
    for cue in cues:
        if not isinstance(cue, dict) or not isinstance(cue.get('words', []), list):
            raise ValueError('Invalid caption data.')
        start, end = number(cue['start'], 0, duration), number(cue['end'], 0, duration)
        text = str(cue['text']).strip()
        if end <= start or not text or len(text) > 1000:
            raise ValueError('Each caption needs text and an end after its start (maximum 1,000 characters).')
        words = []
        previous = start
        for word in cue.get('words', []):
            if not isinstance(word, dict):
                raise ValueError('Invalid word timing data.')
            raw_a, raw_b = float(word['start']), float(word['end'])
            # Absorb only floating-point/rounding drift at the caption edges; real errors are still rejected.
            if start - WORD_TIME_TOLERANCE <= raw_a < start:
                raw_a = start
            if end < raw_b <= end + WORD_TIME_TOLERANCE:
                raw_b = end
            if previous - WORD_TIME_TOLERANCE <= raw_a < previous:
                raw_a = previous
            a, b = number(raw_a, start, end), number(raw_b, start, end)
            t = str(word['text']).strip()
            if b <= a or a < previous or not t or len(t) > 100:
                raise ValueError('Word timings must be ordered and inside their caption.')
            previous = b
            words.append(dict(start=a, end=b, text=t))
        if words and ' '.join(w['text'] for w in words).split() != text.split():
            raise ValueError('Word timing text must match its caption. Rebuild word timings after editing text.')
        item: dict[str, Any] = dict(start=start, end=end, text=text, words=words)
        if 'id' in cue:
            if not isinstance(cue['id'],str) or not re.fullmatch(r'[a-zA-Z0-9_-]{8,80}',cue['id']):
                raise ValueError('Invalid caption identifier.')
            item['id'] = cue['id']
        if cue.get('style_override'):
            allowed={'behind','font','rows','size','color','highlight','outline','outline_color','shadow','shadow_color','position','background','background_color','background_opacity','word_box','alignment','horizontal','box_width','line_spacing','letter_spacing','box_padding','box_radius','translation_size','translation_color','translation_gap','animation','glow'}
            override=cue['style_override']
            if not isinstance(override,dict) or not set(override)<=allowed: raise ValueError('Invalid line style override.')
            checked=validate_edit(dict(cues=[],style=override),duration)['style']
            item['style_override']={key:checked[key] for key in override}
        if cue.get('translations'):
            item['translations'] = lyric_tracks.clean_translations({**cue,'text':text})
        own = cue.get('romanized')
        if isinstance(own, dict) and own.get('source') == text and str(own.get('text') or '').strip():
            item['romanized'] = dict(text=' '.join(str(own['text']).split())[:1000], source=text)
        if 'show_duplicate_translation' in cue:
            if type(cue['show_duplicate_translation']) is not bool:
                raise ValueError('Invalid duplicate-translation display setting.')
            if cue['show_duplicate_translation']:
                item['show_duplicate_translation'] = True
        if isinstance(cue.get('karaoke'), dict):
            info = cue['karaoke']
            state = info.get('state')
            if state in {'aligned', 'review', 'estimated', 'edited', 'checked'}:
                item['karaoke'] = dict(state=state, note=str(info.get('note', ''))[:300],
                                       language=str(info.get('language', ''))[:3])
        clean.append(item)
    ids = [c['id'] for c in clean if 'id' in c]
    if len(ids) != len(set(ids)):
        raise ValueError('Caption identifiers must be unique.')
    clean.sort(key=lambda c: c['start'])
    for left, right in zip(clean, clean[1:]):
        if left['end'] > right['start'] + .001:
            raise ValueError('Caption lines overlap. Adjust their times before saving.')
    style = {**DEFAULT_STYLE, **data.get('style', {})}
    # A font whose file is gone keeps its name in the project: everything else can still be saved, and the font can come back.
    if style['font'] not in FONTS and (style['font'] in HELPER_FONTS or not isinstance(style['font'], str) or not FONT_NAME.fullmatch(style['font'])):
        raise ValueError('Choose a supported font.')
    style = {k: style[k] for k in DEFAULT_STYLE}
    style['rows'] = clean_rows(style['rows'], duration)
    for k in ('color', 'highlight', 'visualizer_color', 'translation_color', 'outline_color', 'shadow_color', 'background_color'):
        if not re.fullmatch(r'#[0-9a-fA-F]{6}', str(style[k])):
            raise ValueError('Invalid caption color.')
    if style['visualizer_style'] not in {'waveform', 'spectrum', 'mirror', 'pulse'} or style['visualizer_position'] not in {'bottom', 'center', 'top'}:
        raise ValueError('Choose a supported visualizer style and position.')
    if style['video_filter'] not in composition_model.VIDEO_FILTERS or style['audio_effect'] not in composition_model.AUDIO_EFFECTS:
        raise ValueError('Choose a supported video filter and audio effect.')
    if style.get('animation') == 'pop_in':
        style['animation'] = 'pop'
    if style['animation'] not in composition_model.CAPTION_ANIMATIONS:
        raise ValueError('Choose a supported caption animation.')
    if style['alignment'] not in {'left','center','right'} or style['track_mode'] not in {'original','translation','both'}:
        raise ValueError('Invalid text alignment or track mode.')
    if style['translation_language'] not in composition_model.LANGUAGES:
        raise ValueError('Choose a supported translation language.')
    for key,low,high in [('line_spacing',.8,2.5),('letter_spacing',0,1),('box_width',20,96),('horizontal',2,98),('box_padding',0,4),('box_radius',0,2),('translation_size',2,12),('translation_gap',0,10)]:
        style[key] = number(style[key],low,high)
    style['layout_enabled'] = bool(style['layout_enabled'])
    style['hide_duplicate_translation'] = bool(style['hide_duplicate_translation'])
    style['romanize'] = bool(style['romanize'])
    style['greek_match'] = bool(style['greek_match'])
    style['glow'] = number(style['glow'], 0, 10)
    style['size'] = number(style['size'], 2, 30)
    style['outline'] = number(style['outline'], 0, 5)
    style['shadow'] = number(style['shadow'], 0, 6)
    style['position'] = number(style['position'], 10, 95)
    style['background_opacity'] = number(style['background_opacity'], 15, 100)
    style['visualizer_height'] = number(style['visualizer_height'], 10, 40)
    style['visualizer_sensitivity'] = number(style['visualizer_sensitivity'], .5, 3)
    style['film_grain'] = number(style['film_grain'], 0, 30)
    style['sharpen'] = number(style['sharpen'], 0, 2)
    style['chromatic'] = number(style['chromatic'], 0, 10)
    style['background'] = bool(style['background'])
    style['karaoke'] = bool(style['karaoke'])
    style['cumulative'] = bool(style['cumulative'])
    style['word_pop'] = bool(style['word_pop'])
    style['behind'] = bool(style['behind'])
    style['word_box'] = bool(style['word_box'])
    style['visualizer'] = bool(style['visualizer'])
    style['vignette'] = bool(style['vignette'])
    style['noise_cancel'] = bool(style['noise_cancel'])
    style['voice_isolation'] = bool(style['voice_isolation'])
    return dict(cues=clean, style=style)


VIDEO_STOPPED = 'Something went wrong while working on the video. Try again. If it happens again, restart the app.'
LONGEST_GRAPH = 8000  # characters of a filter graph that are still handed to FFmpeg inside the command


GENERATED_RENDER = re.compile(r'(?:composition|preview|check)_[0-9a-f]{12}\.mp4')


def prune_renders(project, folder, keep_checks=3):
    """Delete generated renders a project no longer references.

    Only app-generated ``composition_*``/``preview_*``/``check_*`` files are candidates;
    the user's original media, assets and captioned exports are never touched. The
    newest ``keep_checks`` five-second check renders are kept.
    """
    exports = list(project.get('exports', []))
    checks = [name for name in exports if name.startswith('check_')]
    dropped = set(checks[:-keep_checks] if keep_checks else checks)
    project['exports'] = [name for name in exports if name not in dropped]
    backup = project.get('composition_backup') or {}
    narr_backup = project.get('narration_backup') or {}
    keep = {project.get('source'), project.get('preview'), project.get('last_render'),
            backup.get('source'), backup.get('preview'), narr_backup.get('source'), narr_backup.get('preview'), *project['exports']}
    removed = []
    for path in Path(folder).iterdir():
        if GENERATED_RENDER.fullmatch(path.name) and path.name not in keep and path.is_file():
            try:
                path.unlink()
                removed.append(path.name)
            except OSError:
                pass  # A player may still hold the file; the next prune retries.
    return removed


def progress_runner(report):
    """Runner for ``hwaccel.run_render`` that streams FFmpeg ``-progress`` output.

    ``report`` receives the encoded output time in seconds. Cancellation still goes
    through ``job_process`` (the process is killed when the job is cancelled).
    """
    def run(command, *, cwd=None, capture_output=True):
        command = [*command[:-1], '-progress', 'pipe:1', '-nostats', command[-1]]
        errors = bytearray()
        with process.Popen(command, cwd=cwd, stdin=process.DEVNULL, stdout=process.PIPE, stderr=process.PIPE) as proc:
            reader = threading.Thread(target=lambda: errors.extend(proc.stderr.read()), daemon=True)
            reader.start()
            for raw in proc.stdout:
                key, _, value = raw.decode('ascii', errors='replace').strip().partition('=')
                if key in ('out_time_us', 'out_time_ms') and value.isdigit():
                    report(int(value) / 1_000_000)  # FFmpeg reports both keys in microseconds.
            proc.wait()
            reader.join()
        process.check_cancelled()
        return process.CompletedProcess(command, proc.returncode, b'', bytes(errors))
    return run


def sync_file(source, target):
    """Copy only when the target is missing or differs (size or modification time)."""
    src = source.stat()
    try:
        dst = target.stat()
        if dst.st_size == src.st_size and dst.st_mtime_ns == src.st_mtime_ns:
            return False
    except FileNotFoundError:
        pass
    shutil.copy2(source, target)
    return True


def gather_fonts(folder):
    """Put every font that captions and texts can use beside a project's files, where the export engine looks for them."""
    fonts = folder / 'caption_fonts'
    fonts.mkdir(exist_ok=True)
    for filename in FONT_FILES.values():
        sync_file(FONT_DIR / filename, fonts / filename)
    for filename in list(CUSTOM_FONTS.values()):
        if (CUSTOM_FONT_DIR / filename).is_file():
            sync_file(CUSTOM_FONT_DIR / filename, fonts / filename)


def windows_line_height(path):
    """winAscent + winDescent of a font file in ems, or None when it has no such record."""
    heights = _windows_heights(path)
    return sum(heights) or None if heights else None


def _font_tables(handle):
    """Where each table of an open font file begins."""
    header = handle.read(12)
    if header[:4] == b'ttcf':  # several fonts in one file: the first one
        handle.seek(struct.unpack('>I', handle.read(4))[0])
        header = handle.read(12)
    tables = {}
    for _ in range(struct.unpack('>H', header[4:6])[0]):
        tag, _checksum, offset, _length = struct.unpack('>4sIII', handle.read(16))
        tables[tag] = offset
    return tables


@lru_cache(maxsize=64)
def _exported_name(path, modified, family):
    with open(path, 'rb') as handle:
        start = _font_tables(handle)[b'name']
        handle.seek(start)
        _format, count, strings = struct.unpack('>HHH', handle.read(6))
        records = [struct.unpack('>6H', handle.read(12)) for _ in range(count)]
        names = []
        for platform, _encoding, language, kind, length, offset in records:
            if platform == 3 and kind == 1:  # the family as Windows programs know it
                handle.seek(start + strings + offset)
                names.append((language != 0x409, handle.read(length).decode('utf-16-be')))
    return family if not names or family in [name for _, name in names] else min(names)[1]


def exported_name(family):
    """The name by which the export finds a font. One weight of a large family, such as "Noto Sans SC" in Black, has its weight in it."""
    if family not in CUSTOM_FONTS:
        return family
    path = CUSTOM_FONT_DIR / CUSTOM_FONTS[family]
    try:
        return _exported_name(str(path), path.stat().st_mtime_ns, family)
    except (OSError, KeyError, struct.error, UnicodeDecodeError):
        return family


def _windows_heights(path):
    with open(path, 'rb') as handle:
        tables = _font_tables(handle)
        if b'OS/2' not in tables or b'head' not in tables:
            return None
        handle.seek(tables[b'head'] + 18)
        units = struct.unpack('>H', handle.read(2))[0]
        handle.seek(tables[b'OS/2'] + 74)
        return [height / units for height in struct.unpack('>HH', handle.read(4))]


@lru_cache(maxsize=64)
def _font_scale(path, modified):
    try:
        height = windows_line_height(path)
        if height:
            return height
    except (struct.error, ZeroDivisionError):
        pass
    return sum(ImageFont.truetype(path, 1000).getmetrics()) / 1000


def font_scale(name):
    """The video renderer sizes a font by its Windows line height; the preview sizes its em square."""
    files = {'Arial':'arial.ttf', 'Verdana':'verdana.ttf', 'Georgia':'georgia.ttf',
             'Impact':'impact.ttf', 'Trebuchet MS':'trebuc.ttf', CHINESE_FONT:'msyh.ttc'}
    try:
        if name in FONT_FILES:
            path = FONT_DIR / FONT_FILES[name]
        elif name in CUSTOM_FONTS:
            path = CUSTOM_FONT_DIR / CUSTOM_FONTS[name]
        else:
            path = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts' / files[name]
        return _font_scale(str(path), path.stat().st_mtime_ns)
    except (OSError, KeyError):
        return 1.0


@lru_cache(maxsize=64)
def _under_the_letters(path, modified):
    """How far the letters of a font stand above the bottom of their line, in ems: in the export, and (for a line of no height) in the preview."""
    ascent, descent = (value / 1000 for value in ImageFont.truetype(path, 1000).getmetrics())
    try:
        heights = _windows_heights(path)
    except (struct.error, ZeroDivisionError):
        heights = None
    return heights[1] if heights and sum(heights) else descent, (descent - ascent) / 2


def line_spacing(text, font, greek_match):
    """What the preview needs to space the lines of a caption as the export does: which font draws each letter, how far each font
    reaches above and below the letters' line in the export, and where the preview's lines have their middle, all in ems."""
    def locate(name):return lyric_layout.font_file(name,FONT_FILES,CUSTOM_FONT_DIR,CUSTOM_FONTS)
    letters={letter:lyric_fonts.runs(letter,font,locate,greek_match)[0]['font'] for letter in sorted(set(text)) if not letter.isspace()}
    heights,middle={},0
    for name in {font,*letters.values()}:
        path=Path(locate(name))
        below,preview=_under_the_letters(str(path),path.stat().st_mtime_ns)
        heights[name]=[font_scale(name)-below,below]
        if name==font:middle=preview
    return dict(letters=letters,heights=heights,middle=middle)


def letters_drop(text, style, locate, line_height):
    """How far down the export has to move a line, in ems, so that its letters stand where the preview shows them.

    The renderer leaves room for everything that hangs below a font's letters, and a browser window puts the letters in the middle of
    the line. In fonts with tall accents that was a quarter of a letter.
    """
    def found(name):
        path = Path(locate(name))
        return _under_the_letters(str(path), path.stat().st_mtime_ns)
    try:
        used = {run['font'] for run in lyric_fonts.runs(text.split('\n')[-1], style['font'], locate, style.get('greek_match')) if run['text'].strip()} or {style['font']}
        return max(found(name)[0] for name in used) - line_height / 2 - max(found(name)[1] for name in ({style['font'], *used} if line_height == 1 else {style['font']}))
    except OSError:
        return 0.0


def timestamp(seconds, ass=False):
    scale = 100 if ass else 1000
    ticks = round(seconds * scale)
    whole, fraction = divmod(ticks, scale)
    h, rest = divmod(whole, 3600)
    m, s = divmod(rest, 60)
    return f'{h:02}:{m:02}:{s:02}' + (f'.{fraction:02}' if ass else f',{fraction:03}')


def srt_text(cues):
    return '\n\n'.join(f"{i}\n{timestamp(c['start'])} --> {timestamp(c['end'])}\n{c['text']}" for i, c in enumerate(cues, 1)) + '\n'


def visualizer_bars(peaks, duration, time_sec, width, height, style):
    """Compute deterministic audio-reactive visualizer bar rectangles (x1, y1, x2, y2).
    Uses identical visual math to static/captions.js CaptionTiming.visualizerBars().
    """
    def rint(val):
        return int(math.floor(val + 0.5))
    mode = style.get('visualizer_style', 'spectrum')
    pos = style.get('visualizer_position', 'bottom')
    vis_h = float(style.get('visualizer_height', 18))
    sens = float(style.get('visualizer_sensitivity', 1.0))
    count = 36 if mode == 'spectrum' else 40 if mode == 'mirror' else 32 if mode == 'pulse' else 48

    pts = peaks if (isinstance(peaks, list) and len(peaks) > 0) else [0.25] * 64
    n = len(pts)
    max_p = max(0.01, max(float(p) for p in pts))
    dur = max(0.1, float(duration or 1.0))
    t = max(0.0, min(dur, float(time_sec)))
    center = (t / dur) * (n - 1)

    band_h = height * (vis_h / 100.0)
    start_x = width * 0.06
    usable_w = width * 0.88
    step_x = usable_w / count
    bar_w = max(2.0, step_x * (0.65 if mode in ('spectrum', 'mirror') else 0.58 if mode == 'pulse' else 0.75))

    rects = []
    for i in range(count):
        if mode in ('spectrum', 'mirror'):
            idx0 = max(0, min(n - 1, rint(center)))
            idx1 = max(0, min(n - 1, rint(center + (i - count / 2.0) * 0.5)))
            idx2 = max(0, min(n - 1, rint(center + ((i % 7) - 3) * 1.5)))
            p0 = float(pts[idx0]) / max_p
            p1 = float(pts[idx1]) / max_p
            p2 = float(pts[idx2]) / max_p
            u = i / max(1, count - 1)
            arch = 0.55 + 0.45 * math.sin(u * math.pi)
            ripple = 0.72 + 0.28 * math.sin(t * (7.0 + (i % 5) * 1.3) + i * 0.65)
            raw = (0.5 * p0 + 0.3 * p1 + 0.2 * p2) * arch * ripple * sens
            level = 0.04 if p0 < 0.005 else min(1.0, max(0.04, math.sqrt(max(0.0, raw))))
        elif mode == 'pulse':
            dist = abs((i - (count - 1) / 2.0) / max(1.0, (count - 1) / 2.0))
            idx0 = max(0, min(n - 1, rint(center)))
            idx_d = max(0, min(n - 1, rint(center - dist * 4.0)))
            p0 = float(pts[idx0]) / max_p
            pd = float(pts[idx_d]) / max_p
            envelope = math.pow(max(0.0, 1.0 - dist * 0.82), 1.35)
            pulse_wave = 0.75 + 0.25 * math.cos(t * 9.5 - dist * 4.2)
            raw = (0.6 * p0 + 0.4 * pd) * envelope * pulse_wave * sens
            level = 0.04 if p0 < 0.005 else min(1.0, max(0.04, math.sqrt(max(0.0, raw))))
        else:
            span = max(8.0, n * 0.04)
            offset = ((i / max(1, count - 1)) - 0.5) * span
            idx = max(0, min(n - 1, rint(center + offset)))
            p = float(pts[idx]) / max_p
            wave_mod = 0.8 + 0.2 * math.cos(t * 8.0 + i * 0.4)
            raw = p * wave_mod * sens
            level = 0.04 if p < 0.005 else min(1.0, max(0.04, math.sqrt(max(0.0, raw))))

        x1 = rint(start_x + i * step_x)
        x2 = rint(x1 + bar_w)
        if mode == 'mirror':
            mid_y = (height - band_h * 0.5 - height * 0.02) if pos == 'bottom' else (band_h * 0.5 + height * 0.02) if pos == 'top' else (height * 0.5)
            gap = max(2.0, band_h * 0.06)
            half_h = max(2.0, level * (band_h * 0.46))
            uy1 = rint(mid_y - gap - half_h)
            uy2 = max(uy1 + 1, rint(mid_y - gap))
            ly1 = rint(mid_y + gap)
            ly2 = max(ly1 + 1, rint(mid_y + gap + half_h * 0.75))
            rects.append((x1, uy1, x2, uy2))
            rects.append((x1, ly1, x2, ly2))
            continue

        bh = max(2.0, level * band_h)
        if mode in ('waveform', 'pulse') or pos == 'center':
            mid_y = (height - band_h * 0.5 - height * 0.02) if pos == 'bottom' else (band_h * 0.5 + height * 0.02) if pos == 'top' else (height * 0.5)
            y1 = rint(mid_y - bh * 0.5)
            y2 = max(y1 + 1, rint(mid_y + bh * 0.5))
        elif pos == 'top':
            y1 = 0
            y2 = rint(bh)
        else:
            y1 = rint(height - bh)
            y2 = rint(height)
        rects.append((x1, y1, x2, y2))
    return rects


def has_kana(cues):
    """Whether a song is sung in Japanese. Its lines can be written in Chinese characters only, and those stay in the Japanese shapes."""
    return any(KANA.search(cue['text']) for cue in cues)


def line_font(text, font, kana=False):
    """The font a whole line is drawn in: a Chinese or Japanese line gets one that holds all its characters. As lineFont in static/captions.js."""
    made_for = font_downloads.FONTS.get(font, {}).get('language')
    if KOREAN.search(text) or not (HAN.search(text) or KANA.search(text)):
        return font
    if kana or KANA.search(text):
        return 'Noto Sans KR' if made_for == 'zh' and font != 'Noto Sans SC' else font  # the other Chinese fonts have no Japanese letters
    if font in CUSTOM_FONTS and made_for != 'ja':
        return font
    return CHINESE_FONT if lyric_layout.font_file(CHINESE_FONT,FONT_FILES,CUSTOM_FONT_DIR,CUSTOM_FONTS).is_file() else font


def layout_rows(cue, style, width, height, editor_preview=False, kana=False):
    """``kana``: the song is Japanese. The language of a translation is known, so it does not matter there."""
    def locate(name):return lyric_layout.font_file(name,FONT_FILES,CUSTOM_FONT_DIR,CUSTOM_FONTS)
    def pick_font(kind,text,font):return line_font(text,font,style['translation_language']!='zh' if kind=='translation' else kana)
    return lyric_layout.rows(cue,style,width,height,locate,
        lambda text,font:lyric_fonts.runs(text,font,locate,_matches_greek(style,font)),editor_preview=editor_preview,pick_font=pick_font)


def needs_rows(text, style, width, height):
    """Whether a line must be broken by the shared layout, because the export engine only breaks at spaces: Chinese and Japanese
    have none, and a very long word can be wider than the picture. As needsRows in static/captions.js."""
    if HAN.search(text) or KANA.search(text):
        return True
    long_words=[word for word in text.split() if len(word)>=LONG_WORD]
    if not long_words:
        return False
    def locate(name):return lyric_layout.font_file(name,FONT_FILES,CUSTOM_FONT_DIR,CUSTOM_FONTS)
    size=max(1,round(height*style['size']/100))
    try:
        return any(sum(ImageFont.truetype(str(locate(run['font'])),size).getlength(run['text']) for run in lyric_fonts.runs(word,style['font'],locate,style.get('greek_match')))>width
                   for word in long_words)
    except OSError:
        return False


@lru_cache(maxsize=32)
def _large_font(path, modified):
    return ImageFont.truetype(path, 1000)  # large, so that rounding to whole pixels does not matter


@lru_cache(maxsize=2048)
def _ink(path, modified, letter):
    """Where the ink of a letter begins and ends. Its advance has some air on both sides."""
    font=_large_font(path,modified)
    mask,(left,_top)=font.getmask2(letter)
    box=mask.getbbox()
    return (left+box[0],left+box[2]) if box else (0,font.getlength(letter))


def _word_size(runs, locate, size, spacing):
    """How wide a word is, and the air before its first letter and after its last one, in pixels."""
    gaps=spacing*sum(len(run['text']) for run in runs)
    try:
        files=[(str(path),path.stat().st_mtime_ns) for path in (Path(locate(run['font'])) for run in runs)]
        wide=sum(_large_font(*file).getlength(run['text']) for file,run in zip(files,runs))
        begin,end=runs[0]['text'][0],runs[-1]['text'][-1]
        before,after=_ink(*files[0],begin)[0],_large_font(*files[-1]).getlength(end)-_ink(*files[-1],end)[1]
    except OSError:
        wide=600*sum(len(run['text']) for run in runs)
        before=after=0
    return wide*size/1000+gaps, before*size/1000, after*size/1000+spacing


def _matches_greek(style, font):
    """A row with a font of its own always gets that font's Greek partner; ``greek_match`` is only for the lyrics' font."""
    return bool(style.get('greek_match')) or font != style['font']


VISUALIZER_KEYS = ('visualizer_style', 'visualizer_position', 'visualizer_height', 'visualizer_sensitivity', 'visualizer_color')


def adopt_composition_visualizer(project):
    """One visualizer: a legacy composition visualizer becomes the caption-style visualizer."""
    settings = (project.get('studio') or {}).get('settings') or {}
    if not settings.get('visualizer'):
        return
    style = project.setdefault('style', {})
    if not style.get('visualizer'):
        style['visualizer'] = True
        style.update({key: settings[key] for key in VISUALIZER_KEYS if key in settings})
    settings['visualizer'] = False


def has_approved_translation(cue, language):
    entry = lyric_tracks.clean_translations(cue).get(language)
    return bool(entry and entry['status'] == 'approved' and entry['text'])


def _row_background_events(cue, row, style, height):
    """Keep the rounded plate attached to its row during entrance animation."""
    pad = height*style['box_padding']/100
    anchor = {'left':0,'center':.5,'right':1}[row['alignment']]
    left = row['x']-row['width']*anchor-pad
    top = row['y']-row['height']-pad
    width, box_height = row['width']+2*pad, row['height']+2*pad
    radius = min(box_height/2,width/2,height*style['box_radius']/100)
    animation = style['animation']
    if animation == 'pop_in':
        animation = 'pop'
    duration = ANIM[animation]['duration'] if animation in ('pop','zoom_in','slide_up','bounce') else 0
    start, end = cue['start'], cue['end']
    boundaries = {start,end}
    if duration:
        boundaries.add(min(end,start+duration))
        boundaries.update(start+i/60 for i in range(1,math.ceil(duration*60)) if start+i/60<end)
    ramp = ANIM['fade']['duration']
    if animation=='fade':
        boundaries.update(t for t in (start+ramp,end-ramp,(start+end)/2) if start<t<end)
    points=sorted(boundaries)
    bg_hex = style.get('background_color', '#0a0c14')
    bg_bgr = (bg_hex[5:7] + bg_hex[3:5] + bg_hex[1:3]).upper()
    base_alpha = round(255 * (1 - float(style.get('background_opacity', 78)) / 100))
    events=[]
    for a,b in zip(points,points[1:]):
        if round(a*100)>=round(b*100):continue
        progress=min(1,(a-start)/duration) if duration else 1
        scale=entrance_scale(animation,a-start)/100 if animation in ('pop','zoom_in','bounce') else 1
        offset=height*ANIM['slide_up']['offset']*(1-progress) if animation=='slide_up' else 0
        x=row['x']+(left-row['x'])*scale
        y=row['y']+(top-row['y'])*scale+offset
        w,h,r=width*scale,box_height*scale,radius*scale
        path=rounded_rect_path(x,y,w,h,r)
        def alpha(t):
            opacity=fade_opacity(t,start,end) if animation=='fade' else 1
            return round(255-(255-base_alpha)*opacity)
        tags=rf'\an7\pos(0,0)\c&H{bg_bgr}&\alpha&H{alpha(a):02X}&'
        if alpha(a)!=alpha(b):tags+=rf'\t(0,{round((b-a)*1000)},\alpha&H{alpha(b):02X}&)'
        events.append(f'Dialogue: -1,{timestamp(a,True)},{timestamp(b,True)},Vis,,0,0,0,,{{{tags}\\p1}}{path}{{\\p0}}')
    return events


def _word_box_events(cue, row, style, height):
    """Draw a rounded highlight pill behind the active karaoke word."""
    events = []
    em = row['height']
    spec = ANIM['word_box']
    pad_x = em * spec['pad_x']
    pad_y = em * spec['pad_y']
    hl_hex = style.get('highlight', '#ffdc55')
    hl_bgr = (hl_hex[5:7] + hl_hex[3:5] + hl_hex[1:3]).upper()
    pop_scale = ANIM['word_pop']['scale'] if style.get('word_pop') else 1.0
    for wb in row.get('word_boxes', []):
        if round(wb['start'] * 100) >= round(wb['end'] * 100):
            continue
        bw = (wb['width'] + 2 * pad_x) * pop_scale
        bh = (em + 2 * pad_y) * pop_scale
        cx = wb['x'] + wb['width'] / 2
        cy = row['y'] - em / 2
        bx = cx - bw / 2
        by = cy - bh / 2
        rad = min(bh / 2, bw / 2, em * spec['radius'] * pop_scale)
        path = rounded_rect_path(round(bx, 1), round(by, 1), round(bw, 1), round(bh, 1), round(rad, 1))
        events.append(f"Dialogue: -1,{timestamp(wb['start'], True)},{timestamp(wb['end'], True)},Vis,,0,0,0,,{{\\an7\\pos(0,0)\\c&H{hl_bgr}&\\alpha&H18&\\p1}}{path}{{\\p0}}")
    return events


def ass_text(project, skip_unapproved=False, window=None, part=None):
    """Styled ASS export. Only approved translations are rendered; with ``skip_unapproved``
    translation-only exports omit lines that have no approved translation instead of failing.
    With ``own_lines`` the text is broken where its writer broke it, and nowhere else. With a ``window`` only what shows between those two seconds is written, at its own time.
    ``part`` is 'behind' for the rows that lie behind the person only, and 'front' for all the others."""
    project={'kana':has_kana(project['cues']),**project}
    if window:
        project={**project,'window':window,'cues':[c for c in project['cues'] if c['start']<window[1]+1 and c['end']>window[0]-1]}
    style={**DEFAULT_STYLE,**project.get('style',{})}
    here=part is None or style['behind']==(part=='behind')
    plain=[]
    # Background plates and active-word boxes use the shared layout so boxes match the preview.
    if not style['layout_enabled'] and not style['background'] and not style['word_box'] and not style['romanize'] and style['track_mode']=='original' and not any(c.get('style_override') for c in project['cues']):
        plain=[c for c in project['cues'] if project.get('own_lines') or not needs_rows(c['text'],style,project['width'],project['height'])]
        if len(plain)==len(project['cues']): return _legacy_ass_text({**project,'cues':project['cues'] if here else [],'style':{**style,'visualizer':style['visualizer'] and part!='behind'}} if part else project)
    base=_legacy_ass_text({**project,'cues':plain if here else [],'style':{**style,'visualizer':style['visualizer'] and part!='behind'}})
    definitions=[];events=[]
    for cue in project['cues']:
        if any(cue is c for c in plain): continue
        cue_style=lyric_layout.style_of(style,cue)
        if skip_unapproved and cue_style['track_mode']=='translation' and not has_approved_translation(cue,cue_style['translation_language']):
            continue
        for row in layout_rows(cue,cue_style,project['width'],project['height'],kana=project['kana']):
            if not row['text']: continue
            name='Row'+str(len(definitions))
            look=lyric_layout.row_style(cue_style,row['track'])
            if part and look['behind']!=(part=='behind'): continue
            if look['background']:
                events.extend(_row_background_events(cue,row,look,project['height']))
            if look['word_box']:
                events.extend(_word_box_events(cue,row,look,project['height']))
            row_style={**look,'font':row['font'],'greek_match':_matches_greek(cue_style,row['font']),'background':False,'size':row['size'],'color':row['color'],'position':row['y']/project['height']*100,
                       'horizontal':row['x']/project['width']*100,'letter_spacing':row['letter_spacing'],'visualizer':False}
            piece=_legacy_ass_text({**project,'line_height':1,'style':row_style,'studio':{},'composition':{},
                'cues':[{**cue,'text':row['text'],'words':row['words']}]})
            for line in piece.splitlines():
                if line.startswith('Style: Default,'):
                    definitions.append(line.replace('Style: Default,','Style: '+name+',',1))
                elif line.startswith('Style: Glow,'):
                    definitions.append(line.replace('Style: Glow,','Style: '+name+'Glow,',1))
                elif line.startswith('Dialogue: -1,') and ',Glow,' in line:
                    # Glow halo: above the row plate (same layer, later), below the sharp text.
                    events.append(line.replace(',Glow,',','+name+'Glow,',1))
                elif line.startswith('Dialogue: 0,'):
                    events.append(line.replace(',Default,',','+name+',',1))
    return base.replace('[Events]','\n'.join(definitions)+'\n[Events]')+'\n'.join(events)+'\n'


def line_breaker(style, width, height, locate):
    """A function that puts line breaks into a caption: (text, font, whether each word is written by itself) to the text as the export shows it.

    The preview asks for the same (``/api/captions/fonts/breaks``), so that a line never breaks at another word there.
    """
    sizes,room={},width-2*round(width*(1-style['box_width']/100)/2)
    def broken(text, font, by_word):
        def measure(word):
            if (word,font) not in sizes:
                sizes[word,font]=_word_size(lyric_fonts.runs(word,font,locate,style.get('greek_match')),locate,height*style['size']/100,height*style['letter_spacing']/100)
            return sizes[word,font]
        def reach(end):
            if not by_word:  # written in one go, where a space has the font of the letters before it
                return measure(text[:end].replace('\n',' '))[0] if end else 0
            return sum(measure(part)[0] for part in re.findall(r'[^ \n]+|[ \n]',text[:end]))
        return lyric_layout.balanced(text,room,reach,lambda word:measure(word)[1:])
    return broken


def _legacy_ass_text(project):
    style = {**DEFAULT_STYLE, **project.get('style', {})}
    width, height = project['width'], project['height']
    def color(hexcolor, alpha='00'):
        return f'&H{alpha}' + hexcolor[5:7] + hexcolor[3:5] + hexcolor[1:3]
    fonts={}
    def locate(name):
        """Where a font's file is. Looked up once: a song with word timing asks thousands of times."""
        if name not in fonts:
            fonts[name]=lyric_layout.font_file(name,FONT_FILES,CUSTOM_FONT_DIR,CUSTOM_FONTS)
        return fonts[name]
    def escape(text, line_in):
        # Fullwidth lookalikes prevent user text becoming ASS override commands.
        def literal(value):
            return value.replace('\\', '＼').replace('{', '｛').replace('}', '｝').replace('\r', '').replace('\n', r'\N')
        pieces=[]
        for run in lyric_fonts.runs(text,line_in,locate,style.get('greek_match')):
            if run['font']==style['font']:
                pieces.append(literal(run['text']))
            else:
                fallback_size=height*style['size']/100*font_scale(run['font'])
                original_size=height*style['size']/100*font_scale(style['font'])
                pieces.append(r'{\fn'+exported_name(run['font'])+rf'\fs{fallback_size:g}'+'}'+literal(run['text'])+
                              r'{\fn'+exported_name(style['font'])+rf'\fs{original_size:g}'+'}')
        return ''.join(pieces)
    font_size = height * style['size'] / 100 * font_scale(style['font'])
    outline = height * style['outline'] / 360
    shadow_px = height * float(style.get('shadow') or 0) / 360
    border_style = 3 if style['background'] else 1
    alignment={'left':1,'center':2,'right':3}[style['alignment']]
    letter_spacing=height*style['letter_spacing']/100
    box_outline = max(outline, height * style['box_padding']/100) if style['background'] else outline
    bg_hex = style.get('background_color', '#0a0c14')
    bg_alpha = round(255 * (1 - float(style.get('background_opacity', 78)) / 100))
    outline_col = color(bg_hex, f'{bg_alpha:02X}').upper() if style['background'] else color(style.get('outline_color', '#000000')).upper()
    back_col = color(style.get('shadow_color', '#000000'), '60').upper() if shadow_px > 0 else '&H80000000'
    vis_col = color(style.get('visualizer_color', '#bba6ff'), '28')
    margin = round(width*(1-style['box_width']/100)/2)
    # Glow matches the preview's text-shadow: a blurred highlight halo under sharp text.
    glow_radius = height * ANIM['glow']['radius'] * float(style.get('glow') or 0)
    glow_blur = round(glow_radius / 2, 2)
    glow_border = round(max(1.0, glow_radius / 4), 2)
    output = [f'''[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0
ScaledBorderAndShadow: yes
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{exported_name(style['font'])},{font_size},{color(style['color'])},{color(style['color'])},{outline_col},{back_col},0,0,0,0,100,100,{letter_spacing},0,{border_style},{box_outline},{shadow_px:g},{alignment},{round(width*(1-style['box_width']/100)/2)},{round(width*(1-style['box_width']/100)/2)},0,1
Style: Vis,Arial,20,{vis_col},{vis_col},&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1
Style: Glow,{exported_name(style['font'])},{font_size},{color(style['color'], 'FF')},{color(style['color'], 'FF')},{color(style['highlight'])},&H00000000,0,0,0,0,100,100,{letter_spacing},0,1,{glow_border},0,{alignment},{margin},{margin},0,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text''']
    if style.get('visualizer'):
        dur = float(project.get('duration') or (project['cues'][-1]['end'] if project.get('cues') else 0))
        if dur > 0:
            fps = 15
            steps = max(1, int(math.ceil(dur * fps)))
            peaks = project.get('peaks', [])
            seen = project.get('window') or (0, dur)
            for step in range(max(0, int(seen[0] * fps) - fps), min(steps, int(seen[1] * fps) + fps)):
                t0 = step / fps
                t1 = min(dur, (step + 1) / fps)
                if round(t0 * 100) >= round(t1 * 100):
                    continue
                rects = visualizer_bars(peaks, dur, (t0 + t1) / 2, width, height, style)
                drawing = ' '.join(f'm {x1} {y1} l {x2} {y1} {x2} {y2} {x1} {y2}' for x1, y1, x2, y2 in rects)
                output.append(f"Dialogue: -1,{timestamp(t0, True)},{timestamp(t1, True)},Vis,,0,0,0,,{{\\pos(0,0)\\p1}}{drawing}{{\\p0}}")
    def emit(start, end, tags, body):
        """Caption event plus, with glow, a halo event drawn underneath it."""
        if glow_radius > 0:
            halo_tags = ''.join(tags).replace('\\alpha', '\\3a')
            halo_body = re.sub(r'\\c&H[0-9A-Fa-f]+&', '', body).replace('\\alpha', '\\3a')
            halo_body = halo_body.replace('{\\r', '{\\r\\1a&HFF&\\blur' + f'{glow_blur:g}')
            output.append(f"Dialogue: -1,{timestamp(start, True)},{timestamp(end, True)},Glow,,0,0,0,,"
                          f"{{{halo_tags}\\1a&HFF&\\blur{glow_blur:g}}}{halo_body}")
        output.append(f"Dialogue: 0,{timestamp(start, True)},{timestamp(end, True)},Default,,0,0,0,,{{{''.join(tags)}}}{body}")
    typewriter = ANIM['typewriter']
    broken=line_breaker(style,width,height,locate)
    for cue in project['cues']:
        line_in = line_font(cue['text'], style['font'], project.get('kana', False))
        # A caption without rows is one box in the preview, with lines of 1.15 (static/captions.css).
        cy = height * (style['position'] + style['size'] * letters_drop(cue['text'], {**style, 'font': line_in}, locate, project.get('line_height', 1.15))) / 100
        anim = style.get('animation', 'none')
        if anim == 'pop_in':
            anim = 'pop'
        use_words = bool((style.get('karaoke') or style.get('cumulative') or style.get('word_pop') or style.get('word_box') or anim == 'typewriter') and cue['words'])
        # The lines are chosen here, as the preview does. The engine would do it again for every moment, by the size the words have then,
        # and it measures words a hair differently, so that now and then a word stood on another line than in the preview.
        chosen_here = not (project.get('own_lines') or 'line_height' in project) and re.search(r'[ \n]', cue['text'])
        fixed = chosen_here or anim in ('pop', 'zoom_in', 'bounce', 'typewriter') or use_words and bool(style.get('word_pop'))
        if fixed and not (project.get('own_lines') or 'line_height' in project):
            cue = {**cue, 'text': broken(cue['text'], line_in, use_words)}
        own_breaks = [r'\q2'] if fixed else []
        if not use_words and anim == 'typewriter' and len(cue['text']) > 1:
            raw_text = cue['text']
            total_dur = cue['end'] - cue['start']
            type_dur = min(total_dur, max(typewriter['min_duration'], len(raw_text) * typewriter['char_duration']))
            num_steps = len(raw_text)
            step_dur = type_dur / num_steps
            pieces = []
            for k in range(1, num_steps):
                p_start = cue['start'] + (k - 1) * step_dur
                p_end = cue['start'] + k * step_dur
                pieces.append((p_start, p_end, raw_text[:k]))
            pieces.append((cue['start'] + (num_steps - 1) * step_dur, cue['end'], raw_text))
            for start, end, t_slice in pieces:
                if round(start*100) >= round(end*100):
                    continue
                cx = width * style['horizontal']/100
                emit(start, end, [rf'\pos({cx:.1f},{cy:.1f})', *own_breaks], escape(t_slice, line_in))
            continue

        pieces = [(cue['start'], cue['end'], None)]
        if use_words:
            boundaries = sorted({cue['start'], cue['end'], *(w[k] for w in cue['words'] for k in ('start', 'end'))})
            if anim == 'fade':
                ramp = min(ANIM['fade']['duration'], (cue['end']-cue['start'])/2)
                boundaries = sorted(set(boundaries) | {cue['start']+ramp, cue['end']-ramp})
            elif anim == 'bounce':
                b_spec = ANIM['bounce']
                b_dur = b_spec['duration']
                b_peak = cue['start'] + b_dur * b_spec['peak_at']
                b_end = cue['start'] + b_dur
                boundaries = sorted(set(boundaries) | {t for t in (b_peak, b_end) if cue['start'] < t < cue['end']})
            if anim == 'typewriter':
                character_times = set(boundaries)
                for word in cue['words']:
                    reveal_duration = max(typewriter['min_word'], word['end']-word['start']) * typewriter['word_reveal']
                    for index in range(1, len(word['text'])):
                        instant = word['start'] + reveal_duration * index / len(word['text'])
                        if instant < word['end']:
                            character_times.add(instant)
                boundaries = sorted(character_times)
            pieces = [(a, b, next((i for i, w in enumerate(cue['words']) if w['start'] <= (a+b)/2 < w['end']), None)) for a, b in zip(boundaries, boundaries[1:])]
        for start, end, active in pieces:
            if round(start*100) >= round(end*100):
                continue
            body = escape(cue['text'], line_in)
            if use_words:
                mid = (start + end) / 2
                separators = re.findall(r'\s+', cue['text'])
                hl = color(style['highlight']).replace('&H00', '&H')
                box_fg = color(_contrast_hex(style['highlight'])).replace('&H00', '&H')
                parts = []
                for i, w in enumerate(cue['words']):
                    if anim == 'typewriter' and w['start'] > mid:
                        continue
                    sep = escape(separators[i-1], line_in) if i else ''
                    is_active = (i == active)
                    is_box_active = is_active and bool(style.get('word_box'))
                    is_lit = is_box_active or ((w['start'] <= mid) if style.get('cumulative') else (is_active and bool(style.get('karaoke'))))
                    is_pop = is_active and bool(style.get('word_pop'))
                    word_hl = box_fg if is_box_active else hl
                    text = w['text']
                    if anim == 'typewriter' and is_active:
                        count = max(1, min(len(text), math.ceil(len(text)*(mid-w['start'])/(max(typewriter['min_word'],w['end']-w['start'])*typewriter['word_reveal']))))
                        text = text[:count]
                    w_esc = escape(text, line_in)
                    pop_scale = ANIM['word_pop']['scale']
                    pop_percent = f'{pop_scale*100:g}'
                    pop_tags = rf'\fscx{pop_percent}\fscy{pop_percent}'
                    if is_pop and anim in ('pop','zoom_in','bounce'):
                        duration=ANIM[anim]['duration']
                        elapsed=max(0,start-cue['start'])
                        if elapsed<duration:
                            combined=pop_scale*entrance_scale(anim,elapsed)
                            if anim=='bounce' and elapsed < duration*ANIM['bounce']['peak_at']:
                                peak_pct=pop_scale*ANIM['bounce']['peak_scale']*100
                                peak_ms=round((duration*ANIM['bounce']['peak_at']-elapsed)*1000)
                                rem_ms=round((duration-elapsed)*1000)
                                pop_tags=rf'\fscx{combined:g}\fscy{combined:g}\t(0,{peak_ms},\fscx{peak_pct:g}\fscy{peak_pct:g})\t({peak_ms},{rem_ms},\fscx{pop_percent}\fscy{pop_percent})'
                            else:
                                pop_tags=rf'\fscx{combined:g}\fscy{combined:g}\t(0,{round((duration-elapsed)*1000)},\fscx{pop_percent}\fscy{pop_percent})'
                    if is_box_active:  # the box is the contrast; a dark outline would run the letters together
                        word_hl += r'&\bord0\shad0'
                    if is_lit and is_pop:
                        parts.append(sep + r'{\c' + word_hl + ('' if is_box_active else '&') + pop_tags + '}' + w_esc + r'{\r}')
                    elif is_lit:
                        parts.append(sep + r'{\c' + word_hl + ('}' if is_box_active else '&}') + w_esc + r'{\r}')
                    elif is_pop:
                        parts.append(sep + '{' + pop_tags + '}' + w_esc + r'{\r}')
                    else:
                        parts.append(sep + w_esc)
                body = ''.join(parts)
                if not body and anim == 'typewriter':
                    continue
            cx = width * style['horizontal']/100
            elapsed = max(0, start-cue['start'])
            tags = []
            slide = ANIM['slide_up']
            if anim == 'slide_up' and elapsed < slide['duration']:
                remaining_ms = round((slide['duration']-elapsed)*1000)
                initial_y = cy + height*slide['offset']*(1-elapsed/slide['duration'])
                tags.append(rf'\move({cx:.1f},{initial_y:.1f},{cx:.1f},{cy:.1f},0,{remaining_ms})')
            else:
                tags.append(rf'\pos({cx:.1f},{cy:.1f})')
            if anim == 'fade':
                ramp = ANIM['fade']['duration']
                def alpha_at(instant):
                    return round(255*(1-fade_opacity(instant, cue['start'], cue['end'])))
                tags.append(rf'\alpha&H{alpha_at(start):02X}&')
                points=sorted({start,end,*[t for t in (cue['start']+ramp,cue['end']-ramp,(cue['start']+cue['end'])/2) if start<t<end]})
                for a,b in zip(points,points[1:]):
                    if alpha_at(a)!=alpha_at(b):
                        tags.append(rf'\t({round((a-start)*1000)},{round((b-start)*1000)},\alpha&H{alpha_at(b):02X}&)')
            elif anim in ('pop','zoom_in'):
                duration = ANIM[anim]['duration']
                if elapsed < duration:
                    scale = entrance_scale(anim, elapsed)
                    tags.append(rf'\fscx{scale:g}\fscy{scale:g}\t(0,{round((duration-elapsed)*1000)},\fscx100\fscy100)')
            elif anim == 'bounce':
                spec = ANIM['bounce']
                duration = spec['duration']
                if elapsed < duration:
                    s0 = entrance_scale('bounce', elapsed)
                    peak_t = duration * spec['peak_at']
                    rem_ms = round((duration - elapsed) * 1000)
                    if elapsed < peak_t:
                        peak_ms = round((peak_t - elapsed) * 1000)
                        peak_pct = spec['peak_scale'] * 100
                        tags.append(rf'\fscx{s0:g}\fscy{s0:g}\t(0,{peak_ms},\fscx{peak_pct:g}\fscy{peak_pct:g})\t({peak_ms},{rem_ms},\fscx100\fscy100)')
                    else:
                        tags.append(rf'\fscx{s0:g}\fscy{s0:g}\t(0,{rem_ms},\fscx100\fscy100)')
            elif anim == 'blur_in':
                spec = ANIM['blur_in']
                duration = spec['duration']
                if elapsed < duration:
                    p = elapsed / duration
                    b0 = height * spec['max_blur'] * (1 - p)
                    a0 = round(255 * (1 - (0.25 + 0.75 * p)))
                    rem_ms = round((duration - elapsed) * 1000)
                    tags.append(rf'\blur{b0:.2f}\alpha&H{a0:02X}&\t(0,{rem_ms},\blur0\alpha&H00&)')
            # Word highlighting resets the style; retain the enclosing cue animation.
            if anim in ('fade','pop','zoom_in','slide_up','bounce','blur_in'):
                body = body.replace(r'{\r}', '{\\r' + ''.join(tags) + '}')
            emit(start, end, [*tags, *own_breaks], body)
    return '\n'.join(output) + '\n'


def inside_video(cues, duration):
    """The lines of a subtitle file that show in the video. One that lasts longer than the video ends with it."""
    kept = [{**cue, 'end': min(cue['end'], duration)} for cue in cues if cue['start'] < duration - 0.05]
    if cues and not kept:
        raise ValueError('Every line of this file starts after the end of the video. Check that the file belongs to this video.')
    return kept


def parse_subtitles(text, duration):
    text = text.lstrip('\ufeff').replace('\r', '')
    cues = []
    if '-->' in text:
        pattern = r'(\d+):(\d{2}):(\d{2})[,.](\d{3})'
        def seconds(match):
            h, m, s, ms = map(int, match)
            if m > 59 or s > 59:
                raise ValueError('Invalid subtitle timestamp.')
            return h*3600+m*60+s+ms/1000
        for block in re.split(r'\n\s*\n', text.strip()):
            lines = block.splitlines()
            index = next((i for i, line in enumerate(lines) if '-->' in line), -1)
            if index < 0:
                raise ValueError('An SRT block is missing its timestamp.')
            times = re.findall(pattern, lines[index])
            if len(times) != 2:
                raise ValueError('Could not read the SRT timestamps.')
            cues.append(dict(start=seconds(times[0]), end=seconds(times[1]), text='\n'.join(lines[index+1:]), words=[]))
    else:
        entries = []
        for line in text.splitlines():
            tags = re.findall(r'\[(\d+):(\d{2})(?:[.](\d{1,3}))?\]', line)
            content = re.sub(r'\[[^]]*\]', '', line).strip()
            for m, s, f in tags:
                if int(s) > 59:
                    raise ValueError('Invalid lyric timestamp.')
                entries.append((int(m)*60+int(s)+float('0.'+(f or '0')), content))
        entries.sort()
        for i, (start, content) in enumerate(entries):
            end = entries[i+1][0] if i+1 < len(entries) else duration
            if content:
                cues.append(dict(start=start, end=end, text=content, words=[]))
    if not cues:
        raise ValueError('No timed captions found. Import SRT or LRC, or use Paste lyrics.')
    kept = inside_video(cues, duration)
    return validate_edit(dict(cues=kept), duration)['cues'], len(cues) - len(kept)


def lyric_lines(text):
    if not isinstance(text, str) or len(text) > 50000:
        raise ValueError('Use at most 50,000 characters of lyrics.')
    # Suno exports often include unspoken section labels.
    lines = [line.strip() for line in text.splitlines() if line.strip()
             and not re.fullmatch(r'\s*\[[^\]\n]+\]\s*', line)]
    if not lines or len(lines) > 1000 or any(len(line) > 1000 for line in lines):
        raise ValueError('Paste 1–1,000 lyric lines, with at most 1,000 characters per line.')
    if any(len(word) > 100 for line in lines for word in line.split()):
        raise ValueError('Each lyric word must be at most 100 characters.')
    return lines


def whole_end(options, data):
    """Where a range ends. The page shows thousandths, so the end of the whole video can come back a little too late or early."""
    end = options.get('end', data['duration'])
    return data['duration'] if isinstance(end, (int, float)) and abs(end - data['duration']) < .001 else end


def lyric_signature(data):
    """Invalidate proposals/checkpoints when caption content or source timing changes."""
    payload = [data.get('arrangement') or data['source'], data['duration'], data['cues']]
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def save_lyric_progress(path, signature, cues, completed):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(dict(signature=signature, cues=cues, completed=completed),
                                    ensure_ascii=False), encoding='utf-8')
    for attempt in range(5):
        try:
            os.replace(temporary, path)
            break
        except OSError:
            if attempt == 4:
                raise
            time.sleep(0.02 * (attempt + 1))


def has_mixed_lyric_scripts(text):
    """Flag combinations including Greek/Korean without requiring English."""
    return sum(bool(re.search(pattern, text)) for pattern in (
        r'[\u0370-\u03ff\u1f00-\u1fff]',
        r'[\u1100-\u11ff\u3130-\u318f\uac00-\ud7af]',
        r'[a-zA-Z\u00c0-\u024f]',
    )) > 1


SCRIPT_PATTERNS = (('el', re.compile(r'[\u0370-\u03ff\u1f00-\u1fff]')),
                   ('ko', re.compile(r'[\u1100-\u11ff\u3130-\u318f\uac00-\ud7af]')),
                   ('latin', re.compile(r'[a-zA-Z\u00c0-\u024f]')))
LATIN_LANGUAGES = ('en', 'fr', 'es', 'de', 'it', 'pt', 'tr')


def script_runs(text):
    """Split a line into consecutive (script, tokens) runs; neutral tokens join their neighbour."""
    runs = []
    for token in text.split():
        counts = {name: len(pattern.findall(token)) for name, pattern in SCRIPT_PATTERNS}
        script = max(counts, key=counts.get) if any(counts.values()) else None
        if runs and (script is None or runs[-1][0] in (script, None)):
            if runs[-1][0] is None:
                runs[-1][0] = script
            runs[-1][1].append(token)
        else:
            runs.append([script, [token]])
    return [(script or 'latin', tokens) for script, tokens in runs]


def detect_lyric_language(samples, candidates=None):
    """Language of the most-voiced window, restricted to the supported caption languages."""
    return asr.detect_language(samples, tuple(candidates or composition_model.LANGUAGES))


def run_language(samples, script, language):
    """Alignment language for one script run of a mixed line."""
    if script in ('el', 'ko'):
        return script
    pair = composition_model.MIXED.get(language)
    candidates = [code for code in (pair or LATIN_LANGUAGES) if code in LATIN_LANGUAGES]
    if len(candidates) == 1:
        return candidates[0]
    if not candidates:
        return 'en'
    return detect_lyric_language(samples, candidates)


def refine_script_runs(samples, cue, words, coarse_language, language, duration):
    """Re-align each script run of a mixed line in its own language over its coarse sub-range.

    ``words`` come from a whole-line pass; each run is re-aligned inside the window
    between the previous run's end and its coarse end. Raises ValueError when the runs
    cannot be stitched in order, so the caller keeps the whole-line result.
    """
    runs = script_runs(cue['text'])
    if len(runs) < 2 or len(words) != sum(len(tokens) for _, tokens in runs):
        raise ValueError('Line has a single script.')
    start, end = float(cue['start']), float(cue['end'])
    refined, languages, cursor, index = [], [], start, 0
    for position, (script, tokens) in enumerate(runs):
        coarse = words[index:index + len(tokens)]
        index += len(tokens)
        chosen = run_language(samples, script, language)
        languages.append(chosen)
        if chosen == coarse_language and coarse[0]['start'] >= cursor - 1e-3:
            refined.extend(copy.deepcopy(coarse))
            cursor = coarse[-1]['end']
            continue
        a = start if position == 0 else max(cursor, coarse[0]['start'] - .15)
        b = end if position == len(runs) - 1 else min(end, coarse[-1]['end'] + .15)
        if b - a < .05 * len(tokens):
            raise ValueError('Not enough audio for this language run.')
        window = samples[max(0, round((a - start) * 16000)):min(len(samples), round((b - start) * 16000))]
        text = ' '.join(tokens)
        process.check_cancelled()
        part = aligned_cues(asr.align_words(window, text, chosen), [text], a, duration, b - a, recover=True)[0]
        if part['words'][0]['start'] < cursor - 1e-3:
            raise ValueError('Language runs overlap.')
        refined.extend(part['words'])
        cursor = part['words'][-1]['end']
    previous = start
    for word in refined:
        if word['start'] < previous - 1e-3 or word['end'] <= word['start'] or word['end'] > end + 1e-3:
            raise ValueError('Stitched word timings are not in order.')
        previous = word['end']
    return refined, languages


def aligned_cues(result, lines, offset, duration, limit, recover=False):
    """Rejoin token fragments while preserving supplied spelling and line breaks."""
    pieces = [w for s in result.get('segments', []) for w in s.get('words', [])
              if str(w.get('word', '')).strip()]
    expected = ''.join(''.join(line.split()) for line in lines)
    actual = ''.join(''.join(str(w['word']).split()) for w in pieces)
    if unicodedata.normalize('NFC', actual) != unicodedata.normalize('NFC', expected):
        raise ValueError('Some lyrics could not be aligned. Check that the pasted words match this audio range.')
    repaired = set()
    if recover:
        # Retain valid anchors. Only uncertain runs are estimated between anchors,
        # and any line touching those runs is explicitly flagged for listening review.
        pieces = copy.deepcopy(pieces)
        anchors, pending = [], []
        previous = 0.0
        a: float = 0.0
        b: float = 0.0
        for i, piece in enumerate(pieces):
            try:
                raw_s = float(piece.get('start', 0))
                raw_e = float(piece.get('end', 0))
                a = max(0.0, min(limit, raw_s))
                b = max(0.0, min(limit, raw_e))
                valid = b > a and a >= previous and (not pending or a - previous >= .01 * len(pending))
            except (ValueError, TypeError, KeyError):
                valid = False
            if not valid:
                pending.append(i)
                continue
            if pending:
                step = (a - previous) / len(pending)
                for n, index in enumerate(pending):
                    pieces[index].update(start=previous + n * step, end=previous + (n + 1) * step)
                    repaired.add(index)
                pending = []
            anchors.append(i)
            previous = b
        if pending:
            while anchors and limit - previous < .01 * len(pending):
                index = anchors.pop()
                pending = list(range(index, len(pieces)))
                previous = pieces[index]['start']
            if not anchors or limit - previous < .01 * len(pending):
                raise ValueError('Too few reliable timing anchors. Try syncing a shorter section; your saved captions were kept.')
            step = (limit - previous) / len(pending)
            for n, index in enumerate(pending):
                pieces[index].update(start=previous + n * step, end=limit if n == len(pending) - 1 else previous + (n + 1) * step)
                repaired.add(index)
        if not anchors:
            raise ValueError('No reliable lyric timing was found. Try a shorter section; your saved captions were kept.')
    spans, cursor = [], 0
    previous = 0.0
    for piece_index, piece in enumerate(pieces):
        raw_s = float(piece.get('start', 0))
        raw_e = float(piece.get('end', 0))
        a = max(0.0, min(limit, raw_s))
        b = max(0.0, min(limit, raw_e))
        if b <= a or a < previous - .001:
            if recover:
                a = max(a, previous)
                b = max(a + .01, b)
                repaired.add(piece_index)
            else:
                raise ValueError('Some words have uncertain timing. Try a shorter audio range with only its matching lyrics.')
        a = max(a, previous)
        previous = b
        length = len(''.join(piece['word'].split()))
        spans.append((cursor, cursor + length, a + offset, b + offset, piece_index in repaired))
        cursor += length
    cues, cursor, index = [], 0, 0
    for line in lines:
        words = []
        estimated = False
        for text in line.split():
            end = cursor + len(text)
            while index < len(spans) and spans[index][1] <= cursor:
                index += 1
            matches = []
            j = index
            while j < len(spans) and spans[j][0] < end:
                matches.append(spans[j])
                j += 1
            if not matches:
                raise ValueError('Missing word timings. Try a shorter section.')
            estimated = estimated or any(span[4] for span in matches)
            words.append(dict(text=text, start=matches[0][2], end=matches[-1][3]))
            cursor = end
        prev_w = words[0]['start']
        for w in words:
            if w['start'] < prev_w:
                w['start'] = prev_w
            if w['end'] <= w['start']:
                w['end'] = w['start'] + 0.01
            prev_w = w['end']
        cue = dict(text=line, start=words[0]['start'], end=words[-1]['end'], words=words)
        if estimated:
            cue['karaoke'] = dict(state='review', note='Some uncertain word timings were estimated between audio anchors. Listen and adjust or retry this line.')
        cues.append(cue)
    for k in range(len(cues) - 1):
        if cues[k]['end'] > cues[k+1]['start']:
            cues[k]['end'] = cues[k+1]['start']
    for cue in cues:
        if cue.get('words'):
            c_s, c_e = cue['start'], cue['end']
            prev_w = c_s
            n_w = len(cue['words'])
            for idx, w in enumerate(cue['words']):
                w['start'] = max(prev_w, min(c_e - 0.001 * (n_w - idx), float(w['start'])))
                w['end'] = max(w['start'] + 0.001, min(c_e - 0.001 * (n_w - 1 - idx), float(w['end'])))
                prev_w = w['end']
            cue['words'][0]['start'] = c_s
            cue['words'][-1]['end'] = c_e
            if recover and any(w['end'] - w['start'] > 4.0 for w in cue['words']) and cue.get('karaoke', {}).get('state') != 'review':
                cue['karaoke'] = dict(state='review', note='Long stretched word timing detected (sustained note or instrumental gap); listen and check this line.')
    return validate_edit(dict(cues=cues), duration)['cues']


def normalize_lyric_text(text):
    """Normalize text for cross-script, multilingual phonetic matching."""
    text = unicodedata.normalize('NFD', str(text).lower())
    text = ''.join(c for c in text if unicodedata.category(c) != 'Mn')
    text = unicodedata.normalize('NFC', text)
    text = re.sub(r'[^\w\s]', '', text)
    return ' '.join(text.split())


def distribute_words_in_cue(words_text: list[str], cue_start: float, cue_end: float) -> list[dict[str, Any]]:
    if not words_text:
        return []
    n = len(words_text)
    cue_start = float(cue_start)
    cue_end = float(cue_end)
    if cue_end <= cue_start:
        cue_end = cue_start + max(0.05, 0.005 * n)
    total = cue_end - cue_start

    char_lens = [max(1, len(w)) for w in words_text]
    total_chars = sum(char_lens)

    words = []
    curr = cue_start
    for i, (wt, clen) in enumerate(zip(words_text, char_lens)):
        if i == n - 1:
            w_start = curr
            w_end = cue_end
        else:
            fraction = clen / total_chars
            w_start = curr
            rem_words = n - 1 - i
            max_end = cue_end - (rem_words * 0.001)
            raw_end = curr + fraction * total
            w_end = min(max_end, max(w_start + 0.001, raw_end))

        w_start = max(cue_start, min(cue_end - 0.001, w_start))
        w_end = max(w_start + 0.001, min(cue_end, w_end))
        words.append(dict(text=wt, start=w_start, end=w_end))
        curr = w_end

    return words


def match_lyrics_to_heard_words(cues, lyrics, duration):
    """Supplied lines timed from the words the app heard, or None when too little of them matches."""
    lines = lyric_match.match(cues, lyrics, duration)
    if not lines:
        return None
    originals = {}
    for cue in cues:
        originals.setdefault((normalize_lyric_text(cue['text']), round(cue['start'], 1)), cue)
    for line in lines:
        reason = line.pop('reason')
        line['karaoke'] = dict(state='review', note=reason) if reason else dict(state='aligned', note='Timed from the words the app heard.')
        same = originals.get((normalize_lyric_text(line['text']), round(line['start'], 1)))
        if same and same.get('karaoke'):
            line['karaoke'] = copy.deepcopy(same['karaoke'])
    try:
        return validate_edit(dict(cues=lines), duration)['cues']
    except ValueError:
        return None


LISTENED_NEAR = 3.0


def prefer_listened(kept, listened):
    """Two timings of the same lines: ``kept`` from the transcription and ``listened`` from matching the lyrics to the voice.

    On seven real songs the second was finer, but now and then it put a line far away. So it counts where it is sure of
    itself and both agree on the place. A line they put in different places keeps the first and is marked. Lines
    somebody timed by hand always stay.
    """
    def state(line):
        return (line.get('karaoke') or {}).get('state')
    if len(kept) != len(listened):
        return kept
    open_lines = [state(a) not in {'checked', 'edited'} and state(b) != 'review' for a, b in zip(kept, listened)]
    near = [abs(a['start'] - b['start']) <= LISTENED_NEAR for a, b in zip(kept, listened)]
    use = [free and close for free, close in zip(open_lines, near)]
    settled = False
    while not settled:  # a listened line may not run into a neighbour that keeps its time
        settled = True
        for i in range(len(use) - 1):
            first, second = (listened if use[i] else kept)[i], (listened if use[i + 1] else kept)[i + 1]
            if use[i] != use[i + 1] and first['end'] > second['start']:
                use[i] = use[i + 1] = settled = False
    result = [copy.deepcopy(b if used else a) for used, a, b in zip(use, kept, listened)]
    for line, free, close in zip(result, open_lines, near):
        if free and not close:
            line['karaoke'] = dict(state='review', note='The app heard this line in two places. Listen and check the timing.')
    return result


def match_lyrics_to_transcription(cues, lyrics, duration):
    """Match user's supplied lyrics to existing timed transcription cues using global sequence alignment.

    Replaces transcription text using ONLY supplied lyrics, preserves valid line timings,
    and flags unmatched or uncertain lines for listening review.
    """
    if not cues:
        raise ValueError('No existing transcription lines to match against. Transcribe the audio first.')
    if not lyrics:
        raise ValueError('Paste your correct lyrics first.')
    by_word = match_lyrics_to_heard_words(cues, lyrics, duration)
    if by_word:
        return by_word

    N = len(lyrics)
    M = len(cues)
    if N * M > 1_000_000:
        raise ValueError('Choose a shorter caption range to correct; this selection is too large to match safely.')

    # Compute similarity matrix between supplied lyrics and transcribed cues
    sim = [[0.0] * M for _ in range(N)]
    for i in range(N):
        l_norm = normalize_lyric_text(lyrics[i])
        l_words = set(l_norm.split())
        for j in range(M):
            c_norm = normalize_lyric_text(cues[j]['text'])
            c_words = set(c_norm.split())
            ratio = SequenceMatcher(None, l_norm, c_norm).ratio()
            jaccard = len(l_words & c_words) / max(1, len(l_words | c_words))
            sim[i][j] = max(ratio, jaccard)

    # Needleman-Wunsch global sequence alignment to preserve chronological ordering
    dp = [[-1e9] * (M + 1) for _ in range(N + 1)]
    back: list[list[Any]] = [[None] * (M + 1) for _ in range(N + 1)]
    dp[0][0] = 0.0

    gap_lyric = -0.15
    gap_cue = -0.10

    for i in range(N + 1):
        for j in range(M + 1):
            if i == 0 and j == 0:
                continue
            best = -1e9
            move = None
            if i > 0 and j > 0:
                score = dp[i-1][j-1] + (sim[i-1][j-1] * 2.0 - 0.5)
                if score > best:
                    best = score
                    move = ('match', i-1, j-1)
            if i > 0:
                score = dp[i-1][j] + gap_lyric
                if score > best:
                    best = score
                    move = ('skip_lyric', i-1, j)
            if j > 0:
                score = dp[i][j-1] + gap_cue
                if score > best:
                    best = score
                    move = ('skip_cue', i, j-1)
            dp[i][j] = best
            back[i][j] = move

    # Traceback
    i, j = N, M
    pairs = []
    while i > 0 or j > 0:
        move = back[i][j]
        if move is None:
            break
        kind = move[0]
        if kind == 'match':
            pairs.append((i-1, j-1, sim[i-1][j-1]))
            i -= 1
            j -= 1
        elif kind == 'skip_lyric':
            pairs.append((i-1, None, 0.0))
            i -= 1
        else:
            pairs.append((None, j-1, 0.0))
            j -= 1

    pairs.reverse()

    # Build intermediate cue list
    items: list[dict[str, Any]] = []
    for l_idx, c_idx, score in pairs:
        if l_idx is not None and c_idx is not None:
            c = cues[c_idx]
            items.append({
                'text': lyrics[l_idx],
                'start': c['start'],
                'end': c['end'],
                'score': score,
                'matched': True,
                'original': c
            })
        elif l_idx is not None:
            items.append({
                'text': lyrics[l_idx],
                'start': None,
                'end': None,
                'score': 0.0,
                'matched': False
            })

    usual_length = min(6.0, max(0.5, statistics.median(c['end'] - c['start'] for c in cues)))
    # Step 1: Assign valid line timing windows to all items
    k = 0
    while k < len(items):
        if items[k]['start'] is not None:
            k += 1
            continue
        k_start = k
        while k < len(items) and items[k]['start'] is None:
            k += 1
        k_end = k
        run_len = k_end - k_start

        prev_idx = k_start - 1 if k_start > 0 else None
        next_idx = k_end if k_end < len(items) else None

        prev_end = items[prev_idx]['end'] if prev_idx is not None else 0.0
        next_start = items[next_idx]['start'] if next_idx is not None else duration

        gap = next_start - prev_end
        if gap >= 0.5 * run_len:
            # A line that was not heard is as long as the others, not as long as the pause it falls in.
            step = min(gap / run_len, usual_length)
            first_start = prev_end if prev_idx is not None or next_idx is None else next_start - step * run_len
            for r_i in range(k_start, k_end):
                items[r_i]['start'] = first_start + (r_i - k_start) * step
                items[r_i]['end'] = first_start + (r_i - k_start + 1) * step
        elif prev_idx is not None and (items[prev_idx]['end'] - items[prev_idx]['start']) >= 1.5 * (run_len + 1):
            span_start = items[prev_idx]['start']
            span_end = next_start
            total_span = span_end - span_start
            all_lines = [items[prev_idx]] + [items[r] for r in range(k_start, k_end)]
            lens = [max(1, len(it['text'])) for it in all_lines]
            tot_lens = sum(lens)
            curr = span_start
            for l_i, it in enumerate(all_lines):
                fraction = lens[l_i] / tot_lens
                it['start'] = curr
                it['end'] = span_end if l_i == len(all_lines) - 1 else curr + fraction * total_span
                curr = it['end']
        elif next_idx is not None and (items[next_idx]['end'] - items[next_idx]['start']) >= 1.5 * (run_len + 1):
            span_start = prev_end
            span_end = items[next_idx]['end']
            total_span = span_end - span_start
            all_lines = [items[r] for r in range(k_start, k_end)] + [items[next_idx]]
            lens = [max(1, len(it['text'])) for it in all_lines]
            tot_lens = sum(lens)
            curr = span_start
            for l_i, it in enumerate(all_lines):
                fraction = lens[l_i] / tot_lens
                it['start'] = curr
                it['end'] = span_end if l_i == len(all_lines) - 1 else curr + fraction * total_span
                curr = it['end']
        else:
            slice_dur = 0.5
            total_needed = slice_dur * run_len
            avail = max(0.0, next_start - prev_end)
            if avail >= total_needed:
                step = avail / run_len
                for r_i in range(k_start, k_end):
                    items[r_i]['start'] = prev_end + (r_i - k_start) * step
                    items[r_i]['end'] = prev_end + (r_i - k_start + 1) * step
            else:
                step = max(0.05, avail / run_len) if avail > 0 else 0.1
                for r_i in range(k_start, k_end):
                    items[r_i]['start'] = prev_end + (r_i - k_start) * step
                    items[r_i]['end'] = prev_end + (r_i - k_start + 1) * step

    # Step 2: Strict monotonicity and non-overlapping pass on all cue line boundaries
    prev = 0.0
    for it in items:
        s = round(max(prev, min(duration - 0.05, it['start'])), 3)
        e = round(max(s + 0.05, min(duration, it['end'])), 3)
        it['start'] = s
        it['end'] = e
        prev = e

    # Backwards pass if any cue exceeded duration
    if items and items[-1]['end'] > duration:
        overflow = items[-1]['end'] - duration
        for it in reversed(items):
            it['end'] = round(max(0.05, it['end'] - overflow), 3)
            it['start'] = round(max(0.0, min(it['end'] - 0.05, it['start'] - overflow)), 3)

    for it in items:
        it['start'] = round(it['start'], 3)
        it['end'] = round(it['end'], 3)

    # Step 3: Now that all cue boundaries are 100% final and non-overlapping, generate word timings
    final_cues: list[dict[str, Any]] = []
    for it in items:
        words_text = it['text'].strip().split()
        if not words_text:
            continue
        words = distribute_words_in_cue(words_text, it['start'], it['end'])

        if not it['matched']:
            karaoke = dict(state='review', note='Unmatched lyric line — timing estimated between surrounding cues. Listen and adjust.')
        elif it['score'] < 0.45:
            karaoke = dict(state='review', note=f'Low confidence match ({int(it["score"]*100)}%). Verify line timing.')
        else:
            karaoke = dict(state='estimated', note='The line keeps its time. The time of each word in it is an estimate.')

        original = it.get('original')
        if original and original['text'] == it['text'] and original['start'] == it['start'] and original['end'] == it['end'] and original.get('words'):
            words = copy.deepcopy(original['words'])
            karaoke = copy.deepcopy(original.get('karaoke', dict(state='aligned', note='Existing word timings retained.')))

        final_cues.append(dict(
            start=it['start'],
            end=it['end'],
            text=it['text'],
            words=words,
            karaoke=karaoke
        ))

    return validate_edit(dict(cues=final_cues), duration)['cues']


EMOJI_FONT_CANDIDATES = (
    Path(os.environ.get('WINDIR', r'C:\Windows')) / 'Fonts' / 'seguiemj.ttf',
    Path('/System/Library/Fonts/Apple Color Emoji.ttc'),
    Path('/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf'),
)
# Colour emoji fonts only rasterise at specific strike sizes (Segoe UI Emoji: 109 for 256px output).
EMOJI_FONT_SIZES = {'seguiemj.ttf': 109, 'Apple Color Emoji.ttc': 160, 'NotoColorEmoji.ttf': 109}


def render_emoji_sticker(emoji: str, size: int = 256):
    """Render one emoji as a transparent colour PNG; fail clearly instead of exporting a missing-glyph box."""
    from PIL import Image, ImageDraw
    for font_path in EMOJI_FONT_CANDIDATES:
        if not font_path.exists():
            continue
        try:
            font = ImageFont.truetype(str(font_path), EMOJI_FONT_SIZES.get(font_path.name, 109))
        except OSError:
            continue
        img = Image.new('RGBA', (size, size), (0, 0, 0, 0))
        ImageDraw.Draw(img).text((size // 2, size // 2), emoji, font=font, anchor='mm', embedded_color=True)
        alpha = np.asarray(img)[..., 3]
        if alpha.any():
            return img.crop(img.getbbox()) if img.getbbox() else img
    raise ValueError('No colour emoji font is available on this system. Upload a PNG sticker instead.')


FACE_SQUARE = 0.95  # the square on a face that stickers are measured by, in parts of the longer side of the found face


def detect_face_in_video(video_path: Path, time_sec: float = 0.0, target: str = 'head') -> dict[str, Any]:
    """Detect prominent face at or around time_sec using local OpenCV and return normalized coordinates."""
    if not video_path.exists():
        return dict(found=False, message='Video media not found on disk.')
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return dict(found=False, message='Could not open video file for face tracking.')
    try:
        dur_sec = max(0.1, cap.get(cv2.CAP_PROP_FRAME_COUNT) / max(1.0, cap.get(cv2.CAP_PROP_FPS) or 30.0))
        search_times = [
            time_sec,
            max(0.0, time_sec - 0.25),
            min(dur_sec, time_sec + 0.25),
            max(0.0, time_sec - 0.75),
            min(dur_sec, time_sec + 0.75),
            max(0.0, time_sec - 1.5),
            min(dur_sec, time_sec + 1.5),
        ]

        best_face, eye_y, finder = None, 0.0, None
        frame_w = 0
        frame_h = 0
        best_time = time_sec

        for t in search_times:
            cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, t) * 1000.0)
            ret, frame = cap.read()
            if not ret or frame is None:
                continue
            frame_h, frame_w = frame.shape[:2]
            shrink = min(1.0, face_track.LONG_SIDE / max(frame_h, frame_w))
            picture = cv2.resize(frame, (round(frame_w * shrink), round(frame_h * shrink)), interpolation=cv2.INTER_AREA) if shrink < 1 else frame
            finder = finder or face_track.Finder(picture.shape[1], picture.shape[0])
            faces = [row / shrink for row in finder.rows(picture)[0] if row[-1] >= face_track.CERTAIN_SCORE]
            if faces:
                x, y, wide, high, _, right_eye, _, left_eye = max(faces, key=lambda row: row[2] * row[3])[:8].tolist()
                side = FACE_SQUARE * max(wide, high)
                best_face, eye_y = (x + (wide - side) / 2, y + (high - side) / 2, side, side), (right_eye + left_eye) / 2
                best_time = t
                break

        if best_face is None or frame_w <= 0 or frame_h <= 0:
            return dict(found=False, message='No face detected around this timestamp. Seek to a frame showing the face clearly.')

        fx, fy, fw, fh = best_face
        face_center_x = fx + (fw / 2.0)
        face_center_y = fy + (fh / 2.0)

        norm_w = (fw / frame_w) * 100.0

        if target == 'eyes':
            target_x = round((face_center_x / frame_w) * 100.0)
            target_y = round((eye_y / frame_h) * 100.0)
            scale = round(max(10.0, min(80.0, norm_w * 1.15)))
        elif target == 'head':
            target_x = round((face_center_x / frame_w) * 100.0)
            target_y = round(max(2.0, ((fy - 0.16 * fh) / frame_h) * 100.0))
            scale = round(max(10.0, min(80.0, norm_w * 1.12)))
        else:
            target_x = round((face_center_x / frame_w) * 100.0)
            target_y = round((face_center_y / frame_h) * 100.0)
            scale = round(max(10.0, min(85.0, norm_w * 1.05)))

        return dict(
            found=True,
            x=target_x,
            y=target_y,
            scale=scale,
            time=round(best_time, 2),
            target=target,
            box=dict(x=int(fx), y=int(fy), w=int(fw), h=int(fh))
        )
    finally:
        cap.release()


TRANSLATION_GROUP = 8
SONG_CONTEXT_CHARS = 12000
LEGACY_TRANSLATION_MODELS = {'qwen3-4b-local': 'qwen3-4b'}


def translation_model(settings):
    """Model chosen in the project, or None for "Auto (best for this PC)"."""
    value = str((settings or {}).get('model') or '').strip()
    if not value or value == 'auto':
        return None
    return LEGACY_TRANSLATION_MODELS.get(value, value)


def song_context(cues):
    """Whole-song lyric context when it fits the model's prompt budget, else '' (callers use neighbours)."""
    song = '\n'.join(c['text'] for c in cues)
    return song if len(song) <= SONG_CONTEXT_CHARS else ''


def _model_roles(entry):
    if entry.get('item_id') and ai_catalog.exists(entry['item_id']):
        roles = [r for r in ai_catalog.get(entry['item_id']).get('roles', []) if r in ('helper', 'translator')]
        if roles:
            return roles
    capabilities = set(entry.get('capabilities') or [])
    return ['translator'] + (['helper'] if 'tools' in capabilities else [])


def translation_model_catalog(language=None, texts=()):
    """Installed local models (role badges), the automatic translator for a language and song, and the setup item to offer."""
    models = [{**entry, 'roles': _model_roles(entry)} for entry in ai_llm.available_models()]
    try:
        choice = ai_llm.resolve('translator', model=ai_translate.model_for_song(texts, language), target=language)
        auto = {'available': True, 'model': choice['model'], 'backend': choice['backend'], 'local': True,
                **ai_llm.described(choice['model'])}
    except AIUnavailable as exc:
        auto = {'available': False, 'model': None, 'error': exc.message, 'setup_hint': exc.setup_hint}
    recommended = ai_llm.recommended(ai_hardware.current_profile(), 'translator', ai_hardware.detect(), language)
    setup_item = recommended[0] if recommended else auto.get('setup_hint')
    setup = None
    if setup_item and ai_catalog.exists(setup_item) and all(model['name'] != setup_item for model in models):
        item = ai_catalog.get(setup_item)
        setup = {'item_id': setup_item, 'name': item['name'], 'size_bytes': item.get('size_bytes')}
    return {'models': models, 'auto': auto, 'setup': setup}


@dataclass(frozen=True)
class StudioServices:
    """What the route files outside this one share with it: the project store, the job runner and FFmpeg."""
    lock: Any  # the lock that guards every read and write of a project file
    folder: Callable[[str], Path]
    read: Callable[[str], dict]
    write: Callable[[dict], None]
    ffmpeg: Callable[..., str]
    launch: Callable[..., Any]
    progress_reporter: Callable[..., Callable[[float], None]]
    is_allowed_media: Callable[[str], bool]
    save_dir: Any
    export_saved: Callable[[str], None] | None


def register_captions(app, save_dir, job_started, job_finished, refresh_gallery, allowed_path, export_saved=None):
    bp = Blueprint('captions', __name__)
    root = Path(save_dir) / 'Caption Projects'
    stock_dir = Path(save_dir) / 'Stock Media'
    lock = threading.RLock()

    def is_allowed_media(path_str: str) -> bool:
        if not path_str:
            return False
        if allowed_path(path_str):
            return True
        try:
            target = Path(path_str).resolve()
            return target.parent == stock_dir.resolve() and target.is_file()
        except OSError:
            return False

    def read_stock_keys() -> dict[str, str]:
        key_file = root / 'stock_keys.json'
        stored: dict[str, str] = {}
        if key_file.is_file():
            try:
                raw = json.loads(key_file.read_text(encoding='utf-8'))
                if isinstance(raw, dict):
                    stored = {k: str(raw.get(k, '')).strip() for k in ('pexels', 'pixabay') if raw.get(k)}
            except (OSError, ValueError):
                pass
        for prov, env_name in (('pexels', 'PEXELS_API_KEY'), ('pixabay', 'PIXABAY_API_KEY')):
            if not stored.get(prov) and os.environ.get(env_name):
                stored[prov] = os.environ[env_name].strip()
        return stored

    def folder(pid):
        if not re.fullmatch(r'[a-f0-9]{32}', pid):
            raise ValueError('Invalid project ID.')
        return root / pid

    def recover_translations(data):
        """One-time v5 repair of translations hidden by the v4.x writer bug (backup first)."""
        migrations = data.get('migrations') if isinstance(data.get('migrations'), list) else []
        if lyric_tracks.TRANSLATION_MIGRATION in migrations or data.get('state') == 'busy':
            return
        repaired = copy.deepcopy(data.get('cues', []))
        if not lyric_tracks.migrate_translation_sources(repaired):
            return
        destination = folder(data['id']) / 'project.json'
        backup = destination.parent / 'pre-v5-project.json'
        if destination.exists() and not backup.exists():
            shutil.copy2(destination, backup)
        data['cues'] = repaired
        data['migrations'] = [*migrations, lyric_tracks.TRANSLATION_MIGRATION]
        write(data)

    def read(pid):
        with lock:
            data = json.loads((folder(pid) / 'project.json').read_text(encoding='utf-8'))
            recover_translations(data)
            lyric_tracks.ensure_ids(data.get('cues',[]), data['id'])
            data['style']={**DEFAULT_STYLE,**data.get('style',{})}
            data['layers'] = [caption_layers.filled(layer) for layer in data.get('layers', [])]
            data.setdefault('layer_media', {})
            if data.get('duration'):
                data['studio'] = composition_model.migrate(data, folder(pid))
                # The filter and the effects count as the style has them. When they were just chosen they are only there, and the first change of a clip would lose them.
                data['studio']['settings'].update({key: data['style'][key] for key in composition_model.STYLE_EFFECTS})
                adopt_composition_visualizer(data)
                adopt_old_overlays(data)
                data['missing_assets'] = [key for key, asset in data['studio']['assets'].items() if not composition_model.local_asset(folder(pid), asset).is_file()]
            return data

    def adopt_old_overlays(data):
        """One-time change for a project made before layers: its "Picture on top", sticker and title become layers (backup first)."""
        if data.get('state') == 'busy' or not layer_media.has_old_overlays(data):
            return
        destination = folder(data['id']) / 'project.json'
        backup = destination.parent / 'pre-layers-project.json'
        if destination.exists() and not backup.exists():
            shutil.copy2(destination, backup)
        layer_media.adopt_old_overlays(data, folder(data['id']), ffmpeg)
        write(data)

    def write(data):
        with lock:
            lyric_tracks.ensure_ids(data.get('cues',[]), data['id'])
            destination = folder(data['id']) / 'project.json'
            if destination.exists() and not (destination.parent / 'pre-translation-project.json').exists():
                shutil.copy2(destination, destination.parent / 'pre-translation-project.json')
            if destination.exists() and not (destination.parent / 'pre-v3.1.4-project.json').exists():
                shutil.copy2(destination, destination.parent / 'pre-v3.1.4-project.json')
            if destination.exists() and data.get('studio') and not (destination.parent / 'pre-studio-project.json').exists():
                old = json.loads(destination.read_text(encoding='utf-8'))
                if old.get('duration') and not old.get('studio'):
                    shutil.copy2(destination, destination.parent / 'pre-studio-project.json')
            temporary = destination.with_suffix('.tmp')
            temporary.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
            # Antivirus/indexers can briefly hold Windows files without delete sharing.
            for attempt in range(6):
                try:
                    os.replace(temporary, destination)
                    break
                except PermissionError:
                    if attempt == 5:
                        raise
                    time.sleep(.05 * (attempt + 1))

    cancel_events: dict[str, threading.Event] = {}

    def ffmpeg(args, cwd, progress=None):
        from assets import hwaccel
        runner, args, script = progress_runner(progress) if progress else process.run, list(args), None
        if '-filter_complex' in args and len(args[args.index('-filter_complex') + 1]) > LONGEST_GRAPH:
            # Windows takes about 32,700 characters for a whole command, and many clips need more than that. FFmpeg reads a long graph from a file.
            place = args.index('-filter_complex')
            script, graph = Path(cwd) / f'.working_{uuid.uuid4().hex[:12]}.graph', args[place + 1]
            args[place:place + 2] = ['-/filter_complex', script.name]
        try:
            if script:
                script.write_text(graph, encoding='utf-8')
            result = hwaccel.run_render([imageio_ffmpeg.get_ffmpeg_exe(), '-nostdin', '-y', *args], cwd=cwd, runner=runner)
        finally:
            if script:
                script.unlink(missing_ok=True)
        if result.returncode:
            said = result.stderr.decode('utf-8', errors='replace')
            print('Captions Studio: the video engine stopped:', said[-3000:].encode('ascii', 'replace').decode())  # for the log; the person gets it in plain words
            told = str(media_export.ExportError(said))
            raise ValueError(VIDEO_STOPPED if told == media_export.FAILED else told)
        return getattr(result, 'video_encoder', '')

    def progress_reporter(d, label, total):
        """Write '<label> NN%' into the project status at most every 0.75 s."""
        last = dict(at=0.0, percent=-1)
        def report(seconds):
            percent = max(0, min(99, int(seconds / max(total, .01) * 100)))
            now = time.monotonic()
            if percent != last['percent'] and now - last['at'] >= .75:
                last.update(at=now, percent=percent)
                d['status'] = f'{label} {percent}%'
                write(d)
        return report

    def launch(data, action, work):
        event = threading.Event()
        with lock:
            data['state'], data['status'] = 'busy', action
            write(data)
            cancel_events[data['id']] = event
            job_started()
        def run():
            process.begin_job()
            data.pop('setup_hint', None)
            original = copy.deepcopy(data)
            try:
                # Project-scoped cancel: Stop in this editor ends only this project's job.
                with process.cancellation_scope(event.is_set):
                    work(data, folder(data['id']))
                process.check_cancelled()
                data['state'], data['status'] = 'ready', data.pop('_completion_notice', 'Ready')
                data['revision'] += 1
                refresh_gallery()
            except Exception as exc:
                data.clear()
                data.update(original)
                data['state'], data['status'] = 'error', str(exc)
                if isinstance(exc, AIUnavailable) and exc.setup_hint:
                    # The editor turns this into a [Set up AI] action; nothing is downloaded silently.
                    data['setup_hint'] = exc.setup_hint
            finally:
                try:
                    write(data)
                finally:
                    if cancel_events.get(data['id']) is event:
                        cancel_events.pop(data['id'], None)
                    process.end_job()
                    job_finished()
        threading.Thread(target=run, daemon=True).start()
        return jsonify(data), 202

    @bp.post('/api/captions/<pid>/cancel')
    def cancel_project(pid):
        folder(pid)
        event = cancel_events.get(pid)
        if event is None:
            return jsonify(cancelled=False, status='Nothing is running for this project.')
        event.set()
        return jsonify(cancelled=True, status='Stopping this project’s task… Saved captions are kept.')

    @bp.errorhandler(ValueError)
    @bp.errorhandler(KeyError)
    @bp.errorhandler(TypeError)
    def bad_request(exc):
        return jsonify(error=str(exc)), 400

    @bp.errorhandler(FileNotFoundError)
    def missing(exc):
        return jsonify(error='Caption project or media not found.'), 404

    @bp.errorhandler(ConsentRequired)
    def consent_required(exc):
        return jsonify(error=exc.message, setup_hint=exc.setup_hint, consent_required=True), 409

    @bp.errorhandler(AIUnavailable)
    def ai_unavailable(exc):
        return jsonify(error=exc.message, setup_hint=exc.setup_hint), 424

    @bp.get('/captions')
    def editor():
        if not session.get('authorized') or not session.get('api_token'):
            # Same as the main screen: a window that is opened here again may have lost its session.
            session.update(authorized=True, api_token=uuid.uuid4().hex)
        refresh_custom_fonts()  # a font whose file is gone is offered as a download again
        return languages.page(render_template('captions.html', api_token=session['api_token'], languages=composition_model.LANGUAGES,
                                              font_downloads=font_downloads.offered(CUSTOM_FONTS)))

    @bp.get('/api/captions')
    def projects():
        result = []
        with lock:
            for path in root.glob('*/project.json'):
                try:
                    d = json.loads(path.read_text(encoding='utf-8'))
                    last_export = library_files.where_now(save_dir, d.get('last_export_path', ''))
                    result.append(dict(id=d['id'], name=d['name'], origin_path=library_files.where_now(save_dir, d.get('origin_path', '')),
                                       lines=len(d.get('cues', [])), updated=path.stat().st_mtime,
                                       duration=d.get('duration', 0), state=d.get('state', 'ready'), preview=d.get('preview') or 'preview.mp4',
                                       last_export_path=last_export if last_export and Path(last_export).is_file() else ''))
                except (OSError, ValueError, KeyError):
                    pass
        result.sort(key=lambda item: item['updated'], reverse=True)
        return jsonify(result)

    @bp.post('/api/captions')
    def create():
        pid = uuid.uuid4().hex
        destination = folder(pid)
        upload = request.files.get('video')
        song = request.files.get('audio')
        path = request.form.get('path', '')
        source = Path(path) if path else None
        saved_song = request.form.get('audio_path', '')
        if saved_song and not (is_allowed_media(saved_song) and Path(saved_song).is_file()):
            raise ValueError('Choose a song from your library.')
        if saved_song:
            name = Path(saved_song).name
        elif song and song.filename:
            name = song.filename
        elif upload and upload.filename:
            name = upload.filename
        elif source is not None and allowed_path(str(source)) and source.is_file():
            name = source.name
        else:
            raise ValueError('Choose a video from your library or upload one.')
        extension = Path(name).suffix.lower()
        # A saved video can be the song too: only its sound is used.
        if (saved_song and extension not in SONG_FILES | VIDEO_FILES) or (song and not saved_song and extension not in SONG_FILES):
            raise ValueError('Choose MP3, WAV, M4A, FLAC or OGG audio.')
        from_song = bool(song or saved_song)
        if not from_song and extension not in VIDEO_FILES:
            raise ValueError('Choose a supported video file.')
        composition = None
        background = None
        bg_path = ''
        bg_ext = ''
        if from_song:
            shapes = composition_model.SHAPES
            shape = request.form.get('shape', 'portrait')
            if shape not in shapes:
                raise ValueError('Choose portrait, square or landscape.')
            color = request.form.get('color', '#141526')
            if not re.fullmatch(r'#[0-9a-fA-F]{6}', color):
                raise ValueError('Choose a valid background color.')
            background = request.files.get('background')
            bg_path = request.form.get('background_path', '')
            if bg_path and (not is_allowed_media(bg_path) or not Path(bg_path).is_file()):
                raise ValueError('Choose a background from your library.')
            bg_name = (background.filename if background and background.filename else bg_path) or ''
            bg_ext = Path(bg_name).suffix.lower() if bg_name else ''
            if (background or bg_path) and bg_ext not in {'.png','.jpg','.jpeg','.webp','.mp4','.mov','.mkv','.webm'}:
                raise ValueError('Choose a photo or video background.')
            composition = dict(shape=shape, color=color)
            if (background or bg_path) and request.form.get('stock_provenance'):
                composition['provenance'] = composition_model.validate_provenance(
                    json.loads(request.form.get('stock_provenance', '{}'))
                )
        destination.mkdir(parents=True)
        media = destination / ('original.mp4' if from_song else 'original' + extension)
        if from_song:
            song_file = destination / ('song' + extension)
            if saved_song:
                shutil.copy2(saved_song, song_file)
            else:
                song.save(song_file)
            bg_file = destination / ('background' + bg_ext) if background or bg_path else None
            if background and bg_file is not None:
                background.save(bg_file)
            elif bg_path and bg_file is not None:
                shutil.copy2(bg_path, bg_file)
        elif upload:
            upload.save(media)
        elif source is not None:
            shutil.copy2(source, media)
        data = dict(id=pid, name=name[:200], source=media.name, state='busy', status='Preparing video',
                    revision=0, cues=[], style={**DEFAULT_STYLE, 'greek_match': True}, width=0, height=0, duration=0, peaks=[], timing='manual', exports=[],
                    **({'origin_path': str(source)} if source is not None else {}))
        if from_song and request.form.get('visualizer') == 'true':
            data['style'].update(visualizer=True, visualizer_style='waveform')
        def prepare(d, f):
            nonlocal media, bg_file
            small = "scale=w='min(720,iw)':h='min(720,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2"
            if from_song:
                # Decode a bounded audio file first: arbitrary metadata durations cannot create runaway renders.
                ffmpeg(['-i', song_file.name, '-t', '1200.1', '-vn', '-ac', '1', '-ar', '16000', '-c:a', 'pcm_s16le', 'duration.wav'], f)
                try:
                    with wave.open(str(f / 'duration.wav'), 'rb') as audio:
                        seconds = audio.getnframes() / audio.getframerate()
                    number(seconds, .1, 1200)
                finally:
                    (f / 'duration.wav').unlink(missing_ok=True)
                if bg_file and bg_ext not in composition_model.IMAGES:
                    bg_file = hdr.settle(bg_file, ffmpeg, lambda seconds: progress_reporter(d, 'Getting your clip ready…', seconds))
                width, height = shapes[shape]
                args = ['-i', song_file.name]
                if bg_file:
                    args += ([] if bg_ext in composition_model.IMAGES else ['-stream_loop','-1']) + ['-i',bg_file.name]
                else:
                    args += ['-f','lavfi','-i',f'color=c={color}:s={width}x{height}:r=30,format=gbrp']
                # A picture or a plain colour is stored the way players read an HD video; a clip stays as it is.
                stored = ',scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,setparams=colorspace=bt709' if not bg_file or bg_ext in composition_model.IMAGES else ''
                graph = f'[1:v]scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},setsar=1{stored}'
                if bg_file and bg_ext in composition_model.IMAGES:
                    graph += ',loop=loop=-1:size=1:start=0'  # repeated after it was made small: to resize a large photo for every picture took minutes
                # The video and its small copy for the preview are written in one go.
                graph += f',fps=30,split=2[out][large];[large]{small}[small]'
                sound = ['-map','0:a:0','-t',str(seconds),'-pix_fmt','yuv420p','-c:a','aac','-movflags','+faststart']
                ffmpeg([*args,'-filter_complex',graph,'-map','[out]',*sound,'-c:v','libx264','-preset','ultrafast','-crf','18','-b:a','256k',media.name,
                        '-map','[small]',*sound,'-c:v','libx264','-preset','veryfast','-crf','24','preview.mp4'], f, progress_reporter(d, 'Preparing preview and waveform…', seconds))
                d['composition'] = composition
                d['style']['position'] = 65
            else:
                media = hdr.settle(media, ffmpeg, lambda seconds: progress_reporter(d, 'Getting your clip ready…', seconds))
                d['source'] = media.name
            capture = cv2.VideoCapture(str(media))
            try:
                fps = capture.get(cv2.CAP_PROP_FPS)
                d['width'], d['height'] = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH)), int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
                d['duration'] = capture.get(cv2.CAP_PROP_FRAME_COUNT) / fps if fps > 0 else 0
            finally:
                capture.release()
            number(d['duration'], .1, 7200)
            if min(d['width'], d['height']) < 2 or max(d['width'], d['height']) > 8192:
                raise ValueError('Could not read video dimensions (maximum 8192 pixels).')
            if not from_song:
                ffmpeg(['-i', media.name, '-map', '0:v:0', '-map', '0:a:0?', '-vf', small, '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '24', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-movflags', '+faststart', 'preview.mp4'], f, progress_reporter(d, 'Preparing preview and waveform…', d['duration']))
            result = process.run([imageio_ffmpeg.get_ffmpeg_exe(), '-i', str(media), '-vn', '-ac', '1', '-ar', '1000', '-f', 'f32le', '-'], capture_output=True)
            if result.returncode == 0 and result.stdout:
                values = np.frombuffer(result.stdout, dtype='<f4')
                d['peaks'] = [round(float(np.max(np.abs(chunk))), 4) for chunk in np.array_split(values, min(4000, len(values))) if len(chunk)]
            d['studio'] = composition_model.migrate(d, f)
        return launch(data, 'Preparing preview and waveform…', prepare)

    # Changing the clips, going back to an earlier version, and Export live in captions_video.py.
    import captions_live  # imported here, like the next one, because they build on modules that build on this one
    from captions_video import register_video_routes
    services = StudioServices(lock=lock, folder=folder, read=read, write=write, ffmpeg=ffmpeg, launch=launch,
                              progress_reporter=progress_reporter, is_allowed_media=is_allowed_media,
                              save_dir=save_dir, export_saved=export_saved)
    register_video_routes(bp, services)
    own_sounds = my_sounds.Sounds(Path(save_dir) / my_sounds.FOLDER)
    layer_media.register_layer_routes(bp, services, own_sounds)
    my_sounds.register_sound_routes(bp, own_sounds, lock, is_allowed_media, ffmpeg)
    from captions_follow import register_follow_routes
    register_follow_routes(bp, services)

    @bp.post('/api/captions/<pid>/track-face')
    def track_face(pid):
        incoming = request.get_json() or {}
        time_sec = float(incoming.get('time', 0.0))
        target = str(incoming.get('target', 'head')).lower()
        if target not in {'head', 'eyes', 'center'}:
            target = 'head'
        with lock:
            data = read(pid)
        f = folder(pid)
        if data.get('live'):
            with captions_live.picture_at(data, f, time_sec, ffmpeg) as picture:
                if picture is None:
                    return jsonify(found=False, message='No clip shows at the red line.')
                return jsonify(detect_face_in_video(picture, time_sec=0.0, target=target))
        with lock:
            candidates = [
                f / data.get('preview', 'preview.mp4'),
                f / 'preview.mp4',
                f / data.get('source', 'original.mp4'),
                f / 'original.mp4'
            ]
            if data.get('studio', {}).get('assets', {}).get('background', {}).get('file'):
                candidates.append(f / data['studio']['assets']['background']['file'])
            video_file = next((p for p in candidates if p.exists() and p.is_file()), None)
            if not video_file:
                return jsonify(found=False, message='No video file found in this project to track.')
        result = detect_face_in_video(video_file, time_sec=time_sec, target=target)
        return jsonify(result)

    @bp.post('/api/captions/<pid>/duplicate')
    def duplicate(pid):
        with lock:
            d = read(pid)
            if d['state']=='busy' or request.get_json().get('revision') != d['revision']:
                return jsonify(error='Reload the project before duplicating.'),409
            old_folder = folder(pid)
            d['id'] = uuid.uuid4().hex
            target = folder(d['id'])
            target.mkdir(parents=True)
            names = {d['source'],d.get('preview','preview.mp4')}
            names.update(name for a in d['studio']['assets'].values() for name in (a['file'], a.get('view')) if name)
            names.update(f"loud_{Path(a['file']).stem}.npy" for a in d['studio']['assets'].values())
            names.update(captions_live.beats_name(a) for a in d['studio']['assets'].values())
            # The copy has no undo to bring a deleted layer back, so it takes only the files its layers show.
            shown = {layer['media'] for layer in d['layers'] if layer['media']}
            shown |= {d['layer_media'][key]['cut_from'] for key in shown if d['layer_media'].get(key, {}).get('cut_from') in d['layer_media']}
            d['layer_media'] = {key: {k: v for k, v in entry.items() if k != 'unused_since'} for key, entry in d['layer_media'].items() if key in shown}
            names.update(layer_media.media_files(d))
            names.update(captions_live.better_files(d))
            names.update(f"faces_{a['file']}.json" for a in [*d['studio']['assets'].values(), *(a['made_of'] for a in d['studio']['assets'].values() if a.get('made_of'))])
            names.update(person_mask.files_of(d))
            names.update(a['made_of']['file'] for a in d['studio']['assets'].values() if (a.get('made_of') or {}).get('kind') == 'curve')  # to change the curve later
            try:
                for name in names:
                    source = composition_model.local_asset(old_folder,dict(file=name))
                    if source.is_file(): shutil.copy2(source,target/name)
                d.update(name=(d['name']+' — copy')[:200],revision=0,exports=[],state='ready',status='Project duplicated')
                for key in ('composition_backup','narration_backup','last_render','last_export_path','spare_assets'): d.pop(key,None)
                if d.get('held'): d['held'] = {**d['held'], 'layers': {}}
                for wav in old_folder.glob('narr_*.wav'):
                    if wav.is_file(): shutil.copy2(wav, target / wav.name)
                write(d)
            except Exception:
                shutil.rmtree(target)
                raise
            return jsonify(d),201

    @bp.get('/api/captions/<pid>')
    def project(pid):
        return jsonify(read(pid))

    @bp.put('/api/captions/<pid>')
    def save(pid):
        incoming = request.get_json()
        with lock:
            data = read(pid)
            if data['state'] == 'busy' or incoming.get('revision') != data['revision']:
                return jsonify(error='Project changed or is processing. Reload it before saving.'), 409
            data.update(validate_edit(incoming, data['duration']))
            settings = incoming.get('translation_settings',data.get('translation_settings',{}))
            if not isinstance(settings,dict): raise ValueError('Invalid translation settings.')
            data['translation_settings'] = {key:str(settings.get(key,''))[:limit] for key,limit in [('notes',4000),('glossary',4000),('model',200)]}
            if 'layers' in incoming:
                data['layers'] = caption_layers.validate(incoming['layers'], data['layer_media'], data['duration'])
                layer_media.forget_unused(data, folder(pid))
            if data.get('studio'):
                data['studio'] = composition_model.schema(data['studio']['assets'], data['studio']['settings'], data['style'])
            data['revision'] += 1
            data['timing'] = incoming.get('timing', 'edited')
            if data['timing'] not in {'manual', 'estimated', 'automatic', 'aligned', 'imported', 'edited'}:
                data['timing'] = 'edited'
            write(data)
        return jsonify(data)

    @bp.post('/api/captions/<pid>/import')
    def import_file(pid):
        data = read(pid)
        text = request.get_json().get('text', '')
        if len(text) > 2_000_000:
            raise ValueError('Subtitle file is too large.')
        cues, left_out = parse_subtitles(text, data['duration'])
        return jsonify(cues=cues, left_out=left_out)

    @bp.get('/api/captions/<pid>/own-subtitles')
    def own_subtitles_of(pid):
        """The lines of the subtitles that the creator uploaded with this video. ``language`` is null when there are none."""
        data = read(pid)
        found = own_subtitles.of(library_files.where_now(save_dir, data.get('origin_path')))
        if not found or data['state'] == 'busy':
            return jsonify(language=None, cues=[])
        path, language = found
        try:
            cues = own_subtitles.lines(path.read_text(encoding='utf-8', errors='replace'), data['duration'])
            cues = validate_edit(dict(cues=cues), data['duration'])['cues'] if cues else []
        except (OSError, ValueError) as exc:
            print(f'The subtitles beside this video could not be read: {exc}', flush=True)
            cues = []
        return jsonify(language=language if cues else None, name=composition_model.LANGUAGES.get(language, language.upper()), cues=cues)

    @bp.post('/api/captions/<pid>/transcribe')
    def recognize(pid):
        with lock:
            data = read(pid)
            if data['state'] == 'busy':
                return jsonify(error='Wait for the current task.'), 409
            language = request.get_json().get('language', '').strip()
            if language and not re.fullmatch(r'[a-z]{2,3}', language):
                raise ValueError('Use a language code such as en or el, or leave Auto selected.')
            def work(d, f):
                with captions_live.heard(d, f, ffmpeg) as sound:
                    ffmpeg(['-i', sound, '-vn', '-ac', '1', '-ar', '16000', 'speech.wav'], f)
                try:
                    result = asr.transcribe(str(f / 'speech.wav'), word_timestamps=True, language=language or None)
                    process.check_cancelled()
                    cues = []
                    for segment in result.get('segments', []):
                        start = max(0, float(segment['start']))
                        end = min(d['duration'], float(segment['end']))
                        if cues:
                            start = max(start, cues[-1]['end'])
                        text = segment['text'].strip()
                        if end <= start or not text:
                            continue
                        words = []
                        previous = start
                        for w in segment.get('words', []):
                            a, b = max(previous, float(w['start'])), min(end, float(w['end']))
                            if b > a and w['word'].strip():
                                words.append(dict(start=a, end=b, text=w['word'].strip()))
                                previous = b
                        if ' '.join(w['text'] for w in words).split() != text.split():
                            words = []
                        cues.append(dict(start=start, end=end, text=text, words=words))
                    if not cues:
                        raise ValueError('No speech detected. Paste lyrics or import subtitles instead.')
                    d.update(validate_edit(dict(cues=cues, style=d['style']), d['duration']))
                    d['timing'] = 'automatic'
                    heard_by = ((result.get('meta') or {}).get('name') if isinstance(result, dict) else None) or _speech_name()
                    if heard_by:
                        d['_completion_notice'] = f'Transcribed with {heard_by}.'
                finally:
                    (f / 'speech.wav').unlink(missing_ok=True)
            heard_by = _speech_name()
            transcribe_label = listening_words(heard_by, data.get('duration') or 0)
            return launch(data, transcribe_label, work)

    @bp.post('/api/captions/<pid>/karaoke')
    def karaoke(pid):
        with lock:
            data = read(pid)
            options = request.get_json()
            if data['state'] == 'busy' or options.get('revision') != data['revision']:
                return jsonify(error='Project changed or is processing. Reload before syncing.'), 409
            if not data['cues']:
                raise ValueError('Import subtitles or add caption lines first.')
            language = options.get('language', 'auto')
            if language not in {'auto', *composition_model.LANGUAGES, *composition_model.MIXED}:
                raise ValueError('Choose a supported alignment language.')
            index = options.get('index')
            if index is not None and (type(index) is not int or not 0 <= index < len(data['cues'])):
                raise ValueError('Select a valid caption line.')
            indices = list(range(len(data['cues']))) if index is None else [index]
            if options.get('only_review'):
                indices = [i for i in indices if not data['cues'][i].get('words') or data['cues'][i].get('karaoke',{}).get('state') in {'review','estimated','edited'}]
            if not indices:
                raise ValueError('No lines need another timing pass.')
            def work(d, f):
                # Decode once, then read bounded cue slices rather than loading a full song into RAM.
                audio_file = f / 'karaoke.wav'
                vocal_file = None
                pending = copy.deepcopy(d['cues'])
                progress_file = f / 'karaoke-progress.json'
                signature = hashlib.sha256(json.dumps([d.get('arrangement') or d['source'], language, pending],ensure_ascii=False).encode()).hexdigest()
                completed = set()
                if options.get('resume'):
                    if not progress_file.exists():
                        raise ValueError('No interrupted karaoke job to resume. Use Add Karaoke or Retry uncertain lines.')
                    progress = json.loads(progress_file.read_text(encoding='utf-8'))
                    if progress.get('signature') != signature:
                        raise ValueError('Lyrics, timing, audio or language changed. Start a new karaoke pass.')
                    recovered = validate_edit(dict(cues=progress['cues']),d['duration'])['cues']
                    completed = {i for i in progress['completed'] if type(i) is int and 0 <= i < len(pending)}
                    for i in completed:
                        pending[i] = recovered[i]
                try:
                    with captions_live.heard(d, f, ffmpeg) as sound:
                        ffmpeg(['-i', sound, '-t', str(d['duration']), '-vn', '-ac', '1',
                                '-ar', '16000', '-c:a', 'pcm_s16le', audio_file.name], f)
                    with wave.open(str(audio_file), 'rb') as audio:
                        for count, i in enumerate(indices):
                            process.check_cancelled()
                            if i in completed:
                                continue
                            cue = pending[i]
                            greek = bool(re.search(r'[\u0370-\u03ff\u1f00-\u1fff]', cue['text']))
                            korean = bool(re.search(r'[\u1100-\u11ff\u3130-\u318f\uac00-\ud7af]', cue['text']))
                            chosen = language if language in composition_model.LANGUAGES else ('ko' if korean else 'el' if greek else 'en')
                            try:
                                if cue['end'] - cue['start'] > 60:
                                    raise ValueError('Line exceeds 60 seconds. Split it before retrying.')
                                audio.setpos(min(audio.getnframes(), round(cue['start']*16000)))
                                samples = np.frombuffer(audio.readframes(round((cue['end']-cue['start'])*16000)), dtype='<i2').astype(np.float32)/32768
                                if not len(samples) or np.max(np.abs(samples)) < .0001:
                                    raise ValueError('No audible audio in this line.')
                                if language == 'auto' or language in composition_model.MIXED:
                                    candidates = composition_model.MIXED.get(language)
                                    if not greek and not korean:
                                        chosen = detect_lyric_language(samples, candidates)
                                result = asr.align_words(samples, cue['text'], chosen)
                                process.check_cancelled()
                                aligned = aligned_cues(result, [cue['text']], cue['start'], d['duration'], cue['end']-cue['start'], recover=True)[0]
                                words = aligned['words']
                                notes = [aligned['karaoke']['note']] if aligned.get('karaoke',{}).get('state') == 'review' else []
                                if (language == 'auto' or language in composition_model.MIXED) and has_mixed_lyric_scripts(cue['text']):
                                    # Whole-line pass gives run boundaries; each script run is re-aligned in its own language.
                                    try:
                                        words, run_languages = refine_script_runs(samples, cue, words, chosen, language, d['duration'])
                                        notes.append(f"Aligned per language ({' + '.join(dict.fromkeys(run_languages))}).")
                                    except ValueError:
                                        process.check_cancelled()
                                        notes.append(f'Per-language alignment was inconsistent; kept the whole-line {chosen} timing.')
                                if any(w['end']-w['start'] < .06 for w in words):
                                    notes.append('Very short word timings; check against the vocals.')
                                if any(w['end']-w['start'] > 4.0 for w in words) and not any('stretched' in n for n in notes):
                                    notes.append('Long stretched word timing detected (sustained note or instrumental gap); listen and check this line.')
                                if has_mixed_lyric_scripts(cue['text']) or language in composition_model.MIXED:
                                    notes.append('Mixed-language selection; check timing or retry this line with a language override.')
                                if words:
                                    c_s, c_e = float(cue['start']), float(cue['end'])
                                    prev_w = c_s
                                    n_w = len(words)
                                    for idx, w in enumerate(words):
                                        w['start'] = max(prev_w, min(c_e - 0.001 * (n_w - idx), float(w['start'])))
                                        w['end'] = max(w['start'] + 0.001, min(c_e - 0.001 * (n_w - 1 - idx), float(w['end'])))
                                        prev_w = w['end']
                                cue['words'] = words
                                cue['karaoke'] = dict(state='review' if notes else 'aligned', note=' '.join(notes), language=chosen)
                            except (ValueError, KeyError, TypeError) as exc:
                                process.check_cancelled()
                                kept = 'Existing word timings were kept.' if cue['words'] else 'No word timings were added.'
                                note = f'{str(exc)[:220]} {kept}'
                                cue['karaoke'] = dict(state='review', note=note, language=chosen)
                            completed.add(i)
                            progress_temp = progress_file.with_suffix('.tmp')
                            progress_temp.write_text(json.dumps(dict(signature=signature,cues=pending,completed=sorted(completed)),ensure_ascii=False),encoding='utf-8')
                            os.replace(progress_temp,progress_file)
                            d['status'] = f'Adding karaoke timing: {count+1}/{len(indices)} lines. Changes apply when the job finishes.'
                            write(d)
                    pending = validate_edit(dict(cues=pending, style=d['style']), d['duration'])['cues']
                    process.check_cancelled()
                    d['karaoke_backup'] = dict(cues=copy.deepcopy(d['cues']), timing=d['timing'])
                    d['cues'] = pending
                    progress_file.unlink(missing_ok=True)
                finally:
                    audio_file.unlink(missing_ok=True)
                    if vocal_file is not None:
                        shutil.rmtree(vocal_file.parent, ignore_errors=True)
            return launch(data, 'Adding karaoke timing while preserving subtitle lines…', work)

    @bp.post('/api/captions/<pid>/restore-karaoke')
    def restore_karaoke(pid):
        with lock:
            d = read(pid)
            if d['state'] == 'busy' or request.get_json().get('revision') != d['revision']:
                return jsonify(error='Project changed or is processing. Reload before restoring.'), 409
            backup = d.get('karaoke_backup')
            if not backup:
                raise ValueError('No previous karaoke version is available.')
            old = dict(cues=d['cues'], timing=d['timing'])
            d.update(cues=backup['cues'], timing=backup['timing'], karaoke_backup=old)
            d['revision'] += 1
            d.update(state='ready', status='Previous caption version restored')
            write(d)
            return jsonify(d)

    def propose_lyrics(data, cues, options):
        # Re-timed lines keep their identity and translations; unchanged text keeps them approved.
        lyric_tracks.carry_identity(data['cues'], cues)
        lyric_tracks.ensure_ids(cues,data['id'])
        validate_edit(dict(cues=cues), data['duration'])
        if options.get('review'):
            data['lyric_proposal'] = dict(id=uuid.uuid4().hex, signature=lyric_signature(data),
                                         cues=cues, start=options.get('start', 0),
                                         end=options.get('end', data['duration']))
            data['_completion_notice'] = 'Lyrics are ready to review. Saved captions have not changed.'
        else:
            data['karaoke_backup'] = dict(cues=copy.deepcopy(data['cues']), timing=data['timing'])
            data.update(cues=cues, timing='aligned')
            data.pop('lyric_proposal', None)

    @bp.post('/api/captions/<pid>/lyric-proposal')
    def accept_lyrics(pid):
        with lock:
            data = read(pid)
            options = request.get_json() or {}
            proposal = data.get('lyric_proposal')
            if data['state'] == 'busy' or options.get('revision') != data['revision']:
                return jsonify(error='Project changed. Reload before reviewing lyrics.'), 409
            if not proposal or options.get('id') != proposal['id']:
                return jsonify(error='This lyric proposal is no longer available.'), 409
            if options.get('action') not in {'apply', 'discard'}:
                raise ValueError('Choose Apply or Discard.')
            if options['action'] == 'apply':
                if proposal['signature'] != lyric_signature(data):
                    return jsonify(error='Captions or audio changed. Discard this proposal and sync again.'), 409
                cues = validate_edit(dict(cues=proposal['cues']), data['duration'])['cues']
                data['karaoke_backup'] = dict(cues=copy.deepcopy(data['cues']), timing=data['timing'])
                data.update(cues=cues, timing='aligned')
            data.pop('lyric_proposal')
            data.update(revision=data['revision'] + 1, state='ready',
                        status='Lyrics applied' if options['action'] == 'apply' else 'Proposal discarded; saved captions kept')
            write(data)
            return jsonify(data)

    def listen_for_lyrics(d, f, lines, language, start, end, options):
        """Time supplied lines by listening: all of them together first, then each line on its own."""
        audio_file = f / 'alignment.wav'
        vocal_file = None
        try:
            with captions_live.heard(d, f, ffmpeg) as sound:
                ffmpeg(['-ss', str(start), '-i', sound, '-t', str(end-start),
                        '-vn', '-ac', '1', '-ar', '16000', '-c:a', 'pcm_s16le', audio_file.name], f)
            with wave.open(str(audio_file), 'rb') as audio:
                samples = np.frombuffer(audio.readframes(audio.getnframes()), dtype='<i2').astype(np.float32) / 32768
            if not samples.size or np.max(np.abs(samples)) < .0001:
                raise ValueError('The selected audio range is silent. Choose a range with vocals.')
            if options.get('isolate_vocals'):
                d['status'] = 'Isolating vocals for cleaner lyric alignment…'
                write(d)
                vocal_file = asr.isolate_vocals(audio_file)
                samples = asr._load_audio(vocal_file)
            progress_file = f / 'lyric-sync-progress.json'
            signature = hashlib.sha256(json.dumps([lyric_signature(d), lines, language, start, end]).encode()).hexdigest()
            completed = 0
            if options.get('resume'):
                if not progress_file.exists():
                    raise ValueError('No interrupted lyric sync is available. Start a new sync.')
                saved = json.loads(progress_file.read_text(encoding='utf-8'))
                if saved.get('signature') != signature:
                    raise ValueError('Lyrics, language, range or project changed. Start a new sync.')
                cues = validate_edit(dict(cues=saved['cues']), d['duration'])['cues']
                if [c['text'] for c in cues] != lines:
                    raise ValueError('Lyric checkpoint text differs. Start a new sync.')
                completed = saved['completed']
                if type(completed) is not int or not 0 <= completed <= len(cues):
                    raise ValueError('Invalid lyric checkpoint. Start a new sync.')
            else:
                coarse_language=language if language in composition_model.LANGUAGES else detect_lyric_language(samples,composition_model.MIXED.get(language))
                try:
                    result = asr.align(samples, '\n'.join(lines), coarse_language)
                    cues = aligned_cues(result, lines, start, d['duration'], end-start, recover=True)
                except (ValueError, AIUnavailable) as exc:
                    if isinstance(exc, ModelMissing) or not options.get('sections'): raise
                    # Speech timestamps can provide approximate section anchors when forced alignment fails.
                    # These remain explicitly reviewable; an LLM never invents timestamps.
                    process.check_cancelled()
                    transcript=asr.transcribe(samples,word_timestamps=True,language=coarse_language)
                    anchors=[]
                    for seg in transcript.get('segments',[]):
                        a=max(anchors[-1]['end'] if anchors else 0,float(seg['start']))
                        b=min(end-start,float(seg['end']))
                        if b>a and str(seg['text']).strip(): anchors.append(dict(start=a,end=b,text=str(seg['text']).strip(),words=[]))
                    if not anchors: raise ValueError('No reliable vocal sections found. Choose a shorter matching range; saved captions are unchanged.')
                    cues=match_lyrics_to_transcription(anchors,lines,end-start)
                    cues=composition_model.shift_cues(cues,start,d['duration'])
                    for cue in cues: cue['karaoke']=dict(state='review',note='Recovered section from transcription; verify its placement against the song.')
                process.check_cancelled()
                if options.get('sections') and not options.get('once'):
                    save_lyric_progress(progress_file, signature, cues, 0)
            if options.get('sections'):
                for i in range(completed, len(cues)):
                    process.check_cancelled()
                    cue = cues[i]
                    # The first pass supplies audio anchors; never divide a song evenly.
                    length = cue['end'] - cue['start']
                    try:
                        if length > 60:
                            raise ValueError('Long section: split this line before retrying karaoke timing.')
                        chunk = samples[max(0, round((cue['start']-start)*16000)):
                                        min(len(samples), round((cue['end']-start)*16000))]
                        if not chunk.size or np.max(np.abs(chunk)) < .0001:
                            raise ValueError('No audible audio inside this section.')
                        chosen=language
                        if language=='auto' or language in composition_model.MIXED:
                            if re.search(r'[\u0370-\u03ff\u1f00-\u1fff]',cue['text']): chosen='el'
                            elif re.search(r'[\u1100-\u11ff\u3130-\u318f\uac00-\ud7af]',cue['text']): chosen='ko'
                            else: chosen=detect_lyric_language(chunk,composition_model.MIXED.get(language))
                        result = asr.align_words(chunk, cue['text'], chosen)
                        process.check_cancelled()
                        refined = aligned_cues(result, [cue['text']], cue['start'], d['duration'], length, recover=True)[0]
                        validate_edit(dict(cues=[refined]), d['duration'])
                        # Refining uncertain anchors cannot certify the original placement.
                        if any(w['end']-w['start'] < .06 for w in refined['words']):
                            refined['karaoke'] = dict(state='review', note='Very short word timings; check against the vocals.')
                        if any(w['end']-w['start'] > 4.0 for w in refined['words']):
                            refined['karaoke'] = dict(state='review', note='Long stretched word timing detected (sustained note or instrumental gap); listen and check this line.')
                        if has_mixed_lyric_scripts(cue['text']):
                            refined['karaoke'] = dict(state='review', note='Mixed-language line; check timing or retry this line with a language override.')
                        if cue.get('karaoke', {}).get('state') == 'review' and 'stretched' not in cue.get('karaoke', {}).get('note', ''):
                            refined['karaoke'] = dict(state='review', note='First-pass placement was uncertain; listen and check this line.')
                        cues[i] = refined
                    except (ValueError, KeyError, TypeError) as exc:
                        process.check_cancelled()
                        cue['karaoke'] = dict(state='review', note=f'First-pass timing retained. {str(exc)[:180]}')
                    process.check_cancelled()
                    if options.get('once'):
                        d['status'] = f'Your words are in. Making the timing better: {i+1}/{len(cues)} lines…'
                        write(d)
                        continue
                    save_lyric_progress(progress_file, signature, cues, i+1)
                    w_name = _whisper_name()
                    done = f'{i+1}/{len(cues)}'
                    d['status'] = (f'Refining lyric sections (Whisper {w_name}): {done}. Saved captions are kept until review.' if w_name
                                   else f'Refining lyric sections: {done}. Saved captions are kept until review.')
                    write(d)
            process.check_cancelled()
            return cues
        finally:
            audio_file.unlink(missing_ok=True)
            if vocal_file is not None:
                shutil.rmtree(vocal_file.parent, ignore_errors=True)

    @bp.post('/api/captions/<pid>/align')
    def align(pid):
        with lock:
            data = read(pid)
            if data['state'] == 'busy':
                return jsonify(error='Wait for the current task.'), 409
            options = request.get_json()
            if 'revision' in options and options['revision'] != data['revision']:
                return jsonify(error='Project changed. Reload before syncing lyrics.'), 409
            lines = lyric_lines(options.get('text', ''))
            language = options.get('language', '')
            if language not in {'auto', *composition_model.LANGUAGES, *composition_model.MIXED}:
                raise ValueError('Choose a supported lyric language or mixed-language pair.')
            start = number(options.get('start', 0), 0, data['duration'])
            end = number(whole_end(options, data), 0, data['duration'])
            if end - start < .1 or end - start > 1200:
                raise ValueError('Select an audio range between 0.1 seconds and 20 minutes.')
            if any(c['start'] < start < c['end'] or c['start'] < end < c['end'] for c in data['cues']):
                raise ValueError('Choose range boundaries between caption lines so existing captions can be preserved.')
            def work(d, f):
                cues = listen_for_lyrics(d, f, lines, language, start, end, options)
                outside = [c for c in d['cues'] if c['end'] <= start or c['start'] >= end]
                combined = sorted(outside + cues, key=lambda c:c['start'])
                propose_lyrics(d, combined, options)
                if options.get('review'):
                    d['_completion_notice'] = 'Lyrics are ready to review. Saved captions have not changed.'
                if not options.get('review'):
                    flagged = sum(c.get('karaoke',{}).get('state') == 'review' for c in cues)
                    d['_completion_notice'] = f'Lyrics updated. Lines to check: {flagged}.'
            w_name = _whisper_name()
            align_label = (f'Matching your lyrics to the audio with Whisper {w_name} (existing captions are kept if this fails)…' if w_name
                           else 'Matching your lyrics to the audio (existing captions are kept if this fails)…')
            return launch(data, align_label, work)

    @bp.post('/api/captions/<pid>/correct-lyrics')
    def correct_lyrics(pid):
        with lock:
            data = read(pid)
            if data['state'] == 'busy':
                return jsonify(error='Wait for the current task.'), 409
            if not data.get('cues'):
                raise ValueError('Auto-transcribe the audio or import subtitles first so we have line timings to match.')
            options = request.get_json() or {}
            if 'revision' in options and options['revision'] != data['revision']:
                return jsonify(error='Project changed. Reload before syncing lyrics.'), 409
            lines = lyric_lines(options.get('text', ''))
            language = options.get('language', '')
            start = number(options.get('start', 0), 0, data['duration'])
            end = number(whole_end(options, data), start, data['duration'])
            selected_cues = [c for c in data['cues'] if c['start'] >= start and c['end'] <= end]
            if not selected_cues:
                raise ValueError('Choose a range containing complete caption lines.')
            if any(c['start'] < start < c['end'] or c['start'] < end < c['end'] for c in data['cues']):
                raise ValueError('Choose range boundaries between caption lines.')
            def work(d, f):
                process.check_cancelled()
                shifted = composition_model.shift_cues(selected_cues, -start, end-start)
                matched = match_lyrics_to_transcription(shifted, lines, end-start)
                matched = composition_model.shift_cues(matched, start, d['duration'])
                try:
                    d['status'] = 'Your words are in. Listening to the song to make the timing better…'
                    write(d)
                    matched = prefer_listened(matched, listen_for_lyrics(d, f, lines, language if language in composition_model.LANGUAGES or language in composition_model.MIXED else 'auto',
                                                                          start, end, dict(sections=True, once=True)))
                    matched = validate_edit(dict(cues=matched), d['duration'])['cues']
                except Exception:  # no speech model, a full graphics card or a song it cannot follow: the timing so far is good
                    process.check_cancelled()
                outside = [c for c in d['cues'] if c['end'] <= start or c['start'] >= end]
                matched = sorted(outside + matched,key=lambda c:c['start'])
                validate_edit(dict(cues=matched),d['duration'])
                process.check_cancelled()
                propose_lyrics(d, matched, options)
                if not options.get('review'):
                    flagged = sum(c.get('karaoke', {}).get('state') == 'review' for c in matched)
                    d['_completion_notice'] = 'Your lyrics are in, with the timing kept.' + (
                        f' Lines with a timing to check: {flagged}.' if flagged else '')
            return launch(data, 'Putting your lyrics in…', work)

    @bp.post('/api/captions/<pid>/layout')
    def caption_layout(pid):
        data=read(pid);incoming=request.get_json() or {}
        cleaned=validate_edit(dict(cues=[incoming['cue']],style=incoming.get('style',data['style'])),data['duration'])
        cue=cleaned['cues'][0]
        return jsonify(rows=layout_rows(cue,lyric_layout.style_of(cleaned['style'],cue),data['width'],data['height'],
                                        editor_preview=incoming.get('editor_preview') is True, kana=has_kana([cue,*data['cues']])))

    @bp.post('/api/captions/romanize')
    def romanize_lines():
        """Romanized spelling per line; '' for lines without Korean or Greek."""
        lines = (request.get_json() or {}).get('lines')
        if not isinstance(lines, list) or len(lines) > 5000 or any(not isinstance(t, str) or len(t) > 1000 for t in lines):
            raise ValueError('Send at most 5,000 caption lines.')
        return jsonify(lines=[romanize.romanize(t) for t in lines])

    @bp.get('/api/captions/<pid>/translation-status')
    def translation_status(pid):
        """Export guard: lines that a bilingual/translation export would leave out."""
        data=read(pid)
        language=request.args.get('language') or data['style'].get('translation_language','en')
        if language not in composition_model.LANGUAGES:
            raise ValueError('Choose a supported translation language.')
        return jsonify(lyric_tracks.translation_report(data['cues'],language,data['style'].get('hide_duplicate_translation',True)))

    @bp.get('/api/captions/translation-models')
    def translation_models():
        """Installed local models with role badges, plus the automatic choice and setup item."""
        texts = [c['text'] for c in read(request.args['project'])['cues']] if request.args.get('project') else ()
        return jsonify(translation_model_catalog(request.args.get('language'), texts))

    @bp.post('/api/captions/<pid>/translate')
    def translate_project(pid):
        with lock:
            data = read(pid)
            options = request.get_json() or {}
            if data['state']=='busy' or options.get('revision') != data['revision']:
                return jsonify(error='Project changed or is processing. Save and reload first.'),409
            language = options.get('language','en')
            if language not in composition_model.LANGUAGES: raise ValueError('Choose a supported target language.')
            selected = options.get('ids')
            if selected is not None and (not isinstance(selected,list) or any(i not in {c['id'] for c in data['cues']} for i in selected)):
                raise ValueError('Choose valid lyric lines.')
            settings = data.get('translation_settings',{})
            model = translation_model(settings)
            def work(d,f):
                originals = d['cues']
                writer = model or ai_translate.model_for_song([c['text'] for c in originals], language)
                pending = [c for c in originals if (selected is None or c['id'] in selected)
                           and not c.get('translations',{}).get(language,{}).get('locked')]
                if not pending: raise ValueError('No unlocked lines selected for translation.')
                signature = hashlib.sha256(json.dumps([lyric_signature(d),settings,language,selected],sort_keys=True).encode()).hexdigest()
                path = f/'translation-progress.json'
                done = {}
                if options.get('resume'):
                    if not path.exists(): raise ValueError('No interrupted translation is available.')
                    saved = json.loads(path.read_text(encoding='utf-8'))
                    if saved.get('signature') != signature: raise ValueError('Lyrics or translation settings changed. Start a new translation.')
                    done = saved['done']
                # Carry user-approved chorus choices into identical repeated lines.
                pending_ids = {c['id'] for c in pending}
                chorus = {c['text']:t for c in originals if c['id'] not in pending_ids and (t:=c.get('translations',{}).get(language))
                          and t.get('status')=='approved' and lyric_tracks.matches_source(t.get('source'),c['text'])}
                for c in pending:
                    if c['id'] in done:
                        chorus.setdefault(c['text'], done[c['id']])
                song = song_context(originals)
                for offset in range(0,len(pending),TRANSLATION_GROUP):
                    process.check_cancelled()
                    group = [c for c in pending[offset:offset+TRANSLATION_GROUP] if c['id'] not in done]
                    request_lines = []
                    representatives = {}
                    for c in group:
                        if c['text'] in chorus:
                            done[c['id']] = copy.deepcopy(chorus[c['text']])
                        elif c['text'] not in representatives:
                            representatives[c['text']] = c['id']
                            request_lines.append(dict(id=c['id'],text=c['text']))
                    if request_lines:
                        first = originals.index(group[0]);last = originals.index(group[-1])
                        context = song or '\n'.join(c['text'] for c in originals[max(0,first-3):last+4])[:SONG_CONTEXT_CHARS]
                        d['status']=f'Translating: {len(done)}/{len(pending)} lines (translating lines {offset+1}–{min(offset+TRANSLATION_GROUP,len(pending))}…)'
                        write(d)
                        answer = ai_translate.translate_lines(request_lines, language, context=context, model=writer,
                                                              notes=settings.get('notes',''), glossary=settings.get('glossary',''))
                        process.check_cancelled()
                        done.update(answer)
                        for text, cue_id in representatives.items():
                            chorus[text] = copy.deepcopy(answer[cue_id])
                        for c in group:
                            done[c['id']] = copy.deepcopy(chorus[c['text']])
                    temporary=path.with_suffix('.tmp')
                    temporary.write_text(json.dumps(dict(signature=signature,done=done),ensure_ascii=False),encoding='utf-8')
                    os.replace(temporary,path)
                    d['status']=f'Translating: {min(offset+TRANSLATION_GROUP,len(pending))}/{len(pending)} lines. Saved translations are unchanged.'
                    write(d)
                d['translation_proposal']=dict(id=uuid.uuid4().hex,signature=lyric_signature(d),language=language,lines=done)
                d['_completion_notice']='Translation ready to review. Original lyrics and accepted translations are unchanged.'
            return launch(data,'Translating locally…',work)

    @bp.post('/api/captions/<pid>/translate-ab')
    def translate_ab(pid):
        """Translator vs Helper output for one line, side by side; nothing is saved until the user picks."""
        data = read(pid)
        options = request.get_json() or {}
        language = options.get('language') or data['style'].get('translation_language', 'en')
        if language not in composition_model.LANGUAGES:
            raise ValueError('Choose a supported target language.')
        cues = data['cues']
        index = next((i for i, c in enumerate(cues) if c['id'] == options.get('cue_id')), None)
        if index is None:
            raise ValueError('Choose a lyric line to compare.')
        settings = data.get('translation_settings', {})
        result = ai_translate.compare_line(
            cues[index]['text'], language, model=translation_model(settings),
            before=cues[index - 1]['text'] if index > 0 else '',
            after=cues[index + 1]['text'] if index + 1 < len(cues) else '',
            context=song_context(cues), notes=settings.get('notes', ''), glossary=settings.get('glossary', ''))
        return jsonify(cue_id=cues[index]['id'], language=language, source=cues[index]['text'], **result)

    @bp.get('/api/captions/<pid>/another-version')
    def second_translation_model(pid):
        """Whether a second translation model is installed; loads nothing."""
        return jsonify(model=ai_translate.second_model(translation_model(read(pid).get('translation_settings')),
                                                       request.args.get('language')))

    @bp.post('/api/captions/<pid>/another-version')
    def another_version(pid):
        """The other model's translation of one line; nothing is saved until the person picks it."""
        data = read(pid)
        if data['state'] == 'busy':
            return jsonify(error='Wait for the current task.'), 409
        options = request.get_json() or {}
        language = options.get('language') or 'en'
        if language not in composition_model.LANGUAGES:
            raise ValueError('Choose a supported target language.')
        cues = data['cues']
        index = next((i for i, c in enumerate(cues) if c['id'] == options.get('cue_id')), None)
        if index is None:
            raise ValueError('Choose a lyric line first.')
        settings = data.get('translation_settings', {})
        result = ai_translate.another_version(
            cues[index]['text'], language, str(options.get('current') or ''), model=translation_model(settings),
            before=cues[index - 1]['text'] if index > 0 else '',
            after=cues[index + 1]['text'] if index + 1 < len(cues) else '',
            context=song_context(cues), notes=settings.get('notes', ''), glossary=settings.get('glossary', ''))
        name = result['model'] and (ai_catalog.get(result['model'])['name'] if ai_catalog.exists(result['model']) else result['model'])
        return jsonify(text=result['text'], model=name)

    @bp.post('/api/captions/<pid>/translation-proposal')
    def apply_translation(pid):
        with lock:
            d=read(pid);options=request.get_json() or {};proposal=d.get('translation_proposal')
            if d['state']=='busy' or options.get('revision')!=d['revision'] or not proposal or proposal['id']!=options.get('id'):
                return jsonify(error='Project or proposal changed. Reload before applying.'),409
            if options.get('action') not in {'apply','discard'}: raise ValueError('Choose Apply or Discard.')
            if options['action']=='apply':
                if proposal['signature']!=lyric_signature(d): return jsonify(error='Lyrics changed. Regenerate this translation.'),409
                edits=options.get('lines',proposal['lines'])
                if not isinstance(edits,dict) or set(edits)!=set(proposal['lines']): raise ValueError('Translation lines must match the proposal.')
                updated=copy.deepcopy(d['cues']);language=proposal['language']
                for c in updated:
                    if c['id'] in edits:
                        entry=edits[c['id']]
                        if not isinstance(entry,dict): raise ValueError('Invalid translation.')
                        if c.get('translations',{}).get(language,{}).get('locked'): continue
                        c.setdefault('translations',{})[language]=lyric_tracks.make_translation(
                            str(entry.get('text','')),c['text'],'review' if entry.get('status')=='review' else 'approved',
                            entry.get('locked',False),entry.get('note',''))
                updated=validate_edit(dict(cues=updated),d['duration'])['cues']
                d['karaoke_backup']=dict(cues=copy.deepcopy(d['cues']),timing=d['timing'])
                d['cues']=updated
            d.pop('translation_proposal');d['revision']+=1;d.update(state='ready',status='Translation applied' if options['action']=='apply' else 'Translation proposal discarded')
            write(d);return jsonify(d)

    @bp.get('/api/captions/<pid>/translation-check')
    def translation_check_models(pid):
        """The model that would look at the translation again, or None; loads nothing."""
        data, language = read(pid), request.args.get('language')
        plan = ai_translate.check_models(language, translation_model(data.get('translation_settings'))
                                         or ai_translate.model_for_song([c['text'] for c in data['cues']], language))
        # Into Greek it improved about one line in five; into English it rarely found anything.
        return jsonify(model=plan and ai_llm.described(plan['checker'])['title'], helps=bool(plan) and language in ai_llm.TRANSLATEGEMMA_FIRST)

    @bp.post('/api/captions/<pid>/translation-check')
    def check_translation(pid):
        """A second model looks for mistakes; its suggestions are stored beside the captions and change nothing."""
        with lock:
            data = read(pid)
            options = request.get_json() or {}
            if data['state'] == 'busy' or options.get('revision') != data['revision']:
                return jsonify(error='Project changed or is processing. Save and reload first.'), 409
            language = options.get('language', 'en')
            if language not in composition_model.LANGUAGES:
                raise ValueError('Choose a supported target language.')
            settings = data.get('translation_settings', {})
            plan = ai_translate.check_models(language, translation_model(settings) or ai_translate.model_for_song([c['text'] for c in data['cues']], language))
            if not plan:
                raise AIUnavailable('The second check needs Gemma 4 and TranslateGemma on this PC.', setup_hint='ai_setup')

            def work(d, f):
                groups = {}  # a repeated line, such as a chorus, is checked once
                for cue in d['cues']:
                    entry = cue.get('translations', {}).get(language) or {}
                    now = str(entry.get('text') or '').strip()
                    if not now or entry.get('locked') or lyric_tracks.same_words(now, cue['text']) or not lyric_tracks.matches_source(entry.get('source'), cue['text']):
                        continue
                    groups.setdefault((cue['text'], now), []).append(cue['id'])
                if not groups:
                    raise ValueError('There is no translation to check. Lines you wrote yourself are left alone.')

                def progress(stage, done, total):
                    process.check_cancelled()
                    d['status'] = {'other': f'Second check: writing another version, {done}/{total} lines…',
                                   'find': f'Second check: looking for mistakes, {done}/{total} lines…',
                                   'pick': f'Second check: comparing suggestions, {done}/{total}…'}[stage]
                    write(d)
                lines = [dict(id=ids[0], text=text, now=now) for (text, now), ids in groups.items()]
                fixes = ai_translate.second_check(lines, language, plan, context=song_context(d['cues']), progress=progress,
                                                  notes=settings.get('notes', ''), glossary=settings.get('glossary', ''))
                process.check_cancelled()
                d.pop('translation_check', None)
                if fixes:
                    d['translation_check'] = dict(id=uuid.uuid4().hex, language=language, checked=len(lines),
                                                  model=ai_llm.described(plan['checker'])['title'], fixes=[
                        dict(ids=ids, source=text, now=now, **fixes[ids[0]]) for (text, now), ids in groups.items() if ids[0] in fixes])
                    d['_completion_notice'] = 'The second check is ready. Nothing has changed yet.'
                else:
                    d['_completion_notice'] = 'The second check found nothing to change.'
            return launch(data, 'Starting the second check. Another model loads first, so this can take a minute…', work)

    @bp.post('/api/captions/<pid>/translation-check/finish')
    def finish_translation_check(pid):
        """Use the picked suggestions (their numbers in ``accept``) and forget the rest."""
        with lock:
            data = read(pid)
            options = request.get_json() or {}
            check = data.get('translation_check')
            if data['state'] == 'busy' or options.get('revision') != data['revision'] or not check or check['id'] != options.get('id'):
                return jsonify(error='Project changed. Reload before using the suggestions.'), 409
            accept = options.get('accept')
            if not isinstance(accept, list) or any(type(n) is not int or not 0 <= n < len(check['fixes']) for n in accept):
                raise ValueError('Choose suggestions from the list.')
            updated, language = copy.deepcopy(data['cues']), check['language']
            by_id, changed = {cue['id']: cue for cue in updated}, 0
            for fix in (check['fixes'][n] for n in dict.fromkeys(accept)):
                for cue in (by_id[i] for i in fix['ids'] if i in by_id):
                    entry = cue.get('translations', {}).get(language) or {}
                    # A line that was edited after the check keeps what the person wrote.
                    if cue['text'] == fix['source'] and str(entry.get('text') or '').strip() == fix['now']:
                        cue['translations'][language] = lyric_tracks.make_translation(fix['text'], cue['text'], 'approved', True)
                        changed += 1
            if changed:
                updated = validate_edit(dict(cues=updated), data['duration'])['cues']
                data['karaoke_backup'] = dict(cues=copy.deepcopy(data['cues']), timing=data['timing'])
                data['cues'] = updated
            data.pop('translation_check')
            data.update(revision=data['revision'] + 1, state='ready', status='Second check finished')
            write(data)
            return jsonify(data)

    @bp.get('/api/captions/<pid>/ass')
    def export_ass(pid):
        data=read(pid)
        script=ass_text(data,skip_unapproved=request.args.get('skip_missing')=='1')
        return send_file(io.BytesIO(script.encode('utf-8-sig')),mimetype='text/plain',as_attachment=True,download_name='captions.ass')

    @bp.get('/api/captions/<pid>/srt')
    def export_srt(pid):
        data = read(pid)
        cues=lyric_tracks.export_cues(data['cues'],request.args.get('language','en'),request.args.get('mode','original'),
                                      data['style'].get('hide_duplicate_translation',True),
                                      skip_missing=request.args.get('skip_missing')=='1')
        return send_file(io.BytesIO(srt_text(cues).encode('utf-8-sig')), mimetype='application/x-subrip', as_attachment=True, download_name='captions.srt')

    @bp.get('/api/captions/<pid>/media/<name>')
    def media(pid, name):
        data = read(pid)
        # A project's own media, so the preview can show what lies on top of the picture: the layers.
        built_from = [name for asset in (data.get('studio') or {}).get('assets', {}).values() for name in (asset['file'], asset.get('view')) if name]
        if name not in ['preview.mp4', data.get('preview'), *data.get('exports', []), *built_from, *captions_live.better_files(data), *person_mask.files_of(data), *layer_media.media_files(data)] and not captions_live.SOUND_WITH_EFFECTS.fullmatch(name) and not caption_layers.TRACK.fullmatch(name):
            return jsonify(error='Media not available.'), 404
        # Only a plain file name inside the project folder gets this far; local_asset refuses anything else.
        return send_file(composition_model.local_asset(folder(pid), dict(file=name)), conditional=True,
                         as_attachment=request.args.get('download') == '1')

    @bp.route('/api/captions/stock/keys', methods=['GET', 'POST'])
    def stock_keys():
        with lock:
            keys = read_stock_keys()
            if request.method == 'POST':
                payload = request.get_json() or {}
                if not isinstance(payload, dict):
                    raise ValueError('Invalid API key payload.')
                for prov in ('pexels', 'pixabay'):
                    if prov in payload:
                        val = str(payload[prov] or '').strip()[:200]
                        if val:
                            keys[prov] = val
                        else:
                            keys.pop(prov, None)
                root.mkdir(parents=True, exist_ok=True)
                (root / 'stock_keys.json').write_text(json.dumps(keys, ensure_ascii=False), encoding='utf-8')
            return jsonify(pexels=bool(keys.get('pexels')), pixabay=bool(keys.get('pixabay')))

    @bp.post('/api/captions/stock/search')
    def stock_search():
        payload = request.get_json() or {}
        if not isinstance(payload, dict):
            raise ValueError('Invalid stock search request.')
        provider = str(payload.get('provider', 'pexels')).strip().lower()
        keys = read_stock_keys()
        api_key = str(payload.get('api_key') or keys.get(provider, '')).strip()
        if payload.get('api_key') and api_key:
            with lock:
                keys[provider] = api_key[:200]
                root.mkdir(parents=True, exist_ok=True)
                (root / 'stock_keys.json').write_text(json.dumps(keys, ensure_ascii=False), encoding='utf-8')
        process.begin_job()
        job_started()
        try:
            results = composition_model.search_stock(
                provider=provider,
                query=str(payload.get('query', '')),
                kind=str(payload.get('kind', 'video')),
                orientation=str(payload.get('orientation', 'portrait')),
                max_duration=float(payload.get('max_duration') or 0),
                api_key=api_key
            )
            process.check_cancelled()
        finally:
            process.end_job()
            job_finished()
        return jsonify(results=results)

    @bp.post('/api/captions/stock/download')
    def stock_download():
        payload = request.get_json() or {}
        if not isinstance(payload, dict):
            raise ValueError('Invalid stock download request.')
        prov = composition_model.validate_provenance(payload)
        provider = prov['provider']
        kind = str(payload.get('kind', 'video')).strip().lower()
        if kind not in {'video', 'image'}:
            raise ValueError('Choose a stock video or image.')
        dl_url = composition_model.validate_stock_url(str(payload.get('download_url', '')), provider)
        if provider == 'youtube':
            found, _ = _grab_social_video(dl_url, prefix='youtube')
            return jsonify(path=str(found), name=found.name, kind='video', provenance=prov)
        url_path = urllib.parse.urlsplit(dl_url).path
        ext = Path(url_path).suffix.lower()
        if kind == 'video':
            ext = ext if ext in {'.mp4', '.mov', '.webm'} else '.mp4'
        else:
            ext = ext if ext in {'.jpg', '.jpeg', '.png', '.webp'} else '.jpg'
        safe_id = re.sub(r'[^a-zA-Z0-9_-]', '', str(payload.get('id', '')))[:24] or uuid.uuid4().hex[:8]
        stock_dir.mkdir(parents=True, exist_ok=True)
        dest = stock_dir / f'{provider}_{safe_id}_{uuid.uuid4().hex[:6]}{ext}'
        process.begin_job()
        job_started()
        try:
            composition_model.download_stock_asset(dl_url, provider, kind, dest, check_cancel=process.check_cancelled)
        finally:
            process.end_job()
            job_finished()
        refresh_gallery()
        return jsonify(path=str(dest), name=dest.name, kind=kind, provenance=prov)

    def _grab_social_video(raw_url: str, prefix: str = 'social') -> tuple[Path, str]:
        parsed = urllib.parse.urlsplit(raw_url)
        host = (parsed.hostname or '').lower()
        platforms = ('youtube.com', 'youtu.be', 'tiktok.com', 'instagram.com')
        if (parsed.scheme != 'https' or parsed.username or parsed.password
                or parsed.port not in (None, 443)
                or not any(host == domain or host.endswith('.' + domain) for domain in platforms)):
            raise ValueError('Use an HTTPS TikTok, Instagram, or YouTube video link.')
        stock_dir.mkdir(parents=True, exist_ok=True)
        token = uuid.uuid4().hex[:8]
        node_exe = Path(__file__).resolve().parent / 'node_runtime' / 'node.exe'
        process.begin_job()
        job_started()
        try:
            with tempfile.TemporaryDirectory(prefix='.grab-', dir=stock_dir) as scratch:
                args = [sys.executable, str(Path(__file__).with_name('social_worker.py')), '--ignore-config', '--no-playlist',
                        '--proxy', '',
                        '--use-extractors', 'youtube.*,tiktok.*,instagram.*',
                        '--no-progress', '--no-warnings', '--socket-timeout', '10',
                        '--retries', '2', '--fragment-retries', '2',
                        '--max-filesize', '80M', '--match-filter', '!is_live & duration <= 1200',
                        '--format', 'bestvideo[height<=1920]+bestaudio/best[height<=1920]',
                        '--merge-output-format', 'mp4', '--ffmpeg-location', imageio_ffmpeg.get_ffmpeg_exe(),
                        '--print', 'after_move:%(title)j',
                        '--js-runtimes', ('node:' + str(node_exe)) if node_exe.is_file() else 'node',
                        '-o', str(Path(scratch) / 'clip.%(ext)s'), '--', raw_url]
                result = process.run(args, capture_output=True, timeout=180)
                process.check_cancelled()
                if result.returncode:
                    raise ValueError((result.stderr or b'').decode('utf-8', errors='replace')[-500:])
                videos = [p for p in Path(scratch).iterdir() if p.suffix.lower() in composition_model.VIDEOS]
                if len(videos) != 1:
                    raise ValueError('No supported video downloaded. Choose a non-live clip under 20 minutes and 80 MB.')
                if videos[0].stat().st_size > 80 * 1024 * 1024:
                    raise ValueError('The downloaded clip exceeds 80 MB.')
                found = stock_dir / f'{prefix}_{token}{videos[0].suffix.lower()}'
                videos[0].replace(found)
                try:
                    title = str(json.loads(result.stdout.decode('utf-8').strip().splitlines()[-1]))[:80]
                except (ValueError, IndexError, UnicodeError):
                    title = found.stem
        except Exception as exc:
            msg = re.sub(r'\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])', '', str(exc))
            raise ValueError(f'Could not grab video from URL: {msg[:200]}') from None
        finally:
            process.end_job()
            job_finished()
        refresh_gallery()
        return found, title

    @bp.post('/api/captions/stock/grab-url')
    def stock_grab_url():
        payload = request.get_json() or {}
        if not isinstance(payload, dict):
            raise ValueError('Invalid clip URL request.')
        raw_url = str(payload.get('url') or '').strip()
        parsed = urllib.parse.urlsplit(raw_url)
        host = (parsed.hostname or '').lower()
        if parsed.scheme not in {'http', 'https'} or not host or host in {'localhost', '127.0.0.1', '0.0.0.0', '::1'}:
            raise ValueError('Paste a valid TikTok, Instagram, or YouTube video URL.')
        found, title = _grab_social_video(raw_url, prefix='social')
        return jsonify(path=str(found), name=found.name, title=title, kind='video')

    @bp.get('/api/captions/fonts')
    def get_available_fonts():
        refresh_custom_fonts()
        return jsonify(
            bundled=list(BUNDLED_FONTS.keys()),
            custom=[{**own_font(k, v), 'filename': v} for k, v in dict(CUSTOM_FONTS).items()],
            all=sorted(FONTS)
        )

    @bp.get('/api/captions/fonts/file/<name>')
    def custom_font_file(name):
        if name not in list(CUSTOM_FONTS.values()) or Path(name).name != name:
            return jsonify(error='Font not found.'), 404
        return send_file(CUSTOM_FONT_DIR / name)

    @bp.post('/api/captions/fonts/lines')
    def font_lines():
        asked = request.get_json() or {}
        text, font = asked.get('text'), asked.get('font')
        if not isinstance(text, str) or len(text) > 5000 or font not in FONTS:
            raise ValueError('Choose a supported font.')
        return jsonify(line_spacing(text, font, asked.get('greek_match') is True))

    @bp.post('/api/captions/fonts/breaks')
    def font_breaks():
        """Where the export breaks these captions, for the preview."""
        asked = request.get_json() or {}
        texts, font, size = asked.get('texts'), asked.get('font'), number(asked.get('size', 0), 1, 100)
        width, height = (int(number(asked.get(side, 0), 2, 8192)) for side in ('width', 'height'))
        if not isinstance(texts, list) or len(texts) > 5000 or any(not isinstance(text, str) or len(text) > 1000 for text in texts) or font not in FONTS:
            raise ValueError('Choose a supported font.')
        def locate(name):return lyric_layout.font_file(name,FONT_FILES,CUSTOM_FONT_DIR,CUSTOM_FONTS)
        broken = line_breaker({**DEFAULT_STYLE, 'size': size, 'greek_match': asked.get('greek_match') is True}, width, height, locate)
        kana = asked.get('kana') is True
        return jsonify(texts=[broken(text, line_font(text, font, kana), asked.get('by_word') is True) for text in texts])

    @bp.post('/api/captions/fonts/download')
    def download_font():
        family = (request.get_json() or {}).get('family')
        if family not in font_downloads.FONTS:
            raise ValueError('Choose one of the fonts in the list.')
        filename = CUSTOM_FONTS.get(family)
        if not filename or not (CUSTOM_FONT_DIR / filename).is_file():
            filename = font_downloads.fetch(family, CUSTOM_FONT_DIR)
            with _fonts_changing:
                CUSTOM_FONTS[family] = filename
                FONTS.add(family)
        return jsonify(own_font(family, filename))

    @bp.post('/api/captions/fonts/upload')
    def upload_custom_font():
        if 'font_file' not in request.files:
            raise ValueError('No font file provided.')
        file = request.files['font_file']
        if not file or not file.filename:
            raise ValueError('No file selected.')
        ext = Path(file.filename).suffix.lower()
        if ext not in ('.ttf', '.otf'):
            raise ValueError('Only .ttf and .otf font files are supported.')
        raw_bytes = file.read(26 * 1024 * 1024)
        if len(raw_bytes) > 25 * 1024 * 1024:
            raise ValueError('Font file exceeds maximum size of 25MB.')
        if not (raw_bytes.startswith(b'\x00\x01\x00\x00') or
                raw_bytes.startswith(b'OTTO') or
                raw_bytes.startswith(b'true') or
                raw_bytes.startswith(b'typ1') or
                raw_bytes.startswith(b'ttcf')):
            raise ValueError('Invalid font file format. Please upload a valid TrueType or OpenType font.')

        safe_stem = re.sub(r'[^a-zA-Z0-9_\-\s]', '', Path(file.filename).stem).strip()
        fallback_family = re.sub(r'[_\-]+', ' ', safe_stem).strip() or 'Custom Font'
        family_name = fallback_family

        try:
            f = ImageFont.truetype(io.BytesIO(raw_bytes), 32)
            name_tuple = f.getname()
            if name_tuple and name_tuple[0]:
                extracted = str(name_tuple[0]).strip()
                if extracted:
                    family_name = extracted
        except Exception as e:
            raise ValueError(f'Could not parse font: {e}')

        CUSTOM_FONT_DIR.mkdir(parents=True, exist_ok=True)
        if family_name in FONT_FILES and (FONT_DIR / FONT_FILES[family_name]).read_bytes() != raw_bytes:
            raise ValueError('This family is bundled with the app. Choose a different family to preserve existing projects.')
        if family_name in {'Arial', 'Verdana', 'Georgia', 'Impact', 'Trebuchet MS'}:
            raise ValueError('This family is a system font used by existing projects. Choose a different family.')
        safe_filename = hashlib.sha256(raw_bytes).hexdigest() + ext
        existing = CUSTOM_FONTS.get(family_name)
        if existing and (CUSTOM_FONT_DIR / existing).is_file() and (CUSTOM_FONT_DIR / existing).read_bytes() != raw_bytes:
            raise ValueError("A different font with this family name is already installed. Existing projects have been preserved.")
        dest_path = CUSTOM_FONT_DIR / safe_filename
        with _fonts_changing:
            dest_path.write_bytes(raw_bytes)
            CUSTOM_FONTS[family_name] = safe_filename
            FONTS.add(family_name)
        return jsonify(
            success=True,
            filename=safe_filename,
            **own_font(family_name, safe_filename)
        )

    # Projects voiced by the AI narrator (v5.0.15 to v5.3) can still go back to their original audio.
    @bp.post('/api/captions/<pid>/restore-narration')
    def restore_narration(pid):
        incoming = request.get_json() or {}
        with lock:
            d = read(pid)
            if d['state'] == 'busy' or ('revision' in incoming and incoming.get('revision') != d['revision']):
                return jsonify(error='Reload the project before restoring pre-narration audio.'), 409
            backup = d.get('narration_backup')
            if not backup:
                raise ValueError('No pre-narration backup is available for this project.')
            f = folder(pid)
            for key in ('studio', 'source', 'preview', 'duration', 'width', 'height', 'peaks', 'cues', 'style', 'timing', 'karaoke_backup', 'composition', 'narrator',
                        'held', 'live', 'arrangement'):
                d.pop(key, None)
            d.update(copy.deepcopy(backup), state='ready', status='Original pre-narration audio and captions restored')
            d.pop('narration_backup', None)
            d['revision'] += 1
            prune_renders(d, f)
            write(d)
            return jsonify(d)

    # A stopped process cannot resume its background thread after app restart.
    for path in root.glob('*/project.json'):
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            if data.get('state') == 'busy':
                data.update(state='error', status='Processing was interrupted. Saved captions are available; retry the operation.')
                write(data)
            elif data.get('state') == 'error' and data.get('status') == process.CANCELLED and data.get('duration'):
                data.update(state='ready', status='Ready')  # its work was stopped, as when the app was closed: nothing is wrong with it
                write(data)
        except (OSError, ValueError):
            pass
    app.register_blueprint(bp)
