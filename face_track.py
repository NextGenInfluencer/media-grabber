"""Follow a face, or any point, through the main video of Captions Studio, so that a sticker, a picture, a text or a blur can stay on it.

Hiding someone is what this is for, so it would rather cover too much than too little: every picture is looked at, forwards and
backwards from the moment where the person was picked, the cover grows where the app is unsure, and it stays at the last place when
the face is lost. Those moments are noted, for the editor to show.

``find`` returns a track: for every picture where the thing is (its middle in % of the frame, and its size in % of the frame's width),
the pictures at which a new shot begins, and the unsure stretches. ``caption_layers`` reads it.
"""
from collections import namedtuple
from pathlib import Path

import cv2
import numpy as np

import job_process as process

MODEL_FILE = Path(__file__).resolve().parent / 'assets' / 'face_detection_yunet_2023mar.onnx'
WHO_FILE = MODEL_FILE.with_name('face_recognition_sface_2021dec.onnx')  # tells one person from another
LONG_SIDE = 960         # of the pictures in which faces are looked for
FLOW_SIDE = 640         # of the pictures in which movement is followed
LOWEST_SCORE = 0.35     # a weak find counts only near the place where the face is expected
DARK = 60               # a picture darker than this on average (0-255) is lit up first
CERTAIN_SCORE = 0.6     # a face that nobody pointed at has to be this clear
NEAR = 0.75             # how far from the expected place a face may be, in face sizes
UNSURE_AFTER = 0.2      # seconds without a clear find
FORGET_AFTER = 1.5      # seconds without a find or any followed point: then the place is only held
SAME_PERSON = 0.66      # how alike two people have to be after a cut: in tests others came to 0.61 at most, the same one to 0.9 and more
SURELY = 0.78           # from here on it needs no check
CLEARLY = 0.12          # and how much more alike than the next person
CUT_LEVEL, CUT_AGAINST = 14, 4.0  # as in clip_fixes.py, but quicker to see a cut: to go on over one would follow the wrong thing
LIKE_BEFORE = 0.45      # how much a point has to look like it did a moment ago; when something is in front of it, it does not

Face = namedtuple('Face', ('x', 'y', 'size', 'turn', 'score', 'look'))  # in pixels of the looked-at picture; ``size`` is its height
GAP = 3                 # pictures that a face may be missing from while it still counts as the same one


class Finder:
    """Every face in a picture, also weak ones, with what they look like."""

    def __init__(self, width, height):
        # From memory, because OpenCV cannot open paths with non-English letters on Windows.
        model = np.frombuffer(MODEL_FILE.read_bytes(), dtype=np.uint8)
        self.detector = cv2.FaceDetectorYN.create('onnx', model, np.empty(0, dtype=np.uint8), (width, height), LOWEST_SCORE, 0.3, 200)
        self.who = cv2.FaceRecognizerSF.create('onnx', np.frombuffer(WHO_FILE.read_bytes(), dtype=np.uint8), np.empty(0, dtype=np.uint8))

    def rows(self, picture):
        """What the model says about each face: its box, where the eyes, nose and mouth are, and how sure it is. Also the picture it looked at."""
        light = float(picture.mean())
        if light < DARK:  # faces in the dark are found once the picture is lit up and its grain is calmed
            picture = cv2.convertScaleAbs(cv2.GaussianBlur(picture, (5, 5), 0), alpha=min(6.0, 100 / max(light, 1)))
        found = self.detector.detect(picture)[1]
        return ([] if found is None else list(found)), picture

    def __call__(self, picture):
        rows, picture = self.rows(picture)
        faces = []
        for row in rows:
            one = row.tolist()
            x, y, wide, high, right_x, right_y, left_x, left_y = one[:8]
            turn = float(np.degrees(np.arctan2(left_y - right_y, left_x - right_x))) if abs(left_x - right_x) > wide * 0.2 else 0.0
            faces.append(Face(x + wide / 2, y + high / 2, max(high, wide), turn, one[-1], Look(self.who, self.who.alignCrop(picture, row), _colours(picture, x, y, wide, high))))
        return faces


class Look:
    """What someone looks like: their face, worked out only when it is asked for, and the colours of their hair and clothes."""

    def __init__(self, who, face, colours):
        self.who, self.picture, self.colours, self.known = who, face, colours, None

    @property
    def face(self):
        if self.known is None:
            traits = self.who.feature(self.picture).ravel()
            self.known = traits / max(1e-6, float(np.linalg.norm(traits)))
        return self.known


def _colours(picture, x, y, wide, high):
    """Roughly the colours of the face and hair, and of what is worn below it."""
    height, width = picture.shape[:2]
    parts = []
    for left, top, right, bottom in ((x - wide * 0.25, y - high * 0.35, x + wide * 1.25, y + high), (x - wide * 0.6, y + high * 1.15, x + wide * 1.6, y + high * 2.2)):
        part = picture[max(0, int(top)):max(0, min(height, int(bottom))), max(0, int(left)):max(0, min(width, int(right)))]
        if part.size < 48:
            parts.append(np.zeros(96, np.float32))
            continue
        shades = cv2.cvtColor(part, cv2.COLOR_BGR2LAB)
        colour = cv2.calcHist([shades], [1, 2], None, [8, 8], [96, 160, 96, 160]).ravel()
        light = cv2.calcHist([shades], [0], None, [32], [0, 256]).ravel()
        both = np.concatenate([colour / max(1, colour.sum()), light / max(1, light.sum())])
        parts.append(np.sqrt(both))
    return np.concatenate(parts)


def likeness(one, other):
    """How alike two looks are, from 0 to 1. Above about 0.6 it is the same person."""
    face = float(np.clip((float(one.face @ other.face) + 0.05) / 0.65, 0, 1))
    one, other = one.colours, other.colours
    pieces = [(one[at:at + size], other[at:at + size], weight) for at, size, weight in ((0, 64, 0.35), (64, 32, 0.15), (96, 64, 0.35), (160, 32, 0.15))]
    used = [(float(first @ second), weight) for first, second, weight in pieces if first.any() and second.any()]
    return 0.75 * face + 0.25 * (sum(value * weight for value, weight in used) / sum(weight for _, weight in used) if used else 0.0)


class Pictures:
    """The small grey pictures of the whole stretch, packed, so that movement can be followed in both directions."""

    def __init__(self):
        self.packed, self.kept = [], {}

    def add(self, grey):
        self.packed.append(cv2.imencode('.jpg', grey, [cv2.IMWRITE_JPEG_QUALITY, 88])[1])

    def __getitem__(self, number):
        if number not in self.kept:
            if len(self.kept) > 6:
                self.kept.pop(next(iter(self.kept)))
            self.kept[number] = cv2.imdecode(self.packed[number], cv2.IMREAD_GRAYSCALE)
        return self.kept[number]

    def __len__(self):
        return len(self.packed)


def _follow_move(before, after, x, y, size, scale):
    """Where a box went from one picture to the next, from how the points in it moved: (x, y, size, share of points that agree), or None."""
    reach = size * 0.42
    grid = np.linspace(-1, 1, 9)
    spots = np.float32([[x + across * reach * 0.8, y + down * reach] for down in grid for across in grid if across * across + down * down <= 1.02]) * scale
    height, width = before.shape
    spots = spots[(spots[:, 0] > 2) & (spots[:, 0] < width - 3) & (spots[:, 1] > 2) & (spots[:, 1] < height - 3)]
    if len(spots) < 12:
        return None
    options = dict(winSize=(17, 17), maxLevel=4, criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 20, 0.03), minEigThreshold=5e-4)
    there, found, _ = cv2.calcOpticalFlowPyrLK(before, after, spots.reshape(-1, 1, 2), None, **options)
    back, again, _ = cv2.calcOpticalFlowPyrLK(after, before, there, None, **options)
    there, back = there.reshape(-1, 2), back.reshape(-1, 2)
    good = (found.ravel() == 1) & (again.ravel() == 1) & (np.linalg.norm(back - spots, axis=1) < 1.2)
    if good.sum() < 8:
        return None
    first, then = spots[good], there[good]
    move = np.median(then - first, axis=0)
    apart = np.linalg.norm(first - np.median(first, axis=0), axis=1)
    far = apart > np.median(apart)
    grown = np.linalg.norm(then - np.median(then, axis=0), axis=1)
    growth = float(np.clip(np.median(grown[far] / np.maximum(apart[far], 1)), 0.9, 1.1)) if far.sum() >= 5 else 1.0
    agree = np.linalg.norm(then - first - move, axis=1) < max(1.5, size * scale * 0.06)
    return x + move[0] / scale, y + move[1] / scale, size * growth, float(agree.sum() / len(spots))


def _worth_following(picture, x, y, side, scale):
    """How large the part round a point has to be, so that there is something in it to follow: a plain wall has nothing."""
    for share in (0.12, 0.18, 0.26):
        half = side * share / 2
        left, top = max(0, int((x - half) * scale)), max(0, int((y - half) * scale))
        part = picture[top:int((y + half) * scale), left:int((x + half) * scale)]
        if part.size and (spots := cv2.goodFeaturesToTrack(part, 40, 0.05, 4)) is not None and len(spots) >= 14:
            return side * share
    return side * 0.18


def _patch(picture, x, y, size, scale):
    """What is at a place, small and without its brightness, to be compared."""
    half = max(6, size * scale / 2)
    part = cv2.getRectSubPix(picture, (round(half * 2), round(half * 2)), (float(x * scale), float(y * scale)))
    part = cv2.resize(part, (24, 24), interpolation=cv2.INTER_AREA).astype(np.float32)
    part -= part.mean()
    return part / max(1.0, float(np.linalg.norm(part)))


Seat = namedtuple('Seat', ('x', 'y', 'size', 'turn', 'sure'))  # sure: 1 found, 0 only followed or held


class Person:
    """Who is followed: every clear look at them, to know them again."""

    def __init__(self):
        self.looks = []

    def add(self, look):
        if len(self.looks) < 40:
            self.looks.append(look)

    def like(self, look):
        if not self.looks:
            return 0.0
        return float(np.mean(sorted((likeness(look, own) for own in self.looks), reverse=True)[:5]))

    def same_face(self, look):
        """How alike the faces alone are, on the scale of ``like``: colours do not count, because after a cut they say little."""
        alike = sorted((float(look.face @ own.face) for own in self.looks), reverse=True)[:5]
        return 0.33 + 0.75 * float(np.mean(alike)) if alike else 0.0


def chains(faces, cuts):
    """For every face in every picture the number of the chain it belongs to: a face that is found again and again at nearly the same place."""
    names, open_chains, count, cuts = [], [], 0, set(cuts)  # an open chain is [number, face, the picture it was last found in]
    for number, found in enumerate(faces):
        if number in cuts:
            open_chains = []
        open_chains = [chain for chain in open_chains if number - chain[2] <= GAP]
        near = sorted((np.hypot(face.x - chain[1].x, face.y - chain[1].y) / chain[1].size, at, spot)
                      for at, face in enumerate(found) for spot, chain in enumerate(open_chains) if abs(np.log(face.size / chain[1].size)) < 0.3)
        own, taken = {}, set()
        for apart, at, spot in near:
            if apart < 0.35 and at not in own and spot not in taken:
                own[at] = open_chains[spot][0]
                open_chains[spot][1:] = [found[at], number]
                taken.add(spot)
        for at, face in enumerate(found):
            if at not in own:
                own[at] = count
                open_chains.append([count, face, number])
                count += 1
        names.append([own[at] for at in range(len(found))])
    return names


def _walk(seats, faces, pictures, start, stop, step, person, rate, scale, is_face, names=None):
    """Go from a picture where the place is known to ``stop``, picture by picture, and note the place in each.

    Returns the picture from which on it could be someone else, because two people who look alike were at the same place, or None.
    """
    seat, lost, hidden, weak, mixed, crossed = seats[start], 0, 0, 0, None, 0
    paces, sizes = [], [seat.size]
    looked = None if is_face else _patch(pictures[start], seat.x, seat.y, seat.size, scale)
    rivals = set()  # the chains of other people: they were seen beside the one who is followed
    for number in range(start + step, stop, step):
        if number % 25 == 0:
            process.check_cancelled()
        moved = _follow_move(pictures[number - step], pictures[number], seat.x, seat.y, seat.size, scale)
        # A face that is hidden for long pulls the followed points along with whatever hides it: then the place is held.
        trusted = moved and moved[3] >= 0.35 and hidden < FORGET_AFTER * rate
        alike = 0.0
        if trusted and looked is not None:
            here = _patch(pictures[number], *moved[:3], scale)
            alike = float((here * looked).sum())
            trusted = alike > LIKE_BEFORE
            if alike > 0.75:
                looked = here
        x, y, size = moved[:3] if trusted else (seat.x, seat.y, seat.size)
        usual = float(np.median(sizes))
        others = [face for face, name in zip(faces[number], names[number]) if name in rivals and np.hypot(face.x - x, face.y - y) < usual * 1.4] if is_face else []
        crossed = round(rate * 1.5) if others else max(0, crossed - 1)
        if (lost or seat.size < usual * 0.85) and crossed and len(paces) >= 5:
            # Someone passes in front: the followed points would go with them, so the person is expected where their own pace leads.
            pace = np.median(paces, axis=0)
            x, y, size, trusted = seat.x + pace[0], seat.y + pace[1], usual, None
        chosen, unclear = None, False
        if is_face:
            room = NEAR * (1 + min(2.0, lost / rate * 1.5))
            rated = []
            for face, name in zip(faces[number], names[number]):
                if name in rivals:
                    continue
                apart, grown = np.hypot(face.x - x, face.y - y) / size, abs(np.log(face.size / size))
                if apart < room and grown < 0.7 + min(0.6, lost / rate):
                    alike = person.like(face.look)
                    rated.append((apart / room + grown * 0.5 + (1 - alike) * (1.6 if lost > rate * 0.3 else 0.9) - face.score * 0.2, alike, face, name))
            rated.sort(key=lambda one: one[0])
            if rated and (lost < rate * 0.5 or rated[0][1] > SAME_PERSON - 0.16):
                chosen = rated[0][2]
                # Two people at the same place: either could be the one.
                unclear = len(rated) > 1 and rated[1][0] - rated[0][0] < 0.35 and np.hypot(rated[1][2].x - chosen.x, rated[1][2].y - chosen.y) < size * 1.1
                if mixed is None and (unclear or lost > rate * 0.1 and crossed):
                    alike = [person.like(face.look) for face in faces[number] if face is not chosen and face.score > 0.5 and np.hypot(face.x - x, face.y - y) < size * 3]
                    if alike and max(alike) > rated[0][1] - CLEARLY:
                        mixed = number
        if chosen:
            lost = hidden = 0
            weak = weak + 1 if chosen.score < 0.5 else 0
            unclear = unclear or weak > UNSURE_AFTER * rate
            weight = 0.85 if trusted else 1.0
            hiding = crossed and chosen.size < usual * 0.85  # only a part of the face is seen beside whoever is in front
            if hiding and len(paces) >= 5:
                weight = 0.3
            elif seat.sure:
                paces = [*paces[-round(rate):], (chosen.x - seat.x, chosen.y - seat.y)]
                sizes = [*sizes[-round(rate):], chosen.size]
            if not unclear and chosen.score > CERTAIN_SCORE:
                rivals |= {name for face, name in zip(faces[number], names[number]) if face is not chosen and name != rated[0][3] and face.score > CERTAIN_SCORE
                           and np.hypot(face.x - chosen.x, face.y - chosen.y) > chosen.size * 0.4}
            seat = Seat(chosen.x * weight + x * (1 - weight), chosen.y * weight + y * (1 - weight), chosen.size * weight + size * (1 - weight), chosen.turn, 0 if unclear else 1)
            if chosen.score > CERTAIN_SCORE and not unclear and number % 5 == 0:
                person.add(chosen.look)
        else:
            lost += 1
            hidden += 1
            fine = trusted and (lost <= UNSURE_AFTER * rate if is_face else moved[3] >= 0.5 or alike > 0.7)
            seat = Seat(x, y, float(np.clip(size, seat.size * 0.97, seat.size * 1.03)), seat.turn, 1 if fine else 0)
            if not is_face and trusted:
                hidden = 0
        seats[number] = seat
    return mixed


def _both_ways(seats, faces, pictures, begin, end, start, person, rate, scale, names):
    """Where the face was lost and came back, go back from where it came back too. Between the two ways the cover holds both places."""
    for step, numbers in ((1, range(start, end)), (-1, range(start, begin - 1, -1))):
        gap = []
        for number in numbers:
            if seats[number].sure:
                if len(gap) >= 2:
                    back = [None] * len(seats)
                    back[number] = seats[number]
                    _walk(back, faces, pictures, number, gap[0] - step, -step, person, rate, scale, True, names)
                    for at, lost in enumerate(gap):
                        there, here, share = seats[lost], back[lost], (at + 1) / (len(gap) + 1)
                        apart = min(np.hypot(there.x - here.x, there.y - here.y), 1.5 * max(there.size, here.size))
                        seats[lost] = Seat(there.x * (1 - share) + here.x * share, there.y * (1 - share) + here.y * share,
                                           max(there.size, here.size) + 2 * apart * max(share, 1 - share), there.turn, 0)
                gap = []
            else:
                gap.append(number)


def _somebody_known(faces, names, begin, end, person):
    """Whoever is most like the person in a new shot: the picture and the face to start from, how alike, and how far ahead of the next one."""
    looks = {}  # for each chain of finds some clear ones, spread over the shot
    for number in range(begin, end, max(1, (end - begin) // 60)):
        for face, name in zip(faces[number], names[number]):
            if face.score > CERTAIN_SCORE:
                looks.setdefault(name, []).append((number, face))
    rated = []
    for some in looks.values():
        some = [(min(person.like(face.look), person.same_face(face.look)), number, face) for number, face in some[::max(1, len(some) // 12)]]
        some.sort(key=lambda one: -one[0])
        # One picture can be like anybody, so the better half of them counts together, and a few finds count for less.
        better = [one[0] for one in some[:max(1, (len(some) + 1) // 2)]]
        rated.append((float(np.mean(better)) * min(1.0, 0.76 + 0.06 * len(some)), some[0][1], some[0][2]))
    if not rated:
        return None
    rated.sort(key=lambda one: -one[0])
    alike, number, face = rated[0]
    return number, face, alike, alike - max((one[0] for one in rated[1:]), default=0)


def shot_edges(small):
    """The pictures at which a new shot begins. ``small`` holds every picture at 48 x 48."""
    small = np.asarray(small, np.int16).reshape(len(small), -1)
    level = small - small.mean(axis=1, keepdims=True).astype(np.int16)
    change = np.abs(np.diff(level, axis=0)).mean(axis=1)
    found = []
    for at, size in enumerate(change):
        near = np.delete(change[max(0, at - 4):at + 5], min(at, 4))
        if size > CUT_LEVEL and size > CUT_AGAINST * (np.median(near) if len(near) else 0):
            found.append(at + 1)
    return found


def _even(values, sigma, edges, moves=False):
    """Smooth without lagging behind, and never across a cut."""
    reach = max(1, int(sigma * 3))
    kernel = np.exp(-0.5 * (np.arange(-reach, reach + 1) / sigma) ** 2)
    done = np.array(values, float)
    for begin, end in edges:
        if end - begin > 2:
            done[begin:end] = np.convolve(np.pad(done[begin:end], reach, **(dict(mode='reflect', reflect_type='odd' if moves else 'even') if end - begin > reach else dict(mode='edge'))), kernel / kernel.sum(), mode='valid')
    return done


def _largest_near(values, reach, edges):
    done = np.array(values, float)
    for begin, end in edges:
        padded = np.pad(done[begin:end].copy(), reach, mode='edge')
        done[begin:end] = np.lib.stride_tricks.sliding_window_view(padded, 2 * reach + 1).max(axis=1)
    return done


def find(frames, size, rate, picks, total=None, progress=None, known_cuts=()):
    """Follow what somebody pointed at. ``picks`` are (second, x, y), with x and y as shares of the frame: the first says what it is, and
    more of them say where it is in shots in which it was not found. ``known_cuts`` are pictures at which a new shot is known to begin.

    ``frames`` gives every picture as BGR, ``size`` (width, height) large. Returns the track; see the top of this file.
    """
    width, height = size
    finder, pictures, faces, small = Finder(width, height), Pictures(), [], []
    scale = min(1.0, FLOW_SIDE / max(width, height))
    for number, picture in enumerate(frames):
        process.check_cancelled()
        grey = cv2.cvtColor(picture, cv2.COLOR_BGR2GRAY)
        small.append(cv2.resize(grey, (48, 48), interpolation=cv2.INTER_AREA))
        pictures.add(cv2.resize(grey, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else grey)
        faces.append(finder(picture))
        if progress and total and number % 10 == 0:
            progress(min(0.85, number / total * 0.85))
    count = len(pictures)
    if not count:
        raise ValueError('There is no picture here to follow.')
    cuts = sorted({*shot_edges(small), *(cut for cut in known_cuts if 0 < cut < count)})
    edges, names = list(zip([0, *cuts], [*cuts, count])), chains(faces, cuts)
    person, seats, is_face = Person(), [None] * count, None
    doubtful = np.zeros(count, bool)

    def both(at, begin, end):
        after, before = (_walk(seats, faces, pictures, at, stop, step, person, rate, scale, is_face, names) for stop, step in ((end, 1), (begin - 1, -1)))
        if is_face:
            _both_ways(seats, faces, pictures, begin, end, at, person, rate, scale, names)
        if after is not None:
            doubtful[after:end] = True
        if before is not None:
            doubtful[begin:before + 1] = True

    pointed = set()
    for second, x, y in picks:
        start, x, y = min(count - 1, max(0, round(second * rate))), x * width, y * height
        near = [face for face in faces[start] if np.hypot(face.x - x, face.y - y) < face.size * 0.75]
        if is_face is None:
            is_face = bool(near)
        shot = next(edge for edge in edges if edge[0] <= start < edge[1])
        if shot in pointed:
            continue
        if near and is_face:
            first = min(near, key=lambda face: np.hypot(face.x - x, face.y - y))
            person.add(first.look)
            seats[start] = Seat(first.x, first.y, first.size, first.turn, 1)
        else:
            # Not a face, or one that only a person sees: then it is as large as the face was elsewhere.
            known = [seat.size for seat in seats if seat and seat.sure]
            seats[start] = Seat(x, y, float(np.median(known)) if known else _worth_following(pictures[start], x, y, min(width, height), scale), 0.0, 1)
        both(start, *shot)
        pointed.add(shot)
    if not is_face:
        # A point is not found again after a cut by itself, so somebody has to say whether it is there.
        for begin, end in edges:
            doubtful[begin:end] |= (begin, end) not in pointed
    if is_face:
        for number, (begin, end) in enumerate(edges):
            if (begin, end) in pointed:
                continue
            process.check_cancelled()
            known = _somebody_known(faces, names, begin, end, person)
            if known and known[2] >= SAME_PERSON:
                at, face, alike, ahead = known
                seats[at] = Seat(face.x, face.y, face.size, face.turn, 1)
                looks = list(person.looks)
                both(at, begin, end)
                if alike < SURELY or ahead < CLEARLY:
                    doubtful[begin:end] = True
                    person.looks = looks  # if it was someone else, they must not be looked for from now on
            elif known and known[2] >= SAME_PERSON - 0.04:
                doubtful[begin:end] = True  # someone is there, and it could be them
            if progress:
                progress(0.85 + 0.14 * (number + 1) / len(edges))
    return _track(seats, doubtful, edges, size, rate, is_face)


def _track(seats, doubtful, edges, size, rate, is_face):
    """The even path of what was followed, large enough to hold every place it really was in, and the stretches to check."""
    width, height = size
    shown = np.array([seat is not None for seat in seats])
    held = [seat or Seat(0, 0, 0, 0, 1) for seat in seats]
    x, y, large, turn, sure = (np.array([getattr(seat, key) for seat in held], float) for key in Seat._fields)
    turn = np.degrees(np.unwrap(np.radians(turn)))
    even_x, even_y = _even(x, rate * 0.06, edges, True), _even(y, rate * 0.06, edges, True)
    # A face that is half hidden or turned away is found too small, so for a moment the larger size counts.
    large = _largest_near(large, round(rate * (0.45 if is_face else 0.1)), edges)
    even_large = _even(large, rate * 0.12, edges)
    # Where the even path is not quite where the face was, the cover is that much larger.
    missed = 2 * np.hypot(even_x - x, even_y - y) + np.maximum(0, large - even_large)
    spread = max(1, round(rate * 0.1))
    even_large += _even(_largest_near(missed, spread, edges), rate * 0.05, edges)
    unsure = (sure < 0.5) & shown
    if is_face:
        growth = _even(np.where(unsure, 0.3, 0.0), rate * 0.12, edges)
        even_large *= 1 + growth
    unsure |= doubtful
    return dict(kind='face' if is_face else 'point', rate=rate, shape=round(width / height, 5),
                x=[round(value / width * 100, 2) for value in even_x], y=[round(value / height * 100, 2) for value in even_y],
                size=[round(value / width * 100, 2) if there else 0 for value, there in zip(even_large, shown)],
                turn=[round(value, 1) for value in _even(turn, rate * 0.1, edges)],
                cuts=[begin for begin, _ in edges[1:]], unsure=_stretches(unsure, rate))


def _stretches(flags, rate):
    """The stretches in which a flag is set, as [first second, last second]. Ones close together are one."""
    found = []
    for number in np.flatnonzero(flags):
        second = float(number / rate)
        if found and second - found[-1][1] < 0.4:
            found[-1][1] = round(second + 1 / rate, 3)
        else:
            found.append([round(second, 3), round(second + 1 / rate, 3)])
    return found


def corrected(track, second, place=None):
    """A track after somebody looked at it at ``second``: with ``place`` (x, y and size) it is put right there, without it was right.

    The unsure stretch round that moment counts as checked. The correction holds for that stretch and fades out at its ends, where
    the track is sure again; between two corrections it goes from one to the other.
    """
    rate, count = track['rate'], len(track['x'])
    at = min(count - 1, max(0, round(second * rate)))
    edges = [0, *track['cuts'], count]
    shot = next((begin, end) for begin, end in zip(edges, edges[1:]) if begin <= at < end)
    stretch = next((one for one in track['unsure'] if one[0] - 0.1 <= second <= one[1] + 0.1), None)
    if stretch:
        begin, end = max(shot[0], round(stretch[0] * rate)), min(shot[1], round(stretch[1] * rate))
    else:
        begin, end = max(shot[0], at - round(rate * 0.5)), min(shot[1], at + round(rate * 0.5))
    done = {**track, 'unsure': [one for one in track['unsure'] if one is not stretch], 'touched': [*track.get('touched', []), [begin, end]]}
    if not place:
        return done
    done['put'] = sorted([one for one in track.get('put', []) if one[0] != at] + [[at, begin, end]])
    before = max([one[0] for one in track.get('put', []) if begin <= one[0] < at], default=None)
    after = min([one[0] for one in track.get('put', []) if at < one[0] < end], default=None)
    # Where the shot begins or ends there is nothing to come back to, so the correction holds up to there.
    left = (before, 0.0) if before is not None else (begin, 1.0 if begin == shot[0] else 0.0)
    right = (after, 0.0) if after is not None else (end - 1, 1.0 if end == shot[1] else 0.0)
    numbers = np.arange(left[0], right[0] + 1)
    share = np.interp(numbers, [left[0], at, right[0]] if left[0] < at < right[0] else [at, right[0]] if left[0] >= at else [left[0], at],
                      [left[1], 1.0, right[1]] if left[0] < at < right[0] else [1.0, right[1]] if left[0] >= at else [left[1], 1.0])
    for key in ('x', 'y', 'size'):
        values = list(track[key])
        moved = place[key] - (values[at] if track['size'][at] else 0)
        for number, part in zip(numbers.tolist(), share.tolist()):
            values[number] = round(values[number] + moved * part if track['size'][number] else place[key], 2)
        done[key] = values
    return done
