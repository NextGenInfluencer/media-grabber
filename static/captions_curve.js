/* "Speed curve" for a clip in Captions Studio: fast, slow and fast again inside one clip. The curve is drawn here, and the app then makes
   the clip once as a file of its own (clip_copies.py), which plays at its normal speed. What a curve is, and the sums, are in
   speed_curve.py: two to five points, [place, speed], with a straight line between them on a graph that doubles in even steps. */
const CaptionCurve = (() => {
    'use strict';
    const SLOWEST = 0.1, FASTEST = 8, MOST_POINTS = 5, NEAR = 0.02, FLAT = [[0, 1], [1, 1]];
    const PRESETS = {
        normal: FLAT,
        middle_slow: [[0, 3], [0.4, 0.5], [0.6, 0.5], [1, 3]],
        middle_fast: [[0, 0.5], [0.4, 3], [0.6, 3], [1, 0.5]],
        up: [[0, 0.6], [1, 3]], down: [[0, 3], [1, 0.5]],
        flash_in: [[0, 6], [0.3, 1], [1, 1]], flash_out: [[0, 1], [0.7, 1], [1, 6]],
    };
    const within = (value, low, high) => Math.max(low, Math.min(high, value)), round = (value, by = 1e4) => Math.round(value * by) / by;

    function parts(points, long) {
        return points.slice(1).map(([then, after], at) => {
            const [place, speed] = points[at], length = (then - place) * long, growth = Math.log(after / speed), even = Math.abs(growth) < 1e-6;
            return {begin: place * long, length, speed, growth, even, took: even ? length / speed : length / growth * (1 / speed - 1 / after)};
        });
    }
    /** How many seconds `long` seconds of a clip take along the curve. */
    const takes = (points, long) => parts(points, long).reduce((sum, part) => sum + part.took, 0);
    /** Which second of the stretch plays at a time. */
    function plays(points, long, time) {
        let since = 0;
        const all = parts(points, long);
        for (const [at, part] of all.entries()) {
            if (time > since + part.took && at < all.length - 1) { since += part.took; continue; }
            const passed = within(time - since, 0, part.took);
            const way = part.even ? passed * part.speed : -part.length / part.growth * Math.log(Math.max(1e-12, 1 - passed * part.speed * part.growth / part.length));
            return part.begin + Math.min(way, part.length);
        }
        return 0;
    }
    /** How fast the clip runs at a place, from 0 to 1. */
    function speedAt(points, place) {
        const at = Math.max(1, points.findIndex(point => point[0] >= place)), [[from, slow], [to, fast]] = [points[at - 1], points[at]];
        return slow * (fast / slow) ** within((place - from) / (to - from), 0, 1);
    }
    /** The part of a curve between two places, as a curve of its own: for a clip that was trimmed or split after it got one. */
    function cut(points, from, to) {
        const inner = points.filter(([place]) => place > from + NEAR && place < to - NEAR);
        return [[from, speedAt(points, from)], ...inner, [to, speedAt(points, to)]].map(([place, speed]) => [round((place - from) / (to - from)), round(speed)]);
    }
    /** The same curve with one point somewhere else. The ends stay at the ends, and no point passes another. */
    function moved(points, index, place, speed) {
        const last = points.length - 1, low = index ? points[index - 1][0] + NEAR : 0, high = index < last ? points[index + 1][0] - NEAR : 1;
        return points.map((point, at) => at === index ? [!index ? 0 : index === last ? 1 : round(within(place, low, high)), round(within(speed, SLOWEST, FASTEST))] : [...point]);
    }
    /** Where a speed stands on the graph, from 0 (slowest) to 1 (fastest), and back. */
    const heightOf = speed => Math.log(speed / SLOWEST) / Math.log(FASTEST / SLOWEST), speedOf = height => SLOWEST * (FASTEST / SLOWEST) ** height;

    function mount(host) {
        const $ = id => document.getElementById(id), canvas = $('curveGraph');
        let points = FLAT, shownFor = '', asked = 0, held = -1;
        const nice = speed => `${speed < 1 ? speed.toFixed(2).replace(/0$/, '') : Number(speed.toFixed(1))}×`;

        function show() {
            const clip = host.clip();
            if (!clip) return;
            if (clip.id !== shownFor) {
                shownFor = clip.id;
                points = clip.points || FLAT;
                $('curveSmooth').checked = Boolean(clip.smooth);
            }
            refresh();
        }

        function refresh() {
            const clip = host.clip(), off = host.busy() || Boolean(clip?.linked);
            if (!clip) return;
            const same = JSON.stringify(points) === JSON.stringify(clip.points || FLAT) && $('curveSmooth').checked === Boolean(clip.smooth), long = takes(points, clip.source), slow = points.some(point => point[1] < 0.95);
            for (const node of [$('curveSmooth'), ...document.querySelectorAll('[data-speed-curve]')]) node.disabled = off;
            $('curveSmooth').disabled = off || !slow && !$('curveSmooth').checked;
            canvas.classList.toggle('off', off);
            $('curveApply').disabled = off || same || long > 600;
            for (const button of document.querySelectorAll('[data-speed-curve]')) {
                const on = JSON.stringify(PRESETS[button.dataset.speedCurve]) === JSON.stringify(points);
                button.classList.toggle('active', on); button.setAttribute('aria-pressed', String(on));
            }
            $('curveLength').textContent = long > 600 ? T('With this curve the clip would be longer than 10 minutes. Make it faster, or split the clip first.')
                : T('{before} seconds become {after} seconds.', {before: clip.source.toFixed(1), after: long.toFixed(1)});
            $('curveNote').textContent = clip.linked ? T('This clip carries the sound of your video. A speed curve would bend your words and the captions, so it only works on clips over a song.') : '';
            draw();
            const number = ++asked;
            if (off || same || long > 600) return;
            if (!$('curveSmooth').checked || !slow) { $('curveNote').textContent = T('Apply makes the clip once. A short clip takes a few seconds.'); return; }
            host.api('curve', {asset: clip.asset, second: clip.second, length: clip.length, points, smooth: true}).then(answer => { if (number === asked) $('curveNote').textContent = CaptionBetter.about(answer.seconds); }).catch(() => {});
        }

        function draw() {
            const paint = canvas.getContext?.('2d');
            if (!paint) return;
            const wide = canvas.width, high = canvas.height, edge = 14, across = place => edge + place * (wide - edge * 2), down = speed => high - edge - heightOf(speed) * (high - edge * 2);
            paint.clearRect(0, 0, wide, high);
            paint.font = '600 20px "Segoe UI", system-ui, sans-serif'; paint.lineWidth = 1;
            for (const speed of [0.1, 0.25, 0.5, 1, 2, 4, 8]) {
                paint.strokeStyle = speed === 1 ? '#ffffff66' : '#ffffff1c';
                paint.beginPath(); paint.moveTo(edge, down(speed)); paint.lineTo(wide - edge, down(speed)); paint.stroke();
                if ([0.25, 1, 4].includes(speed)) { paint.fillStyle = '#b4b6bc'; paint.fillText(nice(speed), edge + 4, down(speed) - 6); }
            }
            const colour = host.clip()?.linked ? '#8a8c92' : '#ff5a45';
            paint.strokeStyle = colour; paint.lineWidth = 4; paint.beginPath();
            for (const [place, speed] of points) paint.lineTo(across(place), down(speed));
            paint.stroke();
            for (const [at, [place, speed]] of points.entries()) {
                paint.fillStyle = colour; paint.beginPath(); paint.arc(across(place), down(speed), 10, 0, 7); paint.fill();
                if (at !== held) continue;
                paint.fillStyle = '#f3f3f1'; paint.textAlign = place > 0.8 ? 'right' : 'left';
                paint.fillText(nice(speed), across(place) + (place > 0.8 ? -16 : 16), down(speed) + (heightOf(speed) > 0.9 ? 24 : -14)); paint.textAlign = 'left';
            }
        }

        const placeOf = event => {
            const seen = canvas.getBoundingClientRect(), x = (event.clientX - seen.left) / seen.width * canvas.width, y = (event.clientY - seen.top) / seen.height * canvas.height;
            return [within((x - 14) / (canvas.width - 28), 0, 1), within((canvas.height - 14 - y) / (canvas.height - 28), 0, 1)];
        };
        const nearest = ([x, y]) => {
            const off = points.map(([place, speed]) => Math.hypot((place - x) * canvas.width, (heightOf(speed) - y) * canvas.height)), best = Math.min(...off);
            return best < 32 ? off.indexOf(best) : -1;
        };
        canvas.onpointerdown = event => {
            if (host.busy() || event.button || !host.clip() || host.clip().linked) return;
            const at = placeOf(event);
            let index = nearest(at);
            if (index < 0) {
                if (points.length >= MOST_POINTS || points.some(([place]) => Math.abs(place - at[0]) < NEAR)) return;
                index = points.findIndex(([place]) => place > at[0]);
                points = [...points.slice(0, index), [round(at[0]), round(speedOf(at[1]))], ...points.slice(index)];
            }
            canvas.setPointerCapture?.(event.pointerId);
            held = index;
            canvas.onpointermove = now => {
                const [place, height] = placeOf(now), even = Math.abs(heightOf(1) - height) < 0.025;  // it comes to rest on the normal speed
                points = moved(points, index, place, even ? 1 : speedOf(height));
                refresh();
            };
            canvas.onpointerup = canvas.onpointercancel = () => { canvas.onpointermove = canvas.onpointerup = canvas.onpointercancel = null; held = -1; refresh(); };
            refresh();
        };
        canvas.ondblclick = event => {
            const index = nearest(placeOf(event));
            if (index > 0 && index < points.length - 1 && !host.busy()) { points = points.filter((_, at) => at !== index); refresh(); }
        };
        for (const button of document.querySelectorAll('[data-speed-curve]')) button.onclick = () => { points = PRESETS[button.dataset.speedCurve]; refresh(); };
        $('curveSmooth').onchange = refresh;
        $('curveApply').onclick = () => {
            const clip = host.clip();
            if (!clip || clip.linked || host.busy()) return;
            shownFor = '';  // the clip that comes of it is another one
            host.make(clip, {points: points.map(point => [...point]), smooth: $('curveSmooth').checked && points.some(point => point[1] < 0.95), takes: takes(points, clip.source)});
        };
        return {show};
    }

    return {mount, takes, plays, speedAt, cut, moved, heightOf, speedOf, PRESETS};
})();
if (typeof module !== 'undefined' && module.exports) module.exports = CaptionCurve;
