"""Cohere Transcribe 2: a second speech model next to Whisper, for NVIDIA cards. It runs in its own process."""
import json
import re
import shutil
import sys
import unicodedata
import uuid
from pathlib import Path

import job_process

from . import catalog, gpu, models, paths
from .errors import AIUnavailable

ITEM = 'cohere-transcribe-2'
LIBRARIES = 'engine-transformers'
LANGUAGES = frozenset({'ar', 'de', 'el', 'en', 'es', 'fr', 'it', 'ja', 'ko', 'nl', 'pl', 'pt', 'vi', 'zh'})
LONGEST_LINE = 42
LINE_SECONDS = 7.0
LINE_PAUSE = .7
_UNSPACED = re.compile(r'[\u3040-\u30ff\u3400-\u9fff]')


def ready():
    return models.installed(ITEM) and models.installed(LIBRARIES)


def lines(words):
    """Caption lines from timed words: a new one after a sentence, a pause, or when a line gets long."""
    result, line = [], []

    def text(items):
        return ''.join((' ' if i and not (_UNSPACED.search(w['word']) and _UNSPACED.search(items[i - 1]['word'])) else '') + w['word']
                       for i, w in enumerate(items))

    def close():
        if line:
            result.append({'start': line[0]['start'], 'end': line[-1]['end'], 'text': text(line), 'words': list(line)})
            line.clear()
    for word in words:
        if line:
            ended = line[-1]['word'][-1:]
            # Korean, Chinese and Japanese signs are about twice as wide.
            width = sum(2 if unicodedata.east_asian_width(c) in 'WF' else 1 for c in text([*line, word]))
            long = width > LONGEST_LINE or word['end'] - line[0]['start'] > LINE_SECONDS
            if ended in '.!?;…。！？' or word['start'] - line[-1]['end'] > LINE_PAUSE or long or (ended in ',，、' and len(line) >= 4):
                close()
        line.append(word)
    close()
    return result


def transcribe(samples, language=None):
    """``{segments, meta}`` in the shape that Whisper gives, for 16 kHz mono samples."""
    import numpy as np
    item = catalog.get(ITEM)
    model = models.ensure(ITEM)
    libraries = paths.ENGINES_DIR / 'transformers'
    models.ensure(LIBRARIES)
    folder = paths.DATA_DIR / 'cache' / 'speech' / uuid.uuid4().hex
    folder.mkdir(parents=True)
    try:
        np.save(folder / 'audio.npy', np.asarray(samples, dtype=np.float32), allow_pickle=False)
        request = {'libraries': str(libraries), 'model': str(Path(model).parent), 'audio': str(folder / 'audio.npy'),
                   'language': language, 'result': str(folder / 'words.json')}
        (folder / 'request.json').write_text(json.dumps(request), encoding='utf-8')
        with gpu.lease('cohere', item['vram_gb']):
            done = job_process.run([sys.executable, str(Path(__file__).with_name('cohere_worker.py')), str(folder / 'request.json')],
                                   capture_output=True)
        problem = done.stderr.decode('utf-8', errors='replace')
        if done.returncode or not (folder / 'words.json').is_file():
            if 'out of memory' in problem.lower():
                raise AIUnavailable('The graphics card has no room for Cohere Transcribe 2 right now. Close a game or another AI program, or choose Whisper.')
            if 'No module named' in problem:
                raise AIUnavailable('Cohere Transcribe 2 needs the AI pack for NVIDIA cards.', setup_hint='ai_pack')
            last = (problem.strip().splitlines() or ['no message'])[-1][:200]
            raise AIUnavailable(f'Cohere Transcribe 2 stopped: {last}')
        words = [word for word in json.loads((folder / 'words.json').read_text(encoding='utf-8')) if word['word'].strip()]
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    return {'text': ' '.join(word['word'] for word in words), 'language': language, 'segments': lines(words),
            'meta': {'model': item['name'], 'name': item['name'], 'device': 'cuda', 'vad': False, 'language': language}}
