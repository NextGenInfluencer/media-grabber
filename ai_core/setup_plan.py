"""What people can do with the local models, and what this PC still needs for each of it.

The setup screen shows this instead of a list of models. Only ``words`` is needed; everything else is a choice.
"""
import os
from pathlib import Path

from . import asr, catalog, hardware, llm, models, paths, settings
from .errors import AIUnavailable

WORDS, TRANSLATE, SECOND, PERSON, BACKGROUND, SHARPER, ITEM = 'words', 'translate', 'second', 'person', 'background', 'sharper', 'item'
WITHOUT_PACK = ('ollama', 'realesrgan')  # backends that bring everything they need


def planned_profile(info):
    """The kind of PC this is once the AI pack is there. Without the pack, ``current_profile`` says only 'essentials'."""
    override = settings.load().get('profile_override')
    return override if override in hardware.PROFILES else hardware.profile({**info, 'ai_pack': True})


def _resolved(role):
    try:
        return llm.resolve(role)
    except AIUnavailable:
        return None


def _speech():
    try:
        return asr.speech_item()['id']
    except AIUnavailable:
        return None


def _fitting(item_id, profile, role, info):
    """The item, or the first recommended one that fits into the memory of this PC."""
    need = catalog.get(item_id).get('min_system_ram_gb') or 0
    if round(info.get('ram_gb') or 0) >= need:
        return item_id
    return next(iter(catalog.recommended(profile, role, info)), item_id)


def _words(profile, bundle, info):
    kinds = {item_id: catalog.get(item_id)['kind'] for item_id in bundle}
    listening = _speech() or next((_fitting(i, profile, 'speech', info) for i in bundle if kinds[i] == 'asr'), None)
    return ([listening] if listening else []) + [i for i in bundle if kinds[i] == 'separator']


def _translators(profile, bundle, info):
    """``(items for translating, items for a second opinion)``.

    A translator that is already here counts, also when the app would have picked another one.
    """
    helpers = [i for i in bundle if 'helper' in catalog.get(i).get('roles', [])]
    best = next((i for i in catalog.recommended(profile, 'translator') if i in bundle), None)
    here = _resolved('translator')
    main = here.get('item_id') if here else _fitting(best, profile, 'translator', info) if best else None
    if not here and not main:
        return [], []
    item = catalog.get(main) if main else {}
    needed = [main] if main else []
    if not ((here or item).get('translates_mixed_lines') or 'helper' in item.get('roles', [])):
        # TranslateGemma leaves lines that mix languages to the other model.
        helper = _resolved('helper')
        needed += [helper['item_id']] if helper and helper.get('item_id') else [] if helper else helpers[:1]
        return needed, []
    memory = round(info.get('ram_gb') or 0)
    return needed, [i for i in helpers if i not in needed and profile != 'laptop' and memory >= (catalog.get(i).get('min_system_ram_gb') or 0)]


def _with_companions(ids):
    """The items with what they need to run, each once, engines first."""
    found = []
    for item_id in ids:
        found += [i for i in models.closure(item_id) if i not in found]
    return found


def _needs_pack(ids):
    return any(catalog.get(i)['kind'] != 'engine' and catalog.get(i).get('backend') not in WITHOUT_PACK for i in ids)


def _goal(name, ids, states, pack_installed, needed=False):
    ids = _with_companions(ids)
    missing = [i for i in ids if not states[i]['installed']]
    accepted = settings.accepted_licenses()
    pack = _needs_pack(ids) or name == WORDS
    items = []
    for item_id in ids:
        item = catalog.get(item_id)
        items.append({'id': item_id, 'name': item['name'], 'purpose': item.get('purpose'), 'source': item['source'], 'license': item['license'],
                      'size_bytes': item.get('size_bytes') or 0, 'installed': states[item_id]['installed'],
                      'asks': bool(item['license'].get('non_commercial')) and item_id not in accepted})
    return {'id': name, 'needed': needed, 'pack': pack, 'items': items, 'missing': missing,
            'download_bytes': sum(i['size_bytes'] for i in items if not i['installed']),
            'ready': not missing and (pack_installed or not pack)}


def _pack():
    from assets import ai_setup
    installed = all(ai_setup.installed_features().values())
    notice = ai_setup.notice()
    return {'installed': installed, 'id': notice['pack'], 'name': notice['label'], 'reason': notice['reason'], 'summary': notice['summary'],
            'blocked': None if installed else notice['blocked'], 'items': notice['items'],
            'download_bytes': 0 if installed else notice['approx_download_mb'] * 1024 ** 2,
            'disk_bytes': 0 if installed else notice['approx_disk_mb'] * 1024 ** 2,
            'free_bytes': None if notice['disk_free_mb'] is None else notice['disk_free_mb'] * 1024 ** 2}


def _same_drive(one, other):
    def drive(path):
        path = Path(path)
        while not path.exists() and path != path.parent:
            path = path.parent
        return os.stat(path).st_dev
    try:
        return drive(one) == drive(other)
    except OSError:
        return True


def _focus(hint, goals, states, pack_installed):
    """The goal that a message with this ``setup_hint`` is about. A model outside the goals becomes one of its own."""
    if hint == 'ai_pack':
        return WORDS
    if not isinstance(hint, str) or not catalog.exists(hint) or catalog.get(hint).get('retired'):
        return None
    for goal in goals:
        if any(item['id'] == hint for item in goal['items']):
            return goal['id']
    goals.append({**_goal(ITEM, [hint], states, pack_installed), 'title': catalog.get(hint)['name'], 'about': catalog.get(hint).get('purpose')})
    return ITEM


def plan(hint=None):
    """Everything the setup screen shows. ``hint`` is the ``setup_hint`` of the message that led there."""
    import cutout
    import upscale
    info = hardware.detect()
    profile = planned_profile(info)
    states, pack, bundle = models.status(), _pack(), catalog.bundle(profile)
    goals = []
    if bundle:
        translate, second = _translators(profile, bundle, info)
        goals.append(_goal(WORDS, _words(profile, bundle, info), states, pack['installed'], needed=True))
        for name, ids in ((TRANSLATE, translate), (SECOND, second), (PERSON, ['rvm-person']),
                          (BACKGROUND, [cutout.FAST if pack['id'] == 'gpu' and profile.startswith('gpu') else cutout.ANY])):
            if ids:
                goals.append(_goal(name, ids, states, pack['installed']))
        if translate == [] and _resolved('translator'):  # a model of the person's own, which the catalog does not know
            goals.insert(1, _goal(TRANSLATE, [], states, pack['installed']))
    if upscale.offered():
        goals.append(_goal(SHARPER, [upscale.MODEL], states, pack['installed']))
    focus = _focus(hint, goals, states, pack['installed'])
    return {
        'goals': goals, 'focus': focus if any(goal['id'] == focus for goal in goals) else None, 'pack': pack,
        'hardware': info, 'profile': profile, 'detected_profile': hardware.profile({**info, 'ai_pack': True}),
        'override': settings.load().get('profile_override'), 'profiles': list(hardware.PROFILES),
        'free_bytes': models.free_space(), 'one_drive': _same_drive(paths.APP_DIR, paths.MODELS_DIR), 'spare_bytes': models.DISK_MARGIN,
    }
