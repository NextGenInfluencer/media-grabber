"""Captions of Media Tools: the quick way to put what is said on a clip, in one of a few ready looks.

The looks are those of Captions Studio, and so is the drawing. A line here is what was said in one go, which is easy to
read and correct: ``{start, end, text, words}``. On the video it is shown a few words at a time (``short``).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import uuid

import imageio_ffmpeg

from ai_core import asr
from ai_runtime import segments_to_srt
import job_process as subprocess
from job_process import check_cancelled

LOOKS = json.loads((Path(__file__).resolve().parent / 'static' / 'caption_looks.json').read_text(encoding='utf-8'))
ANIMATION = json.loads((Path(__file__).resolve().parent / 'static' / 'anim_constants.json').read_text(encoding='utf-8'))
FIRST_LOOK = next(iter(LOOKS))
WIDEST_REST, WIDEST = .88, .98      # of the picture: a row, and a row with a word that pops up
# How far down the captions end, in percent of the height: on a standing video, where they take two rows, and on a lying one.
# Apps cover the lowest part of a standing one with the name and the text of the post.
PLACES = {'bottom': (76, 90), 'middle': (56, 54), 'top': (26, 16)}
MOST_WORDS, MOST_LETTERS = 4, 20    # what is shown at once
ENDS_SENTENCE = r'[.!?…。！？]$'       # these end what is shown, and a comma does when it leaves no word alone
ENDS = r'[.!?…,;:。！？、]$'
PAUSE = 0.5                         # seconds without speech that end what is shown
MOST_LINES = 5000


def listen(path, cut, work_dir, say) -> list[dict]:
    """What is said in the file, or in the part ``cut`` picks, with times from the start of that part."""
    say('Listening to the words...')
    sound = os.path.join(work_dir, f'{uuid.uuid4().hex}.wav')
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-y', *cut, '-i', path, '-vn', '-ac', '1', '-ar', '16000', sound],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if not os.path.exists(sound):
        raise RuntimeError('This file has no sound to make captions from.')
    try:
        segments = asr.transcribe(sound, word_timestamps=True).get('segments', [])
    except Exception as exc:
        check_cancelled()
        raise RuntimeError(f'The captions could not be made: {exc}') from exc
    finally:
        os.remove(sound)
    check_cancelled()
    lines: list[dict] = []
    for segment in segments:
        text = str(segment.get('text') or '').strip()
        start, end = max(float(segment['start']), lines[-1]['end'] if lines else 0), float(segment['end'])
        if text and end > start:
            end = max(end, start + .01)
            heard = [{'start': float(word['start']), 'end': float(word['end']), 'text': str(word['word']).strip()} for word in segment.get('words') or [] if str(word['word']).strip()]
            lines.append(timed({'start': start, 'end': end, 'text': text, 'words': heard}))
    if not lines:
        raise RuntimeError('Nobody speaks in this file, so there is nothing to write.')
    return lines


def translated(lines, language, say) -> list[dict]:
    """The lines in another language. Which word is said when is then an estimate from the length of the words."""
    from ai_core import translate
    say(f'Translating the captions to {language}...')
    try:
        answer = translate.translate_lines([{'id': str(number), 'text': line['text']} for number, line in enumerate(lines)], language,
                                           context='\n'.join(line['text'] for line in lines)[:12000])
    except Exception as exc:
        check_cancelled()
        raise RuntimeError(f'Translation failed: {exc}') from exc
    made = []
    for number, line in enumerate(lines):
        text = str(answer.get(str(number), {}).get('text', '')).strip()
        if not text:
            raise RuntimeError('Translation failed: a line came back empty. Try again.')
        made.append(timed({**line, 'text': text, 'words': line['words'] if text == line['text'] else []}))
    return made


def timed(line) -> dict:
    """The line with a time for each word of its text. Corrected words keep their times while their number stays the same."""
    from captions import distribute_words_in_cue
    start, end, words = line['start'], line['end'], line.get('words') or []
    texts = line['text'].split()
    if len(texts) != len(words):
        # Languages without spaces: their text is one long "word", and the heard pieces of it are kept as they are.
        if len(texts) == 1 and words and ''.join(word['text'] for word in words) == texts[0]:
            texts = [word['text'] for word in words]
        else:
            words = distribute_words_in_cue(texts, start, end)
    # Whisper gives some words no length, also several in a row. Each gets a moment, and leaves room for those after it.
    moment = min(.01, (end - start) / max(1, len(texts)))
    if moment < .002:  # too short to say when each word is heard
        words, texts, moment = [{'start': start, 'end': end}], [line['text']], end - start
    kept, at = [], start
    for left, (word, text) in zip(range(len(texts), 0, -1), zip(words, texts)):
        latest = end - moment * left
        first = min(max(at, word['start']), latest)
        at = min(max(first + moment, word['end']), latest + moment)
        kept.append({'start': round(first, 3), 'end': round(at, 3), 'text': text})
    return {'start': round(start, 3), 'end': round(end, 3), 'text': line['text'], 'words': kept}


def read(text) -> list[dict]:
    """The lines the page sends back, after someone corrected them. Raises ``ValueError``."""
    sent = json.loads(text)
    if not isinstance(sent, list) or len(sent) > MOST_LINES:
        raise ValueError
    lines: list[dict] = []
    for line in sent:
        start, end = float(line['start']), float(line['end'])
        words = [{'start': float(word['start']), 'end': float(word['end']), 'text': str(word['text'])} for word in line.get('words') or []]
        said = ' '.join(str(line['text']).split())[:1000]
        if not 0 <= start < end < 1e6:
            raise ValueError
        if said and end > (lines[-1]['end'] if lines else 0):
            lines.append(timed({'start': max(start, lines[-1]['end'] if lines else 0), 'end': end, 'text': said, 'words': words}))
    return lines


def within(lines, start, end) -> list[dict]:
    """The lines of a trimmed part, with times from its start. A line that is cut keeps the words that are still heard."""
    start, kept = start or 0, []
    for line in lines:
        words = [word for word in line['words'] if word['end'] > start + .05 and (end is None or word['start'] < end - .05)]
        if not words:
            continue
        joined = '' if len(line['text'].split()) == 1 else ' '
        first, last = max(start, line['start']), line['end'] if end is None else min(end, line['end'])
        kept.append(timed({'start': first - start, 'end': last - start, 'text': joined.join(word['text'] for word in words),
                           'words': [{**word, 'start': word['start'] - start, 'end': word['end'] - start} for word in words]}))
    return kept


def moved(lines, seconds) -> list[dict]:
    """The same lines, this much later."""
    return [{**line, 'start': round(line['start'] + seconds, 3), 'end': round(line['end'] + seconds, 3),
             'words': [{**word, 'start': round(word['start'] + seconds, 3), 'end': round(word['end'] + seconds, 3)} for word in line['words']]} for line in lines]


def short(lines) -> list[dict]:
    """The lines as they are shown: a few words at a time. ``short`` in static/media_captions.js does the same."""
    shown: list[dict] = []
    for line in lines:
        joined = '' if len(line['text'].split()) == 1 and len(line['words']) > 1 else ' '
        most = MOST_LETTERS if joined else MOST_LETTERS // 2
        groups: list[list[dict]] = []
        for word in line['words']:
            now = groups[-1] if groups else []
            text = joined.join([*(one['text'] for one in now), word['text']])
            full = len(text) > most or (joined and len(now) >= MOST_WORDS)
            if now and not full and word['start'] - now[-1]['end'] <= PAUSE and not re.search(ENDS if len(now) > 1 else ENDS_SENTENCE, now[-1]['text']):
                now.append(word)
            else:
                groups.append([word])
        for number, group in enumerate(groups):
            following = groups[number + 1][0]['start'] if number + 1 < len(groups) else line['end']
            end = following if following - group[-1]['end'] <= PAUSE else group[-1]['end']
            shown.append({'start': group[0]['start'], 'end': max(end, min(group[0]['start'] + .01, following)), 'text': joined.join(word['text'] for word in group),
                          'words': group if joined and not any(' ' in word['text'] for word in group) else []})
    return shown


def shrink(rows, em, look, width, height) -> float:
    """How much smaller these rows have to be, so that nothing leaves the picture at the moment when a word is largest. 1 when they fit.

    ``rows`` are (width, width of the longest word) in pixels, for letters of ``em`` pixels. ``shrink`` in static/media_captions.js does the same.
    """
    pop = ANIMATION['word_pop']['scale'] if look.get('word_pop') else 1
    whole = ANIMATION['bounce']['peak_scale'] if look.get('animation') == 'bounce' else 1
    pad = 2 * ANIMATION['word_box']['pad_x'] * em if look.get('word_box') else 0
    largest = max((row + (word + pad) * pop - word) * whole for row, word in rows)
    edge = 2 * height * (look.get('outline', 0) + look.get('shadow', 0)) / 360
    return min(1, WIDEST_REST * width / max(row for row, _ in rows), max(.1, WIDEST * width - edge) / largest)


def fitted(cue, style, width, height) -> dict:
    """The caption, with smaller letters when a long word would be cut off."""
    import captions
    size = whole = {**captions.DEFAULT_STYLE, **style}['size']
    for _ in range(4):
        rows = captions.layout_rows(cue, {**captions.DEFAULT_STYLE, **style, 'size': size}, width, height)
        size = min(size, *(row['size'] for row in rows))  # a word without a break is made to fit there, but not for when it pops
        part = shrink([(row['width'], max(box['width'] for box in row['word_boxes']) if row['word_boxes'] else row['width']) for row in rows],
                      height * min(row['size'] for row in rows) / 100, style, width, height)
        if part > .995:
            break
        size *= part
    return cue if size > whole * .995 else {**cue, 'style_override': {'size': round(size, 3)}}


def srt(lines) -> str:
    from media_tools import format_srt_timestamp
    return segments_to_srt(lines, format_srt_timestamp)


def drawn(lines, look, place, width, height, work_dir, say=lambda text: None) -> str:
    """The FFmpeg filter that draws the captions on a picture of this shape. FFmpeg has to run in ``work_dir``."""
    import captions
    cues = short(lines)
    duration = cues[-1]['end'] + 1 if cues else 1
    style = {**LOOKS[look], 'position': PLACES[place][0 if height > width else 1], 'greek_match': True}
    told = 0
    for number, cue in enumerate(cues):  # takes a while when somebody talks for half an hour
        check_cancelled()
        cues[number] = fitted(cue, style, int(width), int(height))
        if (percent := 100 * (number + 1) // len(cues)) >= told + 5:
            told = percent
            say(f'Preparing the captions... {percent}%')
    project = captions.validate_edit({'cues': cues, 'style': style}, duration) | {'width': int(width), 'height': int(height), 'duration': duration}
    captions.gather_fonts(Path(work_dir))
    name = f'{uuid.uuid4().hex}.ass'
    (Path(work_dir) / name).write_text(captions.ass_text(project), encoding='utf-8')
    return f'ass={name}:fontsdir=caption_fonts'
