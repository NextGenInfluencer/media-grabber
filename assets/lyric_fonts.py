"""Resolve missing glyphs to the same bundled fonts for layout and rendering."""
from functools import lru_cache
from pathlib import Path
import unicodedata
from PIL import ImageFont


@lru_cache(maxsize=32)
def _font(path, modified):
    # The basic layout never builds a missing accented letter from two others, so 'ά' is reported as missing.
    return ImageFont.truetype(path, 32, layout_engine=ImageFont.Layout.BASIC)


@lru_cache(maxsize=8192)
def _has_glyph(path, modified, character):
    font = _font(path, modified)
    mask = font.getmask(character)
    missing = font.getmask(chr(0x10ffff))
    return (mask.size, bytes(mask)) != (missing.size, bytes(missing))


def _is_greek(character):
    code = ord(character)
    return 0x0370 <= code <= 0x03FF or 0x1F00 <= code <= 0x1FFF


def _supports_character(path, modified, character):
    if not _has_glyph(path, modified, character):
        return False
    if _is_greek(character):
        # Latin/CJK fonts often include math symbols (μ, π, Δ, Ω) or unaccented Greek
        # without full modern Greek tonos support; keep Greek words in a full Greek font.
        return (_has_glyph(path, modified, 'α')
                and _has_glyph(path, modified, 'ά')
                and _has_glyph(path, modified, 'ώ'))
    return True


# Greek for the fonts that have none. Each partner is made to match its English font in weight, in the
# height of its capitals and in its word space (tools/make_caption_fonts.py).
GREEK_PARTNERS = {'Montserrat': 'Geom Light Greek', 'Oswald': 'Sofia Sans Extra Condensed SemiBold Greek',
                  'Lobster': 'Playpen Sans SemiBold Greek', 'Bangers': 'Comic Relief Bold Greek'}
# Unicode treats each of these Greek signs as the same sign as its twin, and several fonts hold only the twin.
SAME_SIGN = str.maketrans({'\u037e': ';', '\u0387': '\u00b7'})


def fallback_fonts(family, greek_match=False):
    """The fonts tried, in order, for a letter the chosen font does not have.

    ``greek_match`` is off in a project made before the Greek partners existed, so its Greek stays in Roboto.
    """
    partner = (GREEK_PARTNERS[family],) if greek_match and family in GREEK_PARTNERS else ()
    korean = ('Black Han Sans',) if family == 'Impact' else ()
    return (*partner, *korean, 'Roboto', 'Noto Sans KR')


def runs(text, family, locate, greek_match=False):
    """Group adjacent glyphs; keep whitespace and the number of characters unchanged.

    Pillow exposes rendered glyph masks, not a font's cmap. Compare against its
    missing-glyph mask, with a bounded cache invalidated by file modification.
    Unsupported symbols retain the requested font and platform fallback.
    """
    candidates = []
    for name in dict.fromkeys((family, *fallback_fonts(family, greek_match))):
        path = Path(locate(name))
        if path.is_file():
            candidates.append((name, str(path), path.stat().st_mtime_ns))
    result = []
    last_non_space = family
    for character in text.translate(SAME_SIGN):
        chosen = family
        if not character.isspace() and unicodedata.category(character) not in ('Cf','Cc'):
            for name, path, modified in candidates:
                try:
                    if _supports_character(path, modified, character):
                        chosen = name
                        last_non_space = name
                        break
                except OSError:
                    continue
        elif character.isspace() and last_non_space != family:
            chosen = last_non_space
        if result and result[-1]['font'] == chosen:
            result[-1]['text'] += character
        else:
            result.append(dict(font=chosen,text=character))
    return result
