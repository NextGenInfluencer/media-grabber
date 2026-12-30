"""The language of the app's own screens.

Inside the app every text is English. It is put into the chosen language where it reaches the person: the page
templates here in ``page``, everything the scripts show in ``static/i18n.js``, and the icon by the clock and the
Windows dialogs through ``translate``. Files, folders, projects and settings therefore stay the same in every language.

A language is one file, ``static/languages/<code>.json``: ``name`` is what the language calls itself, and ``texts``
holds each English text with its translation. A text can have places for values, such as ``Saved {count} files.``:

- ``{message}`` holds another text of the app, which is translated too, and ``{messages}`` a list of them with commas.
- ``{count}`` and ``{percent}`` hold only a number. ``{count}`` picks between ``{"one": ..., "other": ...}`` when the
  translation depends on it. A language with more forms, such as Russian, also has ``few`` and ``many``.

How to add a language is in ``docs/languages.md``.
"""
from functools import lru_cache
from html import escape, unescape
import json
import os
from pathlib import Path
import re

FOLDER = Path(__file__).resolve().parent / 'static' / 'languages'
ENGLISH = 'en'

_current = ENGLISH


def available():
    """``{code: name}`` of the languages the app has, English first."""
    return {ENGLISH: 'English', **{path.stem: _file(path.stem)['name'] for path in sorted(FOLDER.glob('*.json'))}}


def current():
    return _current


def use(code):
    """Show the app in this language. A language the app does not have means English."""
    global _current
    _current = code if code in available() else ENGLISH


def of_windows():
    """The language Windows shows its own screens in, as a code such as ``el``."""
    if os.name != 'nt':
        return ENGLISH
    import ctypes
    import locale
    return locale.windows_locale.get(ctypes.windll.kernel32.GetUserDefaultUILanguage(), ENGLISH).split('_')[0]


def texts():
    """What the pages need for ``static/i18n.js``."""
    return {} if _current == ENGLISH else _file(_current)['texts']


@lru_cache(maxsize=None)
def _file(code):
    return json.loads((FOLDER / f'{code}.json').read_text(encoding='utf-8'))


# --- One text -----------------------------------------------------------------------------------
# static/i18n.js follows the same rules; both are tested with tests/fixtures/language_examples.json.

PLACE = re.compile(r'\{(\w+)\}')
NUMBERS = ('count', 'percent')
SENTENCES = re.compile(r'((?<=[.!?…])\s+|\n+)')
NEXT_SENTENCE = re.compile(r'[.!?…]\s+[A-Z"\d]|\n')
LONG = ('message', 'messages', 'details')  # at the end of a text these can hold several sentences
STEP = re.compile(r'\[\d+/\d+\] ')  # "[2/5] " in front of the state of one file of several


@lru_cache(maxsize=None)
def _patterns(code):
    """The texts with places for values, the most specific first.

    Short ones such as "{start} to {end}" are left out: they would find themselves in sentences of other programs.
    """
    found = []
    for text in _file(code)['texts']:
        parts = PLACE.split(text)
        letters = sum(map(str.isalpha, ''.join(parts[::2])))
        if len(parts) > 1 and (text.startswith('{message}') or letters >= (5 if parts[0] else 7)):
            expression = ''.join(re.escape(part) if number % 2 == 0 else r'([\d.,]+)' if part in NUMBERS else '(.*?)'
                                 for number, part in enumerate(parts))
            found.append((sum(map(len, parts[::2])), re.compile(expression, re.S), parts[1::2], text))
    return [entry[1:] for entry in sorted(found, key=lambda entry: -entry[0])]


def _form(forms, count, code):
    """The form of a text for this number, by the same rules as ``Intl.PluralRules`` in the scripts."""
    count = re.sub(r'(?<=\d)[.,](?=\d{3}\b)', '', str(count))  # 1,200
    if not count.isdecimal():
        return forms['other']
    number, wanted = int(count), 'other'
    if code == 'ru':
        teen, last = 11 <= number % 100 <= 14, number % 10
        wanted = 'one' if last == 1 and not teen else 'few' if 2 <= last <= 4 and not teen else 'many'
    elif number == 1 or (code == 'pt' and number == 0):
        wanted = 'one'
    return forms.get(wanted, forms['other'])


def _fill(translation, values, code):
    if isinstance(translation, dict):
        translation = _form(translation, values.get('count'), code)
    return PLACE.sub(lambda place: str(values.get(place[1], place[0])), translation)


def _list(value, code):
    """Several texts of the app in one, with commas, or with semicolons where they are sentences."""
    if '; ' in value:
        return '; '.join(_translate(item, code) for item in value.split('; '))
    whole = _translate(value, code)
    return ', '.join(_translate(item, code) for item in value.split(', ')) if whole == value else whole


def _whole(text, code, strict=True):
    """The translation of a text the language file has, or None. ``strict``: no value may run on into the next sentence."""
    known = _file(code)['texts'].get(text)
    if known is not None:
        return _fill(known, {}, code)
    for expression, places, key in _patterns(code):
        match = expression.fullmatch(text)
        values = dict(zip(places, match.groups())) if match else {}
        may_run_on = places[-1] if places[-1] in LONG and key.endswith('}') else None
        if strict and any(place != may_run_on and NEXT_SENTENCE.search(value) for place, value in values.items()):
            continue
        if match:
            for place, value in values.items():
                if place == 'message':
                    values[place] = _translate(value, code)
                elif place == 'messages':
                    values[place] = _list(value, code)
            return _fill(_file(code)['texts'][key], values, code)
    return None


@lru_cache(maxsize=2048)
def _translate(text, code):
    step = STEP.match(text)
    if step:
        return step[0] + _translate(text[step.end():], code)
    whole = _whole(text, code)
    if whole is not None:
        return whole
    # Several sentences that were put together: translate the longest runs that are known.
    parts, result, at = SENTENCES.split(text), [], 0
    while at < len(parts) and len(parts) > 1:
        for end in range(len(parts), at, -2):
            found = _whole(''.join(parts[at:end]), code) if (at, end) != (0, len(parts)) else None
            if found is not None:
                break
        result.append(parts[at] if found is None else found)
        result.append(parts[end] if end < len(parts) else '')
        at = end + 1
    joined = ''.join(result) or text
    return joined if joined != text else _whole(text, code, strict=False) or text


def translate(text):
    """A text of the app in the chosen language. Anything the language file does not have comes back as it is."""
    return text if _current == ENGLISH or not text else _translate(text, _current)


# --- A whole page -------------------------------------------------------------------------------

SHOWN_ATTRIBUTES = ('title', 'placeholder', 'aria-label', 'alt', 'label',
                    'data-extra', 'data-show', 'data-hide', 'data-drop')  # the last ones are shown by a script or a style
# The window title is how the app finds its own windows, so it stays the same in every language.
MARKUP = re.compile(r'''(<!--.*?-->|<(script|style|title)\b.*?</\2>|<(?:"[^"]*"|'[^']*'|[^"'>])*>)''', re.S)
ATTRIBUTE = re.compile(rf'''(?<=\s)({'|'.join(SHOWN_ATTRIBUTES)})="([^"]*)"''')


def _pieces(html):
    """``(kind, piece)`` for every piece of a page: 'text', 'tag', or 'other' for what is not translated."""
    end, following = 0, 'text'
    for match in MARKUP.finditer(html):
        yield following, html[end:match.start()]
        yield 'other' if match[2] or match[0].startswith('<!') else 'tag', match[0]
        end, following = match.end(), 'other' if ' translate="no"' in match[0] else 'text'
    yield following, html[end:]


def page_texts(html):
    """Every text a page shows, for the test that looks for missing translations."""
    for kind, piece in _pieces(html):
        found = [piece] if kind == 'text' else [value for _, value in ATTRIBUTE.findall(piece)] if kind == 'tag' else []
        yield from (unescape(text.strip()) for text in found if text.strip())


def _in_page(text):
    shown = text.strip()
    if not shown:
        return text
    before, after = text.split(shown, 1)
    return before + escape(translate(unescape(shown))) + after


def page(html):
    """A page in the chosen language."""
    if _current == ENGLISH:
        return html
    result = []
    for kind, piece in _pieces(html):
        if kind == 'text':
            piece = _in_page(piece)
        elif kind == 'tag':
            piece = ATTRIBUTE.sub(lambda match: f'{match[1]}="{_in_page(match[2])}"', piece)
            if piece.startswith('<html'):
                piece = piece.replace(f'lang="{ENGLISH}"', f'lang="{_current}"')
        result.append(piece)
    return ''.join(result)
