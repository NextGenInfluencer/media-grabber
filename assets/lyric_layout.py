"""Shared pixel layout for browser preview and ASS output."""
import copy
from functools import lru_cache
import os
import re
import unicodedata
from pathlib import Path
from PIL import ImageFont
from .lyric_tracks import clean_translations, shows_duplicate
from .romanize import line_for

ROMANIZED_SIZE = .72  # of the original line

# Chinese and Japanese are written without spaces: a line may end between any two characters, except where one belongs to its neighbour.
_UNSPACED = re.compile(r'[\u3000-\u30ff\u31f0-\u31ff\u3400-\u9fff\uf900-\ufaff\uff01-\uff9f\U00020000-\U0003ffff]')
_HANGUL = re.compile(r'[\u1100-\u11ff\u3130-\u318f\uac00-\ud7af]')
_NEVER_FIRST = set('、。，．・：；！？,.:;!?%)]}）］｝〕〉》」』】〗〙〛”’»…‥—～〜゠ー々〻ヽヾゝゞ゛゜％｡､･｣ｰﾞﾟぁぃぅぇぉっゃゅょゎゕゖァィゥェォッャュョヮヵヶｧｨｩｪｫｬｭｮｯ')
_NEVER_LAST = set('([{（［｛〔〈《「『【〖〘〚“‘«｢$¥￥＄#＃')


def pieces(paragraph):
    """The parts of a paragraph that stay together: words with the space after them, and single Chinese or Japanese characters."""
    found = []
    for token in re.findall(r'\S+\s*', paragraph):
        start = 0
        for at in range(1, len(token)):
            before, after = token[at-1], token[at]
            if (after.isspace() or not (_UNSPACED.match(before) or _UNSPACED.match(after)) or _HANGUL.match(before) or _HANGUL.match(after)
                    or before in _NEVER_LAST or after in _NEVER_FIRST or '\u31f0' <= after <= '\u31ff' or unicodedata.category(after) in ('Mn', 'Mc', 'Me', 'Cf')):
                continue
            found.append(token[start:at])
            start = at
        found.append(token[start:])
    return found


def balanced(text, widest, reach, air):
    """``text`` with a line break in the place of some of its spaces, so that no line is wider than ``widest`` and the lines are about equally long.

    These are the steps of the export engine (WrapStyle 0 of libass), for the captions whose lines it must not choose by itself.
    ``reach`` gives how far the text goes up to a place in it, and ``air`` the empty bit before the first letter of a word and after its last.
    As balanced in static/captions.js; tests/fixtures/line_breaks.json has the same examples for both.
    """
    words, end = [], 0
    for match in re.finditer(r'[^ \n]+', text):
        before, after = air(match.group())
        far = reach(match.end())
        words.append(dict(left=reach(match.start())+before, right=far-after, end=far, hard='\n' in text[end:match.start()], at=match.start()))
        end = match.end()
    starts = [0]
    soft = set()
    for at in range(1, len(words)):
        if words[at]['hard']:
            starts.append(at)
        elif words[at]['right']-words[starts[-1]]['left'] >= widest:
            starts.append(at)
            soft.add(at)
    changed = True
    while changed:
        changed = False
        for number in range(1, len(starts)):
            line, after = starts[number-1], starts[number]
            stop = starts[number+1] if number+1 < len(starts) else len(words)
            if after not in soft or after-1 <= line:
                continue
            last = words[stop-1]['right' if stop == len(words) else 'end']
            now = abs((words[after-1]['end']-words[line]['left']) - (last-words[after]['left']))
            then = abs((words[after-2]['right']-words[line]['left']) - (last-words[after-1]['left']))
            if then < now:
                soft.discard(after)
                soft.add(after-1)
                starts[number] = after-1
                changed = True
    letters = list(text)
    for at in soft:
        letters[words[at]['at']-1] = '\n'
    return ''.join(letters)


BUNDLED = Path(__file__).resolve().parents[1]/'static/fonts'


def font_file(name, bundled, custom_dir, custom):
    if name in bundled:
        return BUNDLED/bundled[name]
    if name in custom:
        return Path(custom_dir)/custom[name]
    system = {'Arial':'arial.ttf','Verdana':'verdana.ttf','Georgia':'georgia.ttf',
              'Impact':'impact.ttf','Trebuchet MS':'trebuc.ttf','Microsoft YaHei':'msyh.ttc'}
    return Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts'/system.get(name,'arial.ttf')


# What the sing-along line and the translation can have on their own. Everything else is as the lyrics have it.
# (A translation's size and colour have settings of their own, from before there were rows.)
ROW_KEYS = {'font', 'size', 'color', 'highlight', 'outline', 'outline_color', 'shadow', 'shadow_color', 'glow', 'background', 'background_color', 'background_opacity',
            'box_padding', 'box_radius', 'letter_spacing', 'animation', 'karaoke', 'cumulative', 'word_pop', 'word_box', 'position', 'horizontal', 'alignment', 'behind'}
ROW_KINDS = {'romanized': ROW_KEYS, 'translation': ROW_KEYS-{'size', 'color', 'karaoke', 'cumulative', 'word_pop', 'word_box'}}


def style_of(style, cue):
    """The look of one caption: the video's, with what this caption has of its own."""
    own = cue.get('style_override') or {}
    rows = {kind: {**(style.get('rows') or {}).get(kind, {}), **(own.get('rows') or {}).get(kind, {})} for kind in ROW_KINDS}
    return {**style, **own, 'rows': {kind: look for kind, look in rows.items() if look}}


def row_style(style, kind):
    """The look of one row of a caption. A row that was never styled on its own follows the lyrics. As rowStyle in static/captions.js."""
    own = (style.get('rows') or {}).get(kind, {})
    if kind == 'translation':
        return {**style, 'size': style['translation_size'], 'color': style['translation_color'],
                'karaoke': False, 'cumulative': False, 'word_pop': False, 'word_box': False, 'animation': 'none', **own}
    return {**style, 'size': style['size']*ROMANIZED_SIZE, **own} if kind == 'romanized' else style


@lru_cache(maxsize=256)
def _opened(path, modified, size):
    """A font at one size. Fitting a line asks for the same few sizes again and again, for every caption of a song."""
    return ImageFont.truetype(path, size)


def rows(cue, style, width, height, locate_font, resolve_runs, editor_preview=False, pick_font=lambda kind, text, font: font):
    looks = {kind: row_style(style, kind) for kind in ('original', *ROW_KINDS)}
    widths = {kind: width*style['box_width']/100 - 2*height*look['box_padding']/100 for kind, look in looks.items()}
    if min(widths.values()) < 1:
        raise ValueError('Reduce background padding or increase text box width to leave room for captions.')

    # The same words are measured dozens of times while a line is made to fit, so what was looked up once is kept for this caption.
    fonts, found, lengths = {}, {}, {}

    def load_font(size, name):
        if (size,name) not in fonts:
            try:
                path=Path(locate_font(name))
                fonts[size,name]=_opened(str(path), path.stat().st_mtime_ns, size)
            except OSError:
                fonts[size,name]=ImageFont.load_default(size=size)
        return fonts[size,name]

    def measure(text, size, spacing, font):
        size=max(1, round(size))
        if (text,font) not in found:
            found[text,font]=resolve_runs(text,font)
        if (text,font,size) not in lengths:
            lengths[text,font,size]=sum(load_font(size,run['font']).getlength(run['text']) for run in found[text,font])
        return lengths[text,font,size] + max(0, len(text)-1)*spacing

    def wrap(text, size, font, spacing, max_width):
        lines=[]
        for paragraph in text.split('\n'):
            current=''
            for token in pieces(paragraph):
                candidate=(current+token).rstrip()
                measured=measure(candidate,size,spacing,font)
                if current and measured>max_width:
                    lines.append(current.rstrip());current=token
                else: current+=token
            lines.append(current.rstrip())
        return lines
    entry=clean_translations(cue).get(style['translation_language'])
    translation=entry['text'] if entry and entry['status']=='approved' else ''
    # The editor preview shows unapproved translations (flagged pending) so they never vanish;
    # exports call rows() without editor_preview and keep rendering approved text only.
    pending=bool(editor_preview and not translation and entry and entry['text'])
    if pending:
        translation=entry['text']
    mode=style['track_mode']
    if mode=='translation' and not translation:
        raise ValueError('Approve a translation for this line before using translation-only display.')
    groups=[]
    if mode!='translation': groups.append(('original',cue['text']))
    romanized=line_for(cue) if style.get('romanize') and mode!='translation' else ''
    if romanized: groups.append(('romanized',romanized))
    if mode!='original' and translation and (mode=='translation' or shows_duplicate(cue,translation,style['hide_duplicate_translation'])):
        groups.append(('translation',translation))
    result=[]
    for index,(kind,text) in enumerate(groups):
        look,max_width=looks[kind],widths[kind]
        size,font=height*look['size']/100,pick_font(kind,text,look['font'])
        for line_index,line in enumerate(wrap(text,size,font,height*look['letter_spacing']/100,max_width)):
            # Fit unbreakable words without changing their spelling or timing tokens.
            # Scale letter spacing too, otherwise spacing alone can exceed the box.
            spacing = height*look['letter_spacing']/100
            factor = 1.0
            measured = measure(line, size, spacing, font)
            if measured > max_width:
                low, high = 0.0, 1.0
                for _ in range(24):
                    trial = (low+high)/2
                    if measure(line, size*trial, spacing*trial, font) <= max_width:
                        low = trial
                    else:
                        high = trial
                factor = low
                if factor <= 0 or measure(line, size*factor, spacing*factor, font) > max_width:
                    raise ValueError('This text box is too narrow. Increase its width or shorten the caption.')
            row=dict(text=line,track=kind,font=font,size=look['size']*factor,color=look['color'],
                     letter_spacing=look['letter_spacing']*factor,fitted=factor<1,
                     advance=size*factor*style['line_spacing'],
                     gap=height*style['translation_gap']/100*(.4 if kind=='romanized' else 1) if index and line_index==0 else 0)
            if kind=='translation' and pending:
                row.update(pending=True,status=entry['status'])
            result.append(row)
    # The rows stand on each other, except one with a place of its own.
    blocks={}
    for row in result:
        alone=row['track']!='original' and 'position' in (style.get('rows') or {}).get(row['track'],{})
        blocks.setdefault(row['track'] if alone else 'original',[]).append(row)
    for kind,block in blocks.items():
        look=looks[kind]
        # Anchor the bottom of the whole block; rows have explicit line breaks in both renderers.
        y=height*look['position']/100
        for row in reversed(block):
            row['y']=y;y-=row['advance']+row['gap']
            row['x']=width*look['horizontal']/100
            row['alignment']=look['alignment']
        # A block placed near the top moves down until its first line is inside the picture, but not out at the bottom.
        top=block[0]['y']-height*(block[0]['size']+looks[block[0]['track']]['box_padding'])/100
        shift=min(height*.01-top,height-block[-1]['y'])
        if shift>0:
            for row in block: row['y']+=shift
    for row in result:
        row['runs']=resolve_runs(row['text'],row['font'])
        size=height*row['size']/100
        row['width']=measure(row['text'],size,height*row['letter_spacing']/100,row['font'])
        row['height']=size
    # The romanized line lights up with the original, as long as both have the same number of words.
    timed=cue.get('words') or []
    sung=romanized.split()
    # A word of the timing without spaces in it can go on in the next row, and lights up there at the same time.
    words={'original':iter([{**w,'text':t} for w in timed for t in w['text'].split()]),
           'romanized':iter([{**w,'text':t} for w,t in zip(timed,sung)] if len(timed)==len(sung) else [])}
    rest={}
    for row in result:
        row['words']=[]
        row['word_boxes']=[]
        if row['track'] in words:
            size_px=height*row['size']/100
            spacing_px=height*row['letter_spacing']/100
            anchor={'left':0,'center':0.5,'right':1}[row['alignment']]
            row_left=row['x']-row['width']*anchor
            for match in re.finditer(r'\S+',row['text']):
                token=match.group(0)
                word=rest.pop(row['track'],None) or next(words[row['track']],None)
                if word is not None:
                    if word['text']!=token:
                        if match.end()!=len(row['text']) or not word['text'].startswith(token): raise ValueError('Word timing text differs from layout text.')
                        rest[row['track']]={**word,'text':word['text'][len(token):]}
                        word={**word,'text':token}
                    row['words'].append(copy.deepcopy(word))
                    word_w=measure(token,size_px,spacing_px,row['font'])
                    x_offset=(measure(row['text'][:match.end()],size_px,spacing_px,row['font'])-word_w) if match.start()>0 else 0.0
                    row['word_boxes'].append(dict(start=word['start'],end=word['end'],x=row_left+x_offset,width=word_w,text=word['text']))
    return result
