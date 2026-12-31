"""Follow a face: plan a 9:16 crop that keeps people in the picture.

The video is read once at a small size to find faces. The result is an FFmpeg filter plus a
file of timed crop positions, so the crop is part of the final encode and not an extra one.
"""
from pathlib import Path

import cv2
import imageio_ffmpeg
import numpy as np

import job_process as subprocess
from job_process import check_cancelled

MODEL_FILE = Path(__file__).resolve().parent / 'assets' / 'face_detection_yunet_2023mar.onnx'
MODES = ('largest', 'custom_point', 'left', 'right', 'center', 'split_screen')
SCAN_WIDTH = 640
LOOKS_PER_SECOND = 5
MIN_SCORE = 0.7
LOST_SECONDS = 1.0      # a shorter gap is a missed look, not an empty shot
EASE_SECONDS = 0.35
DEAD_ZONE = 0.015       # share of the picture width a face may move before the crop follows
CUT_LEVEL = 24          # mean brightness change (0-255) that can be a new shot


class FaceFinder:
    """YuNet face detector. Returns (centre x, area) with x as a share of the picture width."""

    def __init__(self, width, height):
        self.width, self.height = width, height
        # From memory, because OpenCV cannot open paths with non-English letters on Windows.
        model = np.frombuffer(MODEL_FILE.read_bytes(), dtype=np.uint8)
        self.detector = cv2.FaceDetectorYN.create(
            'onnx', model, np.empty(0, dtype=np.uint8), (width, height), MIN_SCORE)

    def __call__(self, frame):
        return [(x, area) for x, _, area in self.places(frame)]

    def places(self, frame):
        """The same with the height of the centre: (centre x, centre y, area)."""
        faces = self.detector.detect(frame)[1]
        return [] if faces is None else [((f[0] + f[2] / 2) / self.width, (f[1] + f[3] / 2) / self.height, f[2] * f[3]) for f in faces.tolist()]


class CutFinder:
    """Say for one frame after another whether a new shot begins with it."""

    def __init__(self):
        self.before, self.usual = None, 0.0

    def __call__(self, frame):
        tiny = cv2.resize(frame, (64, 36), interpolation=cv2.INTER_AREA).astype(np.int16)
        change = float(np.abs(tiny - self.before).mean()) if self.before is not None else 0.0
        cut = change > CUT_LEVEL and change > self.usual * 4
        self.usual = 0.0 if cut else self.usual * 0.8 + change * 0.2
        self.before = tiny
        return cut


class Follower:
    """Choose which face to follow, one look at a time. None means nobody to follow."""

    def __init__(self, mode, target_x=None):
        self.mode = mode if mode in MODES else 'largest'
        self.anchor = target_x if self.mode == 'custom_point' else None
        self.locked = False
        self.misses = 0

    def new_shot(self):
        self.locked = False

    def __call__(self, faces):
        choice = self._choose(faces) if faces else None
        if choice is None:
            self.misses += 1
            if self.misses > LOST_SECONDS * LOOKS_PER_SECOND:
                self.locked = False
        else:
            self.misses = 0
            self.locked = True
            self.anchor = choice
        return choice

    def _choose(self, faces):
        xs = [x for x, _ in faces]
        if self.mode == 'left':
            return min((x for x in xs if x < 0.65), default=None)
        if self.mode == 'right':
            return max((x for x in xs if x > 0.35), default=None)
        if self.mode == 'center':
            return (min(xs) + max(xs)) / 2
        if self.mode == 'custom_point' and self.anchor is not None:
            closest = min(xs, key=lambda x: abs(x - self.anchor))
            return closest if not self.locked or abs(closest - self.anchor) < 0.35 else None
        x, area = max(faces, key=lambda face: face[1])
        if self.locked:
            nearby = [face for face in faces if abs(face[0] - self.anchor) < 0.30]
            # Stay with the same person unless someone else is much larger.
            if nearby:
                near_x, near_area = max(nearby, key=lambda face: face[1])
                if near_area >= area * 0.65:
                    return near_x
        return x


def pair(faces):
    """Top and bottom person for the stacked layout."""
    return (min((x for x, _ in faces if x < 0.60), default=None),
            max((x for x, _ in faces if x > 0.40), default=None))


def _smooth_shot(looks, start, end, fps, rest):
    """Crop centre for every frame of one shot. ``looks`` are (frame, x or None)."""
    seen = [(frame, x) for frame, x in looks if x is not None]
    if not seen:
        return np.full(end - start, rest)
    frames = np.array([frame for frame, _ in seen], dtype=float)
    xs = np.array([x for _, x in seen])
    # A median over five looks drops single wrong or missed faces.
    padded = np.pad(xs, 2, mode='reflect', reflect_type='odd')
    xs = np.median(np.lib.stride_tricks.sliding_window_view(padded, 5), axis=1)

    # Nobody there for a while: go to the resting place, and be back when the next face appears.
    lost, half = LOST_SECONDS * fps, LOST_SECONDS * fps / 2
    points = []
    if frames[0] - start > lost:
        points += [(start, rest), (frames[0] - half, rest)]
    for i, (frame, x) in enumerate(zip(frames, xs)):
        points.append((frame, x))
        following = frames[i + 1] if i + 1 < len(frames) else None
        if following is not None and following - frame > lost * 2:
            points += [(frame + half, x), (frame + lost, rest), (following - half, rest)]
        elif following is None and end - frame > lost:
            points += [(frame + half, x), (frame + lost, rest)]
    path = np.interp(np.arange(start, end), [p[0] for p in points], [p[1] for p in points])

    # Hold still for small movements, then ease without lagging behind the person.
    held = path[0]
    for i, x in enumerate(path):
        held = min(max(held, x - DEAD_ZONE), x + DEAD_ZONE)
        path[i] = held
    sigma = max(1.0, EASE_SECONDS * fps)
    reach = int(sigma * 3)
    kernel = np.exp(-0.5 * (np.arange(-reach, reach + 1) / sigma) ** 2)
    return np.convolve(np.pad(path, reach, mode='reflect', reflect_type='odd'), kernel / kernel.sum(), mode='valid')


def smooth_path(looks, cuts, frame_count, fps, rest=0.5):
    """Crop centre for every frame. The crop jumps at a cut and never slides across it."""
    edges = [0, *cuts, frame_count]
    return np.concatenate([
        _smooth_shot([look for look in looks if start <= look[0] < end], start, end, fps, rest)
        for start, end in zip(edges, edges[1:]) if end > start])


def _probe(path):
    capture = cv2.VideoCapture(path)
    try:
        width, height = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH)), int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps, frames = capture.get(cv2.CAP_PROP_FPS), capture.get(cv2.CAP_PROP_FRAME_COUNT)
    finally:
        capture.release()
    if width <= 0 or height <= 0:  # OpenCV 5 says -1 where OpenCV 4 said 0
        raise ValueError('The video could not be read.')
    seconds = frames / fps if fps > 0 else 0
    return width, height, fps if 1 <= fps <= 120 else 30.0, seconds


def small_frames(path, fps, width, height, begin=0, seconds=None):
    """Every frame at a steady rate and a small size, as BGR arrays."""
    part = [*(['-ss', f'{begin:.4f}'] if begin else []), *(['-t', f'{seconds:.4f}'] if seconds else [])]
    command = [imageio_ffmpeg.get_ffmpeg_exe(), '-v', 'error', *part, '-i', path, '-map', '0:v:0',
               '-vf', f'fps={fps}:start_time=0,scale={width}:{height}:flags=fast_bilinear',
               '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-']
    size = width * height * 3
    with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, bufsize=size) as process:
        try:
            while len(data := process.stdout.read(size)) == size:
                yield np.frombuffer(data, dtype=np.uint8).reshape(height, width, 3)
        finally:
            if process.poll() is None:
                process.kill()


def _scan(path, mode, target_x, probe, report):
    """Return the looks of each followed person, the cuts and the number of frames."""
    width, height, fps, seconds = probe
    scan_w = min(SCAN_WIDTH, width) // 2 * 2
    scan_h = max(2, round(height * scan_w / width / 2) * 2)
    find = FaceFinder(scan_w, scan_h)
    choose = Follower(mode, target_x)
    every = max(1, round(fps / LOOKS_PER_SECOND))
    tracks = ([], []) if mode == 'split_screen' else ([],)
    cuts, is_cut, count = [], CutFinder(), 0
    for frame in small_frames(path, fps, scan_w, scan_h):
        check_cancelled()
        cut = is_cut(frame)
        if cut:
            cuts.append(count)
            choose.new_shot()
        if cut or count % every == 0:
            faces = find(frame)
            for track, x in zip(tracks, pair(faces) if mode == 'split_screen' else (choose(faces),)):
                track.append((count, x))
        count += 1
        if seconds and count % max(1, int(fps * 2)) == 0:
            report(min(99, int(count / fps / seconds * 100)))
    if not count:
        raise ValueError('The video has no readable frames.')
    return tracks, cuts, count


def _write_moves(file, target, path, video_width, crop_width, fps):
    """Write the crop position as timed FFmpeg commands. Returns the first position."""
    left = np.clip(np.rint(path * video_width - crop_width / 2), 0, video_width - crop_width).astype(int)
    changed = np.flatnonzero(np.diff(left)) + 1
    # Half a frame early, so rounding never makes a move one frame late.
    lines = [f'{(i - 0.5) / fps:.5f} {target} x {left[i]};' for i in changed]
    Path(file).write_text('\n'.join(lines) or f'0 {target} x {left[0]};', encoding='ascii')
    return left[0]


def plan(path, work_dir, name, mode='largest', target_x=None, report=lambda percent: None):
    """Return the crop as an FFmpeg filter, or None when the video is not wider than tall.

    The filter names its command files without a folder: run FFmpeg with ``work_dir`` as its cwd.
    """
    probe = width, height, fps, _ = _probe(path)
    if width <= height:
        return None
    out_w, out_h = int(height * 9 / 16) // 2 * 2, height // 2 * 2
    tracks, cuts, count = _scan(path, mode, target_x, probe, report)

    def follow(track, target, crop_w, crop_h, rest, y=0):
        file = f'{name}_{target.partition("@")[2]}.txt'
        x = _write_moves(Path(work_dir) / file, target, smooth_path(track, cuts, count, fps, rest), width, crop_w, fps)
        return f'sendcmd=f={file},{target}={crop_w}:{crop_h}:{x}:{y}:exact=1'

    if mode != 'split_screen':
        return follow(tracks[0], 'crop@follow', out_w, out_h, 0.5)

    top_h = out_h // 4 * 2
    crop_w, crop_h = out_w, top_h
    scale = min(width / crop_w, out_h / crop_h)
    crop_w, crop_h = int(crop_w * scale) // 2 * 2, int(crop_h * scale) // 2 * 2
    y = (height - crop_h) // 2
    top = follow(tracks[0], 'crop@top', crop_w, crop_h, 1 / 3, y)
    bottom = follow(tracks[1], 'crop@bottom', crop_w, crop_h, 2 / 3, y)
    return (f'split[{name}a][{name}b];[{name}a]{top},scale={out_w}:{top_h},setsar=1[{name}c];'
            f'[{name}b]{bottom},scale={out_w}:{out_h - top_h},setsar=1[{name}d];'
            f'[{name}c][{name}d]vstack,drawbox=0:{top_h - 2}:{out_w}:4:color=0x2a2323:t=fill')
