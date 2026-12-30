"""Make the caption font files the app ships from the fonts in Google's collection.

The exported video draws a font file exactly as it is. It cannot choose a weight inside a variable font:
it would draw the file's default weight, which is "Thin" for Commissioner and Geologica. So every caption
font is one plain file at one weight, named after the family the app asks for. The preview, the caption
measuring code and the export all read that same file, which keeps the three in step.

Montserrat, Oswald, Lobster and Bangers have no Greek letters. Each gets a small "partner" file that holds
only Greek, at the weight closest to the English font, enlarged or shrunk so its capitals are as tall, and
with the same word space.

Each file is made from the unchanged font in https://github.com/google/fonts (folder ``ofl/``), all under
the SIL Open Font License 1.1 with no reserved font name. Run this again only to add or change a font:

    pip install fonttools            (a build tool; the app itself never needs it)
    python tools/make_caption_fonts.py <folder with the google/fonts files> static/fonts

The first folder holds one sub-folder per family, as in google/fonts (``geom/Geom[wght].ttf``, ``geom/OFL.txt``).
"""
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from fontTools import subset
from fontTools.pens.boundsPen import BoundsPen
from fontTools.ttLib import TTFont
from fontTools.ttLib.scaleUpem import scale_upem
from fontTools.varLib import instancer

GREEK = [*range(0x0370, 0x0400), *range(0x1F00, 0x2000)]
SPACES = [0x20, 0xA0]


@dataclass(frozen=True)
class Font:
    family: str                 # the name the app asks for
    folder: str                 # its folder in google/fonts
    source: str
    output: str
    weight: int | None = None   # None: the source is one plain weight already
    beside: str = ''            # a Greek partner only: the file in the app's font folder it stands next to.
    #                             Its family ends in "Greek" so that no other file's full name is the same.


CAPTION_FONTS = (
    Font('TikTok Sans', 'tiktoksans', 'TikTokSans[opsz,slnt,wdth,wght].ttf', 'TikTokSans-ExtraBold.ttf', 800),
    Font('Geom', 'geom', 'Geom[wght].ttf', 'Geom-ExtraBold.ttf', 800),
    Font('Geologica', 'geologica', 'Geologica[CRSV,SHRP,slnt,wght].ttf', 'Geologica-ExtraBold.ttf', 800),
    Font('Commissioner', 'commissioner', 'Commissioner[FLAR,VOLM,slnt,wght].ttf', 'Commissioner-ExtraBold.ttf', 800),
    Font('Moderustic', 'moderustic', 'Moderustic[wght].ttf', 'Moderustic-ExtraBold.ttf', 800),
    Font('Sofia Sans Extra Condensed', 'sofiasansextracondensed', 'SofiaSansExtraCondensed[wght].ttf',
         'SofiaSansExtraCondensed-ExtraBold.ttf', 800),
    Font('Playpen Sans', 'playpensans', 'PlaypenSans[wght].ttf', 'PlaypenSans-ExtraBold.ttf', 800),
    Font('Comic Relief', 'comicrelief', 'ComicRelief-Bold.ttf', 'ComicRelief-Bold.ttf'),
    Font('Do Hyeon', 'dohyeon', 'DoHyeon-Regular.ttf', 'DoHyeon-Regular.ttf'),
    Font('Jua', 'jua', 'Jua-Regular.ttf', 'Jua-Regular.ttf'),
    Font('Bagel Fat One', 'bagelfatone', 'BagelFatOne-Regular.ttf', 'BagelFatOne-Regular.ttf'),
    Font('Geom Light Greek', 'geom', 'Geom[wght].ttf', 'Geom-Light-Greek.ttf', 300, beside='Montserrat[wght].ttf'),
    Font('Sofia Sans Extra Condensed SemiBold Greek', 'sofiasansextracondensed', 'SofiaSansExtraCondensed[wght].ttf',
         'SofiaSansExtraCondensed-SemiBold-Greek.ttf', 600, beside='Oswald[wght].ttf'),
    Font('Playpen Sans SemiBold Greek', 'playpensans', 'PlaypenSans[wght].ttf', 'PlaypenSans-SemiBold-Greek.ttf', 650,
         beside='Lobster-Regular.ttf'),
    Font('Comic Relief Bold Greek', 'comicrelief', 'ComicRelief-Bold.ttf', 'ComicRelief-Bold-Greek.ttf', beside='Bangers-Regular.ttf'),
)


def set_names(font, family, file_name):
    """One family, one style: the export finds a font by this family name."""
    names = font['name']
    for name_id in (16, 17, 21, 22, 25):
        names.removeNames(nameID=name_id)
    for name_id, text in ((1, family), (2, 'Regular'), (4, family), (6, Path(file_name).stem)):
        names.removeNames(nameID=name_id)
        names.setName(text, name_id, 3, 1, 0x409)
        names.setName(text, name_id, 1, 0, 0)
    # A file that claims to be bold or italic makes some programs thicken or slant it once more.
    font['OS/2'].fsSelection = (font['OS/2'].fsSelection & ~0b100001) | 0b1000000
    font['head'].macStyle &= ~0b11


def capital_height(font, letter):
    """How tall a capital is, as a share of the font's size."""
    pen = BoundsPen(font.getGlyphSet())
    font.getGlyphSet()[font.getBestCmap()[ord(letter)]].draw(pen)
    return pen.bounds[3] / font['head'].unitsPerEm


def space_width(font):
    return font['hmtx'][font.getBestCmap()[0x20]][0] / font['head'].unitsPerEm


def fit_beside(font, english):
    """Keep only Greek, and make it sit next to the English font: capitals as tall, the same word space."""
    keep = subset.Subsetter(subset.Options(layout_features=['*'], name_IDs=['*'], notdef_outline=True))
    keep.populate(unicodes=GREEK + SPACES)
    keep.subset(font)
    size = font['head'].unitsPerEm
    scale_upem(font, round(size * capital_height(english, 'H') / capital_height(font, 'Η')))
    font['head'].unitsPerEm = size      # every outline and measure grew; the size they are drawn at did not
    for code in SPACES:
        name = font.getBestCmap()[code]
        font['hmtx'][name] = (round(space_width(english) * size), font['hmtx'][name][1])


def make(source_dir, target_dir, spec):
    origin, output = source_dir / spec.folder / spec.source, target_dir / spec.output
    if spec.weight is None and not spec.beside:
        shutil.copyfile(origin, output)     # shipped as it is
    else:
        font = TTFont(origin)
        if spec.weight is not None:
            pinned = {axis.axisTag: spec.weight if axis.axisTag == 'wght' else axis.defaultValue for axis in font['fvar'].axes}
            font = instancer.instantiateVariableFont(font, pinned)
        if spec.beside:
            fit_beside(font, TTFont(target_dir / spec.beside))
        set_names(font, spec.family, spec.output)
        font.save(output)
    licence = target_dir / f'{spec.folder}-OFL.txt'
    if not licence.is_file():
        shutil.copyfile(source_dir / spec.folder / 'OFL.txt', licence)
    print(f'{spec.family}: {spec.output} ({output.stat().st_size / 1000:.0f} KB)')


def main():
    source_dir, target_dir = Path(sys.argv[1]), Path(sys.argv[2])
    for spec in CAPTION_FONTS:
        make(source_dir, target_dir, spec)


if __name__ == '__main__':
    main()
