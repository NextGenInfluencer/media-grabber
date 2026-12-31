"""Captions Studio routes for layers that follow a face or a point: which faces there are, following one, and corrections.

What is followed is the finished picture of the main video, as the export shows it: cuts, speeds and the shape of the frame are in
it already. A track is a file of its own (``track_<id>.json``) and never changes; a correction makes a new one, so undo works.
"""
from contextlib import closing
import json
import subprocess
import time
import uuid

import imageio_ffmpeg
import numpy as np
from flask import jsonify, request

import caption_layers
import composition_render
import creator_composition as model
import face_track
import follow_clips
import job_process as process

RATE = 30
LONGEST = 1200  # seconds


def small_size(project):
    """The size of the pictures that are looked at."""
    scale = face_track.LONG_SIDE / max(project['width'], project['height'])
    return tuple(max(2, round(project[side] * scale / 2) * 2) for side in ('width', 'height'))


def pictures(project, folder, begin, end, size, plain=None):
    """The main video without captions and layers, picture by picture, as it is seen between two seconds. ``plain`` as in ``check_args``."""
    width, height = size
    if project.get('composition') and project.get('studio'):
        inputs, graph, _ = composition_render.check_args(project['studio'], folder, project['studio']['assets']['audio']['file'], (begin, end), fps=RATE, output_size=size, plain=plain)
        args = [*inputs.args, '-filter_complex', graph.replace('[out]', '[drawn]') + f';[drawn]setpts=PTS-STARTPTS,scale={width}:{height}[out]', '-map', '[out]']
    else:
        args = ['-ss', f'{begin:.3f}', '-i', project['source'], '-vf', f'fps={RATE}:start_time=0,scale={width}:{height}', '-an']
    # The rate is said once more: after ``setpts`` FFmpeg no longer knows it, and would leave out every sixth picture.
    command = [imageio_ffmpeg.get_ffmpeg_exe(), '-nostdin', '-v', 'error', *args, '-r', str(RATE), '-frames:v', str(max(1, round((end - begin) * RATE))), '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-']
    long = width * height * 3
    with process.Popen(command, cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=long) as program:
        try:
            while len(data := program.stdout.read(long)) == long:
                yield np.frombuffer(data, np.uint8).reshape(height, width, 3)
        finally:
            if program.poll() is None:
                program.kill()


def track_of(project, folder, begin, end, size, picks, report=None):
    """Follow something through the main video. Where one clip changes into the next both are looked at by themselves, so it is not lost there."""
    count = max(1, round((end - begin) * RATE))
    if not (project.get('composition') and project.get('studio')):
        return face_track.find(pictures(project, folder, begin, end, size), size, RATE, picks, count, report)
    video = follow_clips.Pictures(project['studio']['settings'], project['studio']['assets'], folder)
    looked, cuts, late = follow_clips.order(video, begin, count)

    def frames():
        with closing(pictures(project, folder, begin, end, size, 0)) as staying, closing(pictures(project, folder, begin, end, size, late)) as leaving:
            number, last = -1, None
            for at, goes in looked:
                if not goes:
                    last = next(staying, last)
                    if last is None:
                        return
                    yield last
                    continue
                while number < at:
                    left, number = next(leaving, None), number + 1
                left = last if left is None else left
                if left is None:
                    return
                yield left
    places = {}
    for place, (at, goes) in enumerate(looked):
        places.setdefault(at, {})[goes] = place
    half = {at: (first + last) / 2 for _, _, first, last in video.changes() for at in places if first - 0.05 <= begin + at / RATE <= last + 0.05}
    known = []
    for second, x, y in picks:
        at = min(count - 1, max(0, round(second * RATE)))
        here = places[at]  # during a change the clip that is seen more
        goes = True in here and (False not in here or begin + at / RATE < half.get(at, 0))
        known.append((here[goes] / RATE, x, y))
    track = face_track.find(frames(), size, RATE, known, len(looked), report, cuts)
    return follow_clips.laid_together(track, looked, begin, count, video)


def keep(track, folder):
    name = f'track_{uuid.uuid4().hex[:12]}.json'
    (folder / name).write_text(json.dumps(track, separators=(',', ':')), encoding='utf-8')
    return name


def forget_unused(project, folder, older_than):
    """Delete the tracks that nothing in the project names any more. Undo can still ask for a newer one."""
    named = json.dumps(project)
    for path in folder.glob('track_*.json'):
        if path.name not in named and path.stat().st_mtime < older_than:
            path.unlink(missing_ok=True)


def register_follow_routes(bp, studio):
    lock, folder, read, launch = studio.lock, studio.folder, studio.read, studio.launch

    def project_for(pid, sent):
        project = read(pid)
        if not project.get('duration') or not project.get('width'):
            raise ValueError('Finish preparing the project first.')
        return project, model.finite(sent.get('time', 0), 0, project['duration'])

    @bp.post('/api/captions/<pid>/layers/faces')
    def faces_here(pid):
        """The faces in the picture at a time, as the middle and the size of each in % of the frame."""
        with lock:
            project, at = project_for(pid, request.get_json(silent=True) or {})
        size = small_size(project)
        begin = min(at, max(0.0, project['duration'] - 0.1))
        picture = next(pictures(project, folder(pid), begin, begin + 0.1, size), None)
        found = [] if picture is None else face_track.Finder(*size)(picture)
        return jsonify(faces=[dict(x=round(face.x / size[0] * 100, 2), y=round(face.y / size[1] * 100, 2), size=round(face.size / size[0] * 100, 2))
                              for face in found if face.score >= 0.5])

    @bp.post('/api/captions/<pid>/layers/follow')
    def follow(pid):
        """Follow what is at a point of the picture, over the time of a layer. The page puts the answer, ``followed``, on the layer."""
        sent = request.get_json(silent=True) or {}
        with lock:
            project, _ = project_for(pid, sent)
            if project['state'] == 'busy' or sent.get('revision') != project['revision']:
                return jsonify(error='Project changed or is processing. Reload it.'), 409
            begin = model.finite(sent.get('start', 0), 0, project['duration'])
            end = min(project['duration'], begin + model.finite(sent.get('duration'), caption_layers.MIN_SECONDS, LONGEST))
            picks = sent.get('picks')
            if not isinstance(picks, list) or not 0 < len(picks) <= 60 or not all(isinstance(pick, list) and len(pick) == 3 for pick in picks):
                raise ValueError('Move the red line to a moment at which this layer is on the video.')
            begin = round(round(begin * RATE) / RATE, 4)
            # Each is a second of the video and a place in % of the frame.
            picks = [(model.finite(at, 0, 7200) - begin, model.finite(x, 0, 100) / 100, model.finite(y, 0, 100) / 100) for at, x, y in picks]
            picks = [pick for pick in picks if -0.05 <= pick[0] <= end - begin + 0.05]
            if not picks:
                raise ValueError('Move the red line to a moment at which this layer is on the video.')

            def work(d, f):
                report = studio.progress_reporter(d, 'Following it through the video…', 1)
                track, since = track_of(d, f, begin, end, small_size(d), picks, report), begin
                if d.get('studio') and (video := follow_clips.Pictures(d['studio']['settings'], d['studio']['assets'], f)).stacked:
                    # With one person above the other the same face can be in both halves. Laid out anew, the track has both places.
                    track, since = follow_clips.moved(track, begin, [], video, video)[0], 0.0
                d['followed'] = dict(token=str(sent.get('token'))[:40], track=keep(track, f), since=since, kind=track['kind'])
                d['_completion_notice'] = 'It is followed now.'
                forget_unused(d, f, time.time() - 86400)
            return launch(project, 'Following it through the video…', work)

    @bp.post('/api/captions/<pid>/layers/follow-check')
    def follow_check(pid):
        """Somebody looked at a followed place: it was right, or they put it right. Answers with the track that holds that."""
        sent = request.get_json(silent=True) or {}
        name = str(sent.get('track'))
        if not caption_layers.TRACK.fullmatch(name) or not (folder(pid) / name).is_file():
            raise ValueError('What this layer follows is no longer there. Follow it again.')
        track = json.loads((folder(pid) / name).read_text(encoding='utf-8'))
        place = sent.get('place')
        if place is not None:
            place = {key: model.finite(place.get(key), low, high) for key, low, high in (('x', -50, 150), ('y', -50, 150), ('size', 0.1, 400))}
        track = face_track.corrected(track, model.finite(sent.get('second', 0), 0, 7200), place)
        return jsonify(track=keep(track, folder(pid)), unsure=len(track['unsure'])), 201
