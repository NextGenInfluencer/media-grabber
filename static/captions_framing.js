/* "Zoom and position" for a clip in Captions Studio: how large its picture is and which part of it is seen, and a glide to another
   framing at its end. The clip keeps it as `frame`: {size, x, y} and, when it moves, `to` with the same three, `ease` and, after the
   clip was split, `span`, the part of the way that it goes. creator_composition.py checks it, and the export does the same sums. */
const CaptionFraming = (() => {
    'use strict';
    const KEYS = ['size', 'x', 'y'], LARGEST = 4, STARTS = {size: 1, x: 50, y: 50};
    const within = (value, low, high) => Math.max(low, Math.min(high, value)), round = (value, by = 1e4) => Math.round(value * by) / by;
    const ends = frame => ({size: frame.size, x: frame.x, y: frame.y});

    /** The framing when `share` of the clip is over, as `framing` in creator_composition.py. */
    function at(frame, share) {
        if (!frame?.to) return frame ? ends(frame) : null;
        const [begin, end] = frame.span || [0, 1];
        let done = begin + (end - begin) * within(share, 0, 1);
        if (frame.ease === 'soft') done = done * done * (3 - 2 * done);
        return Object.fromEntries(KEYS.map(key => [key, frame[key] + (frame.to[key] - frame[key]) * done]));
    }

    /** The framings of both halves of a clip that is split when `share` of it is over. Together they look as the whole clip did. */
    function split(frame, share) {
        if (!frame?.to) return [frame, frame];
        const [begin, end] = frame.span || [0, 1], middle = round(begin + (end - begin) * within(share, 0, 1), 1e5);
        return [{...frame, span: [begin, middle]}, {...frame, span: [middle, end]}];
    }

    /** The two framings that a clip really begins and ends with, so that either can be changed by itself. */
    function settled(frame) {
        if (!frame?.span) return frame;
        const {span, ...rest} = frame, exact = part => Object.fromEntries(Object.entries(at(frame, part)).map(([key, value]) => [key, round(value)]));
        return {...rest, ...exact(0), to: exact(1)};
    }

    /** Where the picture stands after it was dragged by so many pixels. `own` is how large the clip's whole picture is, `box` the frame. */
    function dragged(frame, moved, own, box) {
        const place = (key, side) => {
            const spare = box[side] - own[side] * frame.size;
            return Math.abs(spare) < 1 ? frame[key] : round(within(frame[key] + moved[side] / spare * 100, 0, 100), 100);
        };
        return {...frame, x: place('x', 0), y: place('y', 1)};
    }

    /** The ready-made moves. They keep the place the clip has, except where the move is about the place. */
    const MOVES = {
        none: () => null,
        punch: ({x, y}) => ({size: 1.35, x, y}),
        push: ({x, y}) => ({size: 1, x, y, to: {size: 1.2, x, y}, ease: 'even'}),
        pull: ({x, y}) => ({size: 1.2, x, y, to: {size: 1, x, y}, ease: 'even'}),
        left: ({y}) => ({size: 1.25, x: 10, y, to: {size: 1.25, x: 90, y}, ease: 'soft'}),
        right: ({y}) => ({size: 1.25, x: 90, y, to: {size: 1.25, x: 10, y}, ease: 'soft'}),
    };

    function mount(host) {
        const $ = id => document.getElementById(id), boxes = {size: $('frame_size'), x: $('frame_x'), y: $('frame_y')};
        let end = false, draft = null, shownFor = '';

        const usual = () => ({...STARTS, ...host.place()});
        /** The framing that is being changed: the draft while something is dragged, and else the clip's own. */
        const whole = clip => draft || settled(clip.frame) || usual();
        const edited = frame => end && frame.to ? frame.to : ends(frame);

        function show() {
            const clip = host.clip();
            if (!clip) return;
            if (clip.id !== shownFor) { shownFor = clip.id; end = false; draft = null; }
            const frame = whole(clip), off = host.busy() || host.stacked();
            if (!frame.to) end = false;
            const now = edited(frame);
            boxes.size.value = String(Math.round(now.size * 100)); boxes.x.value = String(Math.round(now.x)); boxes.y.value = String(Math.round(now.y));
            $('frameSizeNow').textContent = Math.round(now.size * 100) + '%';
            for (const key of ['x', 'y']) { const number = boxes[key].nextElementSibling; if (number?.classList?.contains('rangeVal')) number.textContent = boxes[key].value; }
            $('frameMoves').checked = Boolean(frame.to);
            $('frameWay').hidden = !frame.to;
            $('frame_ease').value = frame.ease || 'even';
            for (const button of document.querySelectorAll('[data-frame-end]')) {
                const on = (button.dataset.frameEnd === 'end') === end;
                button.classList.toggle('active', on); button.setAttribute('aria-pressed', String(on)); button.disabled = off;
            }
            for (const node of [...Object.values(boxes), $('frameMoves'), $('frame_ease'), ...document.querySelectorAll('[data-frame-move]')]) node.disabled = off;
            $('frameNote').textContent = host.stacked() ? T('With two people one above the other, each has a place of their own already.')
                : host.follows() && now.size <= 1 ? T('The picture follows a face. Make it larger to move it as well.') : T('Drag the picture to move it.');
        }

        /** Show a framing at once, before the app has it: what is being changed stands still meanwhile. */
        function preview(clip, frame) { draft = frame; host.preview(clip.index, edited(frame)); show(); }

        function change(changes) {
            const clip = host.clip();
            if (!clip || host.busy() || host.stacked()) return null;
            const frame = whole(clip);
            return [clip, end && frame.to ? {...frame, to: {...frame.to, ...changes}} : {...frame, ...changes}];
        }
        function keep(clip, frame) {
            draft = null;
            const plain = frame && !frame.to && frame.size === 1 && frame.x === usual().x && frame.y === usual().y;
            host.change(clip.index, plain ? null : frame);
            show();
        }

        for (const [key, box] of Object.entries(boxes)) {
            const value = () => ({[key]: key === 'size' ? Number(box.value) / 100 : Number(box.value)});
            box.oninput = () => { const made = change(value()); if (made) { host.goTo(end); preview(...made); } };
            box.onchange = () => { const made = change(value()); if (made) keep(...made); };
        }
        $('frameMoves').onchange = () => {
            const clip = host.clip();
            if (!clip || host.busy()) return;
            const frame = whole(clip), moves = $('frameMoves').checked;
            // A clip that starts to move gets another framing for its end, so that there is something to see at once.
            keep(clip, moves ? {...ends(frame), to: {...ends(frame), size: round(Math.min(LARGEST, frame.size + 0.2))}, ease: 'even'} : ends(frame));
            end = moves; host.goTo(end); show();
        };
        $('frame_ease').onchange = () => { const clip = host.clip(); if (clip && !host.busy()) keep(clip, {...whole(clip), ease: $('frame_ease').value}); };
        for (const button of document.querySelectorAll('[data-frame-end]')) button.onclick = () => { end = button.dataset.frameEnd === 'end'; host.goTo(end); show(); };
        for (const button of document.querySelectorAll('[data-frame-move]')) {
            button.onclick = () => {
                const clip = host.clip();
                if (!clip || host.busy() || host.stacked()) return;
                const now = edited(whole(clip));
                end = false; draft = null;
                keep(clip, MOVES[button.dataset.frameMove](now));
                if (button.dataset.frameMove !== 'none') host.goTo(false);
            };
        }

        // The picture is dragged on the stage itself.
        $('stage').addEventListener('pointerdown', event => {
            if (!host.open() || event.button || ![$('stage'), $('video'), $('stageClips')].includes(event.target)) return;
            const clip = host.clip(), started = change({}), own = host.size();
            if (!clip || !started || !own) return;
            event.preventDefault();
            host.goTo(end && Boolean(whole(clip).to), true);
            const rect = $('stage').getBoundingClientRect(), from = edited(started[1]), stage = $('stage'), scale = own.frame[0] / rect.width;
            let made = null;
            stage.setPointerCapture?.(event.pointerId);
            const finish = cancelled => {
                stage.onpointermove = stage.onpointerup = stage.onpointercancel = null;
                stage.classList.remove('framing');
                if (made && !cancelled) { keep(...made); return; }
                draft = null; host.preview(clip.index, undefined); show();
            };
            stage.onpointermove = moving => {
                const moved = [(moving.clientX - event.clientX) * scale, (moving.clientY - event.clientY) * scale];
                if (!made && Math.hypot(...moved) < 3 * scale) return;
                const {x, y} = dragged(from, moved, own.picture, own.frame);
                made = change({x, y});
                if (!made) { finish(true); return; }
                stage.classList.add('framing');
                preview(...made);
            };
            stage.onpointerup = () => finish(false);
            stage.onpointercancel = () => finish(true);
        });
        return {show};
    }

    return {mount, at, split, settled, dragged, MOVES};
})();
if (typeof module !== 'undefined' && module.exports) module.exports = CaptionFraming;
