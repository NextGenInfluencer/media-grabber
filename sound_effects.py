"""The sound effects of Captions Studio: short recordings that anybody may use for anything (CC0).

assets/sounds/sounds.json names each one, where it comes from and who made it. tools/make_sounds.py cut them out of the recordings.
A project keeps its own copy of a sound, so it goes on playing when a sound is taken out of the app.
"""
import json
from pathlib import Path

FOLDER = Path(__file__).resolve().parent / 'assets' / 'sounds'
KIND = '.mp3'
SOUNDS = {sound['id']: sound for sound in json.loads((FOLDER / 'sounds.json').read_text(encoding='utf-8'))}
NAMES = {name: sound['name'] for name, sound in SOUNDS.items()}


def path(name):
    """The file of a sound. Only names from the list are ever looked up."""
    return FOLDER / (SOUNDS[name]['id'] + KIND)
