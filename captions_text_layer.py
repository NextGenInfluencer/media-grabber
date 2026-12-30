"""Text layers in Captions Studio: a text is drawn once as a see-through picture, which the preview and the export both show.

The picture is drawn by the engine that draws the captions, so a text has the captions' fonts, with the same stand-ins for
letters a font lacks. What the text says and how it looks stays with the picture (``entry['text']``), and a changed text
gets a new picture; the old one stays for a while, so undo brings it back.
"""
import re
import uuid

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

import captions
import creator_composition as composition_model

LONGEST_TEXT = 500
EM = 160          # the size letters are drawn at, in pixels: sharp up to a text as wide as the frame
WIDEST = 3800     # a long line is drawn with smaller letters, so that its picture stays below this
COLOUR = re.compile(r'#[0-9a-fA-F]{6}')
ALIGNMENTS = ('left', 'center', 'right')
# How a text looks: the lowest and highest value of each number and its value when it is missing. An outline is in % of a letter's size.
# `rest` is the size of every line after the first, in % of the first: a name with a job under it, a title with a subtitle.
NUMBERS = {'outline': (0, 20, 6), 'plate': (0, 100, 0), 'rest': (30, 100, 100), 'glow': (0, 100, 0)}
COLOURS = {'color': '#ffffff', 'outline_color': '#000000', 'plate_color': '#0a0c14', 'glow_color': '#ff2fa0'}


def check(spec):
    """The checked words and look of a text. Raises ``ValueError`` with words for the user."""
    if not isinstance(spec, dict):
        raise ValueError('The text could not be read. Try again.')
    text = re.sub(r'\r\n?', '\n', str(spec.get('text') or '')).strip('\n')
    text = re.sub(r'[^\S\n]+', ' ', text)[:LONGEST_TEXT]
    if not text.strip():
        raise ValueError('Write something first.')
    captions.refresh_custom_fonts()
    font = str(spec.get('font') or captions.DEFAULT_STYLE['font'])
    if font not in captions.FONTS:
        raise ValueError('Choose one of the fonts in the list.')
    clean = dict(text=text, font=font, align=spec.get('align', 'center'), greek_match=spec.get('greek_match', True))
    if clean['align'] not in ALIGNMENTS or type(clean['greek_match']) is not bool:
        raise ValueError('The text could not be read. Try again.')
    for key, (low, high, missing) in NUMBERS.items():
        clean[key] = round(composition_model.finite(spec.get(key, missing), low, high), 2)
    for key, missing in COLOURS.items():
        clean[key] = spec.get(key, missing)
        if not isinstance(clean[key], str) or not COLOUR.fullmatch(clean[key]):
            raise ValueError('Choose a colour for the text.')
    return clean


def _font_file(name):
    return captions.lyric_layout.font_file(name, captions.FONT_FILES, captions.CUSTOM_FONT_DIR, captions.CUSTOM_FONTS)


def _runs(line, font, greek_match=True):
    return captions.lyric_fonts.runs(line, font, _font_file, greek_match)


def _line_width(line, font):
    """About how wide a line is, for letters of size 1. Letters that the font lacks count with the font that stands in for it."""
    try:
        return sum(ImageFont.truetype(str(_font_file(run['font'])), 100).getlength(run['text']) for run in _runs(line, font)) / 100
    except OSError:
        return len(line) * 0.6


def draw(spec, folder, run_ffmpeg):
    """Draw a text and store it in ``folder``. Returns its file, its size and how many pixels its letters are high (in the first line)."""
    spec = {**spec, 'font': captions.line_font(spec['text'], spec['font'])}
    lines, smaller = spec['text'].split('\n'), spec['rest'] / 100
    widest = max(_line_width(line, spec['font']) * (smaller if number else 1) for number, line in enumerate(lines))
    em = max(8, min(EM, round(WIDEST / max(widest * 1.15, 0.1))))
    if smaller == 1 or not any(line.strip() for line in lines[1:]) or not lines[0].strip():
        picture = _letters(spec, lines, em, folder, run_ffmpeg)
    else:
        first, rest = _letters(spec, lines[:1], em, folder, run_ffmpeg), _letters(spec, lines[1:], max(8, round(em * smaller)), folder, run_ffmpeg)
        gap = round(em * 0.28)
        picture = Image.new('RGBA', (max(first.width, rest.width), first.height + gap + rest.height))
        for part, top in ((first, 0), (rest, first.height + gap)):
            spare = picture.width - part.width
            picture.alpha_composite(part, ({'left': 0, 'center': spare // 2, 'right': spare}[spec['align']], top))
    picture = _on_plate(_glowing(picture, spec, em), spec, em)
    target = folder / f'layer_{uuid.uuid4().hex[:12]}.png'
    picture.save(target)
    return dict(file=target.name, width=picture.width, height=picture.height, em=em)


def _letters(spec, lines, em, folder, run_ffmpeg):
    """Lines of one size as a see-through picture that ends where the letters end."""
    widest = max(_line_width(line, spec['font']) for line in lines)
    width = 2 * round(em * (widest * 1.15 + 2) / 2)
    height = 2 * round(em * (len(lines) * 1.7 + 2) / 2)
    token = uuid.uuid4().hex[:12]
    script, sheet = folder / f'.text_{token}.ass', folder / f'.text_{token}.png'
    look = {**captions.DEFAULT_STYLE, 'font': spec['font'], 'greek_match': spec['greek_match'], 'size': em / height * 100, 'color': spec['color'],
            'outline': spec['outline'] / 100 * em * 360 / height, 'outline_color': spec['outline_color'], 'alignment': spec['align'],
            'box_width': 98, 'position': 100 - em / height * 80, 'horizontal': {'left': 1, 'center': 50, 'right': 99}[spec['align']],
            'background': False, 'word_box': False, 'animation': 'none', 'karaoke': False, 'visualizer': False, 'track_mode': 'original', 'romanize': False}
    script.write_text(captions.ass_text(dict(width=width, height=height, duration=10, own_lines=True, style=look, studio={}, composition={}, peaks=[],
                                             cues=[dict(id='text', start=0, end=10, text='\n'.join(lines), words=[])])), encoding='utf-8-sig')
    captions.gather_fonts(folder)
    try:
        # Drawn over black and over white: from the difference comes how solid each pixel is, and its colour without a dark or light rim.
        paint = f'format=rgb24,ass={script.name}:fontsdir=caption_fonts'
        run_ffmpeg(['-f', 'lavfi', '-i', f'color=black:s={width}x{height}:d=1:r=1', '-f', 'lavfi', '-i', f'color=white:s={width}x{height}:d=1:r=1', '-filter_complex',
                    f'[0:v]{paint}[a];[1:v]{paint}[b];[a][b]vstack[o]', '-map', '[o]', '-frames:v', '1', sheet.name], folder)
        with Image.open(sheet) as both:
            pixels = np.asarray(both.convert('RGB')).astype(np.float32)
    finally:
        script.unlink(missing_ok=True)
        sheet.unlink(missing_ok=True)
    on_black, on_white = pixels[:height], pixels[height:]
    solid = np.clip(1 - (on_white - on_black).mean(axis=2) / 255, 0, 1)
    colour = np.where(solid[..., None] > 0.004, on_black / np.maximum(solid[..., None], 0.004), 0)
    picture = Image.fromarray(np.dstack([np.clip(colour, 0, 255), solid * 255]).round().astype(np.uint8), 'RGBA')
    seen = Image.fromarray((solid > 0.02).astype(np.uint8) * 255).getbbox()
    if not seen:
        raise ValueError('This font has no letters for this text. Choose another font.')
    return picture.crop(seen)


def _glowing(picture, spec, em):
    """Put light round the letters, close by and further out. The picture grows evenly, so the letters stay in its middle."""
    if not spec['glow']:
        return picture
    room = round(em * 0.6)
    wide = Image.new('RGBA', (picture.width + 2 * room, picture.height + 2 * room))
    wide.paste(picture, (room, room))
    shape = wide.getchannel('A')
    near, far = (np.asarray(shape.filter(ImageFilter.GaussianBlur(em * soft))).astype(np.float32) for soft in (0.05, 0.18))
    light = Image.new('RGBA', wide.size, spec['glow_color'])
    light.putalpha(Image.fromarray(np.clip((near * 0.9 + far * 1.3) * spec['glow'] / 100, 0, 255).round().astype(np.uint8)))
    light.alpha_composite(wide)
    return light


def _on_plate(picture, spec, em):
    """Put a rounded plate behind the text. Without one the picture ends where the letters end."""
    if not spec['plate']:
        return picture
    shape = captions.ANIM['title']
    aside, above = round(em * shape['pad_x']), round(em * (shape['pad_y'] + 0.12))
    size, rough = (picture.width + 2 * aside, picture.height + 2 * above), 4
    mask = Image.new('L', (size[0] * rough, size[1] * rough))
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, mask.width - 1, mask.height - 1), min(em * shape['radius'], size[1] / 2) * rough,
                                           fill=round(spec['plate'] / 100 * 255))
    plate = Image.new('RGBA', size, spec['plate_color'])
    plate.putalpha(mask.resize(size, Image.LANCZOS))
    plate.alpha_composite(picture, (aside, above))
    return plate


def text_entry(spec, folder, run_ffmpeg):
    """A drawn text as an entry of a project's ``layer_media``."""
    spec = check(spec)
    return dict(kind='image', name=name_of(spec['text']), text=spec, **draw(spec, folder, run_ffmpeg))


def name_of(text):
    return ' '.join(text.split())[:40] or 'Text'


def width_for(entry, letters, frame_width):
    """How wide a text has to be, in % of the frame, for its letters to be ``letters`` pixels high."""
    return entry['width'] / entry['em'] * letters / frame_width * 100


def from_title(project, settings, folder, run_ffmpeg):
    """The entry and the layer that take the place of an older project's title: the same words, look, place, size, time and fades."""
    style, shape = {**captions.DEFAULT_STYLE, **project.get('style', {})}, captions.ANIM['title']
    entry = text_entry(dict(text=settings['title_text'], font=style['font'], color=style['color'], outline=min(20, style['outline'] / 3.6 / style['size'] * 100 / shape['scale']),
                            plate=78, greek_match=bool(style.get('greek_match'))), folder, run_ffmpeg)
    letters = project['height'] * style['size'] / 100 * shape['scale']
    return entry, dict(kind='text', name=entry['name'], x=50.0, y=round(shape['y'] * 100, 3), start=0.0, duration=float(settings['title_duration']),
                       width=round(min(400.0, max(1.0, width_for(entry, letters, project['width']))), 3), fade_in=shape['fade_in'], fade_out=shape['fade_out'])
