"""Keep captions and layers with the main sound and the clips when the clips change.

Every caption belongs to a stretch of the main sound, and every layer to what plays under it. When clips are trimmed, cut,
moved or sped up, ``follow`` works out where that stretch is now and puts the captions and layers there.

What is cut away is not lost. It is kept in the project under ``held``, together with the stretch it belongs to, and comes
back when that stretch is shown again. That is also how a caption that a cut shortened gets its full length and its word times back.
"""
from collections import namedtuple
import copy

import caption_layers
import captions_follow
import creator_composition as composition_model
import follow_clips

SHORTEST_CUE = 0.1  # seconds; less than this of a caption is not worth showing
NEAR = 0.002
MOST_HELD = 5000
SHORT_PAUSE = 3.05  # seconds; a caption goes on over a pause this short, as when the picture stands still in the middle of a line
TRIMMED = dict(state='review', note='Line crosses the song trim. Review its text and timing.')

# A stretch of the video in which one thing plays: from ``start`` for ``duration`` seconds, the ``key`` thing from its second ``source`` on.
Stretch = namedtuple('Stretch', 'key start duration source speed')
Shown = namedtuple('Shown', 'start end since until rate')  # where a part of an item is now, which part of it that is, and seconds now per second then


def stretches(settings, assets):
    """The whole video as stretches, in order.

    With clips that carry their sound every clip is a stretch. Under a song only the song counts, because the clips over it may
    change without moving anything; where no sound plays, the time itself is the stretch.
    """
    settings = {**composition_model.DEFAULTS, **settings}
    segments, length, cut = composition_model.timeline(settings, assets)
    if any(segment.get('linked') for segment in segments):
        return [Stretch('sound' if segment.get('linked') else 'clip:' + segment['asset'], segment['start'], segment['duration'],
                        segment['source_start'], segment['speed']) for segment in segments], length
    found, until = [], 0.0
    for piece in composition_model.main_sound(settings, segments, cut):
        if piece['start'] - until > NEAR:
            found.append(Stretch('time', until, piece['start'] - until, until, 1.0))
        found.append(Stretch('sound', piece['start'], piece['duration'], piece['source_start'], piece['speed']))
        until = piece['start'] + piece['duration']
    if length - until > NEAR:
        found.append(Stretch('time', until, length - until, until, 1.0))
    return found, length


def parts_of(found, start, end):
    """Which seconds of which things play from ``start`` to ``end``. ``at`` is the time in the video, ``edges`` tells two stretches of one thing apart."""
    parts = []
    for one in found:
        begin, stop = max(start, one.start), min(end, one.start + one.duration)
        if stop - begin > NEAR / 2:
            parts.append(dict(key=one.key, begin=one.source + (begin - one.start) * one.speed, stop=one.source + (stop - one.start) * one.speed,
                              at=begin, long=stop - begin, edges=[one.source, one.source + one.duration * one.speed]))
    return parts


def _same_edges(part, one):
    return sum(abs(edge - other) < NEAR for edge, other in zip(part['edges'], (one.source, one.source + one.duration * one.speed)))


def places(found, length, parts):
    """Where the parts are shown now, as ``Shown``, in the order of the parts. Seconds that play twice count once."""
    keys, shown = {one.key for one in found}, []
    clips = any(key.startswith('clip:') for key in keys)
    for part in parts:
        rate = (part['stop'] - part['begin']) / part['long']  # seconds of the thing per second of the item
        if part['key'] == 'time' and 'time' not in keys or part['key'].startswith('clip:') and not clips:
            # Nothing it could follow is there any more, as when a song takes the place of clips: it stays at its time.
            stop = min(part['at'] + part['long'], length)
            if stop - part['at'] > NEAR:
                shown.append(Shown(part['at'], stop, part['at'], stop, 1.0))
            continue
        here = []
        for one in sorted((one for one in found if one.key == part['key']), key=lambda one: -_same_edges(part, one)):
            begin, stop = max(part['begin'], one.source), min(part['stop'], one.source + one.duration * one.speed)
            for taken in here:
                if taken[0] < stop and begin < taken[1]:  # shown already by a stretch that fits better
                    begin, stop = (begin, taken[0]) if taken[0] - begin > stop - taken[1] else (taken[1], stop)
            if stop - begin > NEAR / 2:
                here.append((begin, stop, one))
        for begin, stop, one in sorted(here, key=lambda place: place[0]):
            shown.append(Shown(one.start + (begin - one.source) / one.speed, one.start + (stop - one.source) / one.speed,
                               part['at'] + (begin - part['begin']) / rate, part['at'] + (stop - part['begin']) / rate, rate / one.speed))
    return shown


def _moved(time, shown):
    """Where a moment of an item is now. A moment on a cut belongs to the part it begins."""
    for place in reversed(shown):
        if time >= place.since - NEAR:
            return min(place.end, place.start + (time - place.since) * place.rate)
    return shown[0].start


def _nearly(one, other):
    return abs(one - other) < NEAR


def _together(shown):
    """The longest run of places that follow each other without a gap, in the order they are shown now. A short pause inside one line is no gap."""
    runs = []
    for place in sorted(shown, key=lambda place: place.start):
        last = runs[-1][-1] if runs else None
        if last and (place.start - last.end < 0.02 and place.since >= last.until - NEAR or place.start - last.end < SHORT_PAUSE and _nearly(place.since, last.until)):
            runs[-1].append(place)
        else:
            runs.append([place])
    return max(runs, key=lambda run: sum(place.end - place.start for place in run))


def place_cue(cue, shown):
    """A caption at its new time and whether all of it is shown, or None when too little of it is left."""
    run = _together(shown) if shown else []
    if not run or run[-1].end - run[0].start < min(SHORTEST_CUE, (cue['end'] - cue['start']) / 2):
        return None, False
    whole = _nearly(run[0].since, cue['start']) and _nearly(run[-1].until, cue['end']) and sum(p.until - p.since for p in run) > cue['end'] - cue['start'] - 0.01
    start, end = run[0].start, run[-1].end
    if whole and _nearly(start, cue['start']) and _nearly(end, cue['end']):
        return cue, True  # nothing changed for it
    placed = {**cue, 'start': round(start, 3), 'end': round(end, 3)}
    if not whole:
        return {**placed, 'words': [], 'karaoke': dict(TRIMMED)}, False
    words, previous = [], placed['start']
    for word in cue.get('words') or []:
        begin = max(previous, round(_moved(word['start'], run), 3))
        stop = min(placed['end'], round(_moved(word['end'], run), 3))
        if stop - begin < 0.001:
            words = []  # squeezed to nothing, so the line has no word times rather than wrong ones
            break
        words.append({**word, 'start': begin, 'end': stop})
        previous = stop
    return {**placed, 'words': words}, True


def _follow_cues(cues, held, old, new, length):
    kept, records = [], {}
    for cue in cues:
        record, full = held.get(cue.get('id')), cue
        if record and record['shown'] and all(map(_nearly, record['shown'], (cue['start'], cue['end']))):
            # A cut had shortened it and it has not been touched since: go on from its full length. Its text may have been edited.
            whole, parts = record['item'], record['parts']
            full = {**cue, 'start': whole['start'], 'end': whole['end'], 'words': whole.get('words', []) if whole['text'] == cue['text'] else []}
            full.pop('karaoke', None)
            if whole.get('karaoke') and full['words']:
                full['karaoke'] = whole['karaoke']
        else:
            parts = parts_of(old, cue['start'], cue['end'])
        placed, whole = place_cue(full, places(new, length, parts))
        if placed:
            kept.append(placed)
        if not whole and cue.get('id') and parts:
            records[cue['id']] = dict(item=full, parts=parts, shown=[placed['start'], placed['end']] if placed else None)
    present = {cue.get('id') for cue in cues}
    for key, record in held.items():
        if key in present or record['shown']:
            continue  # it is on the timeline, or it was there and has been deleted
        placed, whole = place_cue(record['item'], places(new, length, record['parts']))
        if placed and any(min(placed['end'], other['end']) - max(placed['start'], other['start']) > 0.01 for other in kept):
            placed, whole = None, False  # something else was written there in the meantime
        if placed:
            kept.append(placed)
        if not whole:
            records[key] = {**record, 'shown': [placed['start'], placed['end']] if placed else None}
    return sorted(kept, key=lambda cue: cue['start']), dict(list(records.items())[-MOST_HELD:])


def place_layer(layer, media, shown, spans_all, length):
    """A layer at its new time and whether all of it is there, or None when nothing of it is left."""
    file = caption_layers.file_of(layer, media)
    if spans_all and (file['kind'] == 'image' or layer['loop']):
        return caption_layers.fit_time({**layer, 'start': 0.0, 'duration': length}, file, length), True
    seen = sum(place.end - place.start for place in shown)
    if seen < caption_layers.MIN_SECONDS:
        return None, False
    first = shown[0]
    cut = first.since - layer['start']  # seconds of its beginning that are gone
    if cut < NEAR and _nearly(first.start, layer['start']) and _nearly(seen, layer['duration']) and first.start + seen <= length + NEAR:
        return layer, True
    placed = dict(layer)
    if cut > NEAR:
        if file['kind'] != 'image':
            placed['source_start'] = round(layer['source_start'] + cut * layer['speed'], 3)
            if layer['loop']:
                placed['source_start'] = round(placed['source_start'] % file['duration'], 3)
        placed['points'] = [{**point, 't': round(point['t'] - cut, 3)} for point in layer['points']]  # they stay with what they were set on
    placed.update(start=round(first.start, 3), duration=round(seen, 3))
    caption_layers.fit_time(placed, file, length)
    return placed, placed['duration'] > sum(place.until - place.since for place in shown) - 0.01 and _nearly(cut, 0) and _nearly(shown[-1].until, layer['start'] + layer['duration'])


def place_followed(layer, media, shown, whole, spans_all, length):
    """A layer that follows something in the picture, over every place where the pictures it lay on are now, or None when none is left.

    What it covers must stay covered. So it also lies on what is between those places, and on both when a clip is there twice.
    """
    file = caption_layers.file_of(layer, media)
    if spans_all and (file['kind'] == 'image' or layer['loop']):
        return caption_layers.fit_time({**layer, 'start': 0.0, 'duration': length}, file, length), True
    if not shown:
        return None, False
    start, end = max(0.0, min(place[0] for place in shown)), min(length, max(place[1] for place in shown))
    if end - start < caption_layers.MIN_SECONDS:
        end = min(length, start + caption_layers.MIN_SECONDS)
        start = max(0.0, end - caption_layers.MIN_SECONDS)
    if _close(start, layer['start']) and _close(end, layer['start'] + layer['duration']):
        return layer, whole
    placed = {**layer, 'start': round(start, 3), 'duration': round(end - start, 3)}
    if (cut := shown[0][2] - layer['start']) > 0.01 and file['kind'] != 'image':
        placed['source_start'] = round(layer['source_start'] + cut * layer['speed'], 3)
        if layer['loop']:
            placed['source_start'] = round(placed['source_start'] % file['duration'], 3)
    caption_layers.fit_time(placed, file, length)
    return placed, whole


def _close(one, other):
    return abs(one - other) < 0.01


def _when(layer):
    return [layer['start'], layer['duration'], layer['source_start']]


def _on_pictures(parts):
    return any(part['key'].startswith('film:') for part in parts)


def _follow_layers(layers, held, media, old, old_length, new, length, mover=None):
    """``mover`` (follow_clips.py) knows the pictures, for layers that follow something in them. All others go with the sound."""
    kept, records = [], {}

    def place(layer, parts, spans_all):
        if _on_pictures(parts):
            return place_followed(layer, media, *mover.new.shown(parts), spans_all, length)
        return place_layer(layer, media, places(new, length, parts), spans_all, length)

    for layer in layers:
        record, full = held.get(layer['id']), layer
        parts = mover.old.parts(layer['start'], layer['start'] + layer['duration']) if mover and layer.get('follow') else []
        if record and record['shown'] and all(map(_nearly, record['shown'], _when(layer))) and _on_pictures(record['parts']) == bool(parts):
            whole, parts = record['item'], record['parts']
            full = {**layer, **{key: whole[key] for key in ('start', 'duration', 'source_start', 'points', 'fade_in', 'fade_out')}}
        elif not parts:
            parts = parts_of(old, layer['start'], layer['start'] + layer['duration'])
        spans_all = full is layer and layer['start'] < 0.05 and layer['start'] + layer['duration'] > old_length - 0.05
        placed, whole = place(full, parts, spans_all)
        if placed:
            kept.append(placed)
        if not whole and parts:
            records[layer['id']] = dict(item=full, parts=parts, shown=_when(placed) if placed else None)
    present = {layer['id'] for layer in layers}
    for key, record in held.items():
        if key in present or record['shown'] or record['item']['media'] and record['item']['media'] not in media or _on_pictures(record['parts']) and not mover:
            continue
        placed, whole = place(record['item'], record['parts'], False)
        if placed and len(kept) < caption_layers.MAX_LAYERS:
            kept.append(placed)
        else:
            placed = whole = None
        if not whole:
            records[key] = {**record, 'shown': _when(placed) if placed else None}
    if mover:
        for layer in {id(layer): layer for layer in [*kept, *(record['item'] for record in records.values())]}.values():  # each once
            if layer.get('follow'):
                mover.move(layer)
    return kept, records


def follow(project, settings, assets, folder=None):
    """The project's captions and layers as they belong on the new clips, and what is held back: ``(cues, layers, held)``.

    ``project`` still has its old studio; ``settings`` and ``assets`` are the new ones. Nothing in ``project`` is changed. What layers
    follow is laid out again in new files in ``folder``.
    """
    old_studio, held = project['studio'], project.get('held') or {}
    old, old_length = stretches(old_studio['settings'], old_studio['assets'])
    new, length = stretches(settings, assets)
    held_cues, held_layers = held.get('cues', {}), held.get('layers', {})
    if old_studio['assets']['audio']['file'] != assets['audio']['file']:
        held_cues = {}  # they belong to a sound that is gone
    cues, kept_cues = _follow_cues(copy.deepcopy(project['cues']), held_cues, old, new, length)
    layers, held_layers = copy.deepcopy(project['layers']), copy.deepcopy(held_layers)
    following = any(layer.get('follow') for layer in [*layers, *(record['item'] for record in held_layers.values())])
    mover = follow_clips.Mover(project, settings, assets, folder, captions_follow.keep) if following and folder else None
    layers, kept_layers = _follow_layers(layers, held_layers, project['layer_media'], old, old_length, new, length, mover)
    if caption_layers.most_videos_at_once(layers) > caption_layers.MAX_VIDEOS_AT_ONCE:
        raise ValueError(f'Up to {caption_layers.MAX_VIDEOS_AT_ONCE} videos can play at the same moment, and this change would put more of your layers there. Move one of them first.')
    return cues, layers, dict(cues=kept_cues, layers=kept_layers)


def _checked_part(part):
    begin, stop, at = (composition_model.finite(part[key], 0, 20000) for key in ('begin', 'stop', 'at'))
    long, edges = composition_model.finite(part['long'], 0.0001, 20000), [composition_model.finite(edge, 0, 20000) for edge in part['edges']]
    if stop <= begin or len(edges) != 2 or not isinstance(part['key'], str) or len(part['key']) > 100:
        raise ValueError
    return dict(key=part['key'], begin=begin, stop=stop, at=at, long=long, edges=edges)


def checked(held, media):
    """What the page sends back when it undoes a change, checked. The page got it from the app, so anything odd in it is refused."""
    clean = dict(cues={}, layers={})
    try:
        for kind, size in (('cues', 2), ('layers', 3)):
            for key, record in list((held or {}).get(kind, {}).items())[-MOST_HELD:]:
                item, shown = record['item'], record['shown']
                if item.get('id') != key:
                    raise ValueError
                if kind == 'layers':
                    item = caption_layers.validate([item], media, 7200)[0]
                else:
                    start, end = composition_model.finite(item['start'], 0, 7200), composition_model.finite(item['end'], 0, 7200)
                    if end <= start or not isinstance(item['text'], str) or not isinstance(item.get('words', []), list):
                        raise ValueError
                clean[kind][key] = dict(item=item, parts=[_checked_part(part) for part in record['parts']],
                                        shown=[composition_model.finite(value, 0, 7200) for value in shown] if shown and len(shown) == size else None)
    except (KeyError, TypeError, AttributeError, ValueError):
        raise ValueError('This change could not be undone. Reload the project and try again.') from None
    return clean
