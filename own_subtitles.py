"""Subtitles that the creator of a YouTube video uploaded with it.

A download keeps the ones in the video's own language in its Details folder, as ``<name>_subtitles.<language>.vtt``, and
Captions Studio offers them. The ones YouTube makes by itself are left out: listening on this PC is better.
"""
from __future__ import annotations

import glob
import html
import os
from pathlib import Path
import re

import saved_work

LARGEST = 2_000_000
SUFFIX = '_subtitles'
_LANGUAGE = re.compile(r'[a-z]{2,3}')
_TIME = re.compile(r'(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{3})')


def _track(info):
    """``(language, address)`` of the creator's subtitles that fit the video best, or None."""
    tracks = {}
    for code, formats in (info.get('subtitles') or {}).items():
        language = str(code).split('-')[0].lower()
        address = next((one['url'] for wanted in ('vtt', 'srt') for one in formats or [] if one.get('ext') == wanted
                        and one.get('url') and 'm3u8' not in str(one.get('protocol') or '')), None)
        if address and _LANGUAGE.fullmatch(language):  # "live_chat" is no language
            tracks.setdefault(language, address)
    spoken = str(info.get('language') or '').split('-')[0].lower()
    language = next((code for code in (spoken, 'en', *tracks) if code in tracks), None)
    return (language, tracks[language]) if language else None


def keep(info, media_path, open_address):
    """Save the creator's subtitles of a download, if it has any. ``open_address`` is yt-dlp's ``urlopen``.

    Returns the file or None. The video is complete without them, so a refusal is only noted.
    """
    found = _track(info)
    if not found:
        return None
    language, address = found
    try:
        with open_address(address) as answer:
            text = answer.read(LARGEST + 1)
        if len(text) > LARGEST or b'-->' not in text:
            return None
        path = Path(saved_work.details_path(str(media_path), f'{SUFFIX}.{language}.vtt'))
        path.write_bytes(text)
        return path
    except Exception as exc:
        print(f'The subtitles of this video could not be saved: {exc}')
        return None


def of(media_path):
    """``(file, language)`` of the subtitles that were kept for a downloaded file, or None."""
    if not media_path:
        return None
    folder, stem = os.path.split(os.path.splitext(str(media_path))[0])
    for name in dict.fromkeys((stem, stem.replace(' (H.264)', ''))):  # a copy that opens everywhere shares them
        for path in sorted(glob.glob(os.path.join(glob.escape(os.path.join(folder, saved_work.DETAILS, name)) + f'{SUFFIX}.*.vtt'))):
            return Path(path), path.rsplit('.', 2)[1]
    return None


def lines(text, duration):
    """Caption lines from a WebVTT or SRT file: plain words, inside the video, and never two at once."""
    found = []
    for block in re.split(r'\n\s*\n', text.lstrip('\ufeff').replace('\r\n', '\n').replace('\r', '\n')):
        rows = block.split('\n')
        at = next((number for number, row in enumerate(rows) if '-->' in row), None)
        times = _TIME.findall(rows[at]) if at is not None else []
        if len(times) < 2:
            continue  # the head of the file, a note or a style
        start, end = (int(hours or 0) * 3600 + int(minutes) * 60 + int(seconds) + int(rest) / 1000 for hours, minutes, seconds, rest in times[:2])
        words = ' '.join(html.unescape(re.sub(r'<[^>]*>', '', ' '.join(rows[at + 1:]))).replace('\u200b', '').split())
        if words:
            found.append({'start': start, 'end': min(end, duration), 'text': words[:1000], 'words': []})
    found.sort(key=lambda line: line['start'])
    result = []
    for number, line in enumerate(found):
        if number + 1 < len(found):
            line['end'] = min(line['end'], found[number + 1]['start'])
        if line['end'] - line['start'] >= 0.1:
            result.append(line)
    return result
