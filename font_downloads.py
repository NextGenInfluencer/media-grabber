"""Chinese and Japanese caption fonts. They are large, so each is downloaded once, when somebody first picks it.

A downloaded font lies in the person's Fonts folder, like a font of their own, and works in the preview and the export the same way.
The addresses name one exact version of each file, and a file that differs from it is thrown away.
"""
import hashlib
import os
from pathlib import Path
import re
import threading
import uuid

import requests

GOOGLE = 'https://raw.githubusercontent.com/google/fonts/d50d12f162efc7bde4ce60f64b03949c56c9f317/ofl/'
NOTO = 'https://raw.githubusercontent.com/notofonts/noto-cjk/f8d157532fbfaeda587e826d4cd5b21a49186f7c/Sans/SubsetOTF/SC/'  # one plain weight, as the export needs
# The name a font has inside its file, by which the export finds it: (name in the list, language, address, bytes, SHA-256).
_FONTS = {
    'Noto Sans SC': ('Noto Sans SC', 'zh', NOTO + 'NotoSansSC-Black.otf', 8855916,
                     'ccb496022356b7dd14d117538a472ae40feff8f6e8f3fe8bffc5616785d2f3f9'),
    'ZCOOL QingKe HuangYou': ('ZCOOL QingKe HuangYou', 'zh', GOOGLE + 'zcoolqingkehuangyou/ZCOOLQingKeHuangYou-Regular.ttf', 8328684,
                              '54f0c0df4308cd74cd0f2fd3494ae054dbc4a1fd6fa7d71f4807eb4cdd8b4136'),
    'ZCOOL KuaiLe': ('ZCOOL KuaiLe', 'zh', GOOGLE + 'zcoolkuaile/ZCOOLKuaiLe-Regular.ttf', 1514968,
                     '812a6fc1fe54b6d73a419245c32dfeba8aa33104d5be90d1cf6af082007cb71d'),
    'Ma Shan Zheng': ('Ma Shan Zheng', 'zh', GOOGLE + 'mashanzheng/MaShanZheng-Regular.ttf', 5857936,
                      '6d2546bb189c732a8ca29af9e22457b152387d158aa459e4ac2ce1e51788b7fb'),
    'Long Cang': ('Long Cang', 'zh', GOOGLE + 'longcang/LongCang-Regular.ttf', 5162508,
                  'e5bf2c3f24ef2327c6f136d8f73e2f9dfdf44896fdbeb35a9515f44777bb91bc'),
    'Dela Gothic One': ('Dela Gothic One', 'ja', GOOGLE + 'delagothicone/DelaGothicOne-Regular.ttf', 2508848,
                        '4ff87a0965f1b0505e5a2c58424bc6ad3cff27e56a82f21c2fc9d6b0e3857ee2'),
    'Rounded Mplus 1c': ('M PLUS Rounded 1c', 'ja', GOOGLE + 'mplusrounded1c/MPLUSRounded1c-ExtraBold.ttf', 3628252,
                         '990f04475a93ef0c7a3fadbaa3307d449172c75ca7c0f9bd754c614b93190e15'),
    'Mochiy Pop One': ('Mochiy Pop One', 'ja', GOOGLE + 'mochiypopone/MochiyPopOne-Regular.ttf', 5163948,
                       '9e009430e1316c271a5f34759c6b65fc343c4e806f193042528887e7235a92c6'),
    'Reggae One': ('Reggae One', 'ja', GOOGLE + 'reggaeone/ReggaeOne-Regular.ttf', 2153256,
                   'aebe62598732d76036f30ec11bb0ec5f68938e373a06d1b4ceb6b9cf1abf3db2'),
    'Yusei Magic': ('Yusei Magic', 'ja', GOOGLE + 'yuseimagic/YuseiMagic-Regular.ttf', 3134968,
                    '82098615f39ed9da6a8ccc674b9006e49c70dd5b775a7a1697f6bedd22ce25a2'),
}
FONTS = {family: dict(zip(('label', 'language', 'url', 'size', 'sha256'), entry)) for family, entry in _FONTS.items()}
_one_at_a_time = threading.Lock()


def offered(installed):
    """What the font lists show, for each font whether it is on this PC already."""
    return [dict(family=family, label=font['label'], language=font['language'], size=f"{font['size'] / 1e6:.1f} MB", installed=family in installed)
            for family, font in FONTS.items()]


def clear_leftovers(folder):
    """Delete what a download left behind that was cut off, such as by closing the app. One that is running is not touched."""
    if not _one_at_a_time.acquire(blocking=False):
        return
    try:
        for part in Path(folder).glob('.*.part'):
            if re.fullmatch(r'\.[0-9a-f]{32}\.part', part.name):
                try:
                    part.unlink()
                except OSError:
                    pass  # another window of the app is still writing it
    finally:
        _one_at_a_time.release()


def fetch(family, folder):
    """Download a font into ``folder`` and return its file name. Raises ``ValueError`` with words for the user."""
    font = FONTS[family]
    target = Path(folder) / font['url'].rsplit('/', 1)[1]
    with _one_at_a_time:
        if target.is_file():
            return target.name
        target.parent.mkdir(parents=True, exist_ok=True)
        part, digest, size = target.with_name(f'.{uuid.uuid4().hex}.part'), hashlib.sha256(), 0
        try:
            with requests.get(font['url'], timeout=(10, 30), stream=True) as answer, open(part, 'wb') as file:
                answer.raise_for_status()
                for piece in answer.iter_content(1 << 18):
                    size += len(piece)
                    if size > font['size']:
                        break
                    digest.update(piece)
                    file.write(piece)
            if size != font['size'] or digest.hexdigest() != font['sha256']:
                raise ValueError('The downloaded font is not the right file, so it was not used. Try again later.')
            os.replace(part, target)
        except requests.RequestException as error:
            raise ValueError('The font could not be downloaded. Check your internet and try again.') from error
        finally:
            part.unlink(missing_ok=True)
    return target.name
