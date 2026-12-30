/* Drawing on the picture in Captions Studio. The board lies over the preview and is as large as the exported frame, so what
   is drawn is kept pixel by pixel. A finished drawing becomes a layer like any other picture. */
const CaptionDrawing = (() => {
    'use strict';
    const SMALLEST_SIDE = 1920, LARGEST_SIDE = 3840;  // of the board's longer side, in pixels
    const PENS = {
        pen: {wide: 1, solid: 1},
        marker: {wide: 2.6, solid: 0.45},
        arrow: {wide: 1, solid: 1},
        eraser: {wide: 2, solid: 1},
    };

    /** The board's size in pixels, for a frame of this size. */
    function boardSize(width, height) {
        const long = Math.max(width, height), scale = Math.min(LARGEST_SIDE, Math.max(SMALLEST_SIDE, long)) / long;
        return {width: Math.round(width * scale), height: Math.round(height * scale)};
    }

    /** Draw one stroke. Its points are shares of the board, and its size is in thousandths of the board's shorter side. */
    function paint(ink, stroke, width, height) {
        const pen = PENS[stroke.pen], wide = stroke.size / 1000 * Math.min(width, height) * pen.wide;
        const points = stroke.points.map(([x, y]) => [x * width, y * height]), [first] = points, last = points[points.length - 1];
        ink.save();
        ink.globalCompositeOperation = stroke.pen === 'eraser' ? 'destination-out' : 'source-over';
        ink.globalAlpha = pen.solid;
        ink.strokeStyle = ink.fillStyle = stroke.colour;
        ink.lineWidth = wide;
        ink.lineCap = ink.lineJoin = 'round';
        ink.beginPath();
        if (stroke.pen === 'arrow') {
            const long = Math.hypot(last[0] - first[0], last[1] - first[1]), turn = Math.atan2(last[1] - first[1], last[0] - first[0]);
            if (long > wide) {
                const head = Math.min(long * 0.6, wide * 4.5);
                ink.moveTo(...first);
                ink.lineTo(...last);
                for (const side of [-1, 1]) {
                    ink.moveTo(...last);
                    ink.lineTo(last[0] - Math.cos(turn + side * 0.55) * head, last[1] - Math.sin(turn + side * 0.55) * head);
                }
            }
        } else if (points.length === 1) {
            ink.moveTo(...first);
            ink.lineTo(first[0] + 0.01, first[1]);  // a tap is a dot
        } else {
            // The line bends through the middle between every two points, so a quick hand leaves no corners.
            ink.moveTo(...first);
            for (let at = 1; at < points.length - 1; at += 1) {
                const [x, y] = points[at], [nextX, nextY] = points[at + 1];
                ink.quadraticCurveTo(x, y, (x + nextX) / 2, (y + nextY) / 2);
            }
            ink.lineTo(...last);
        }
        ink.stroke();
        ink.restore();
    }

    function mount(host) {
        const $ = id => document.getElementById(id), board = $('drawBoard');
        const kept = document.createElement('canvas');  // the strokes that are done, so that a new one does not draw them again
        let strokes = [], undone = [], now = null, pen = 'pen', owner = null, sending = false, queued = false;

        const active = () => !board.hidden;
        const fits = () => owner === host.project()?.id;

        function open() {
            const project = host.project();
            if (!project?.duration || active()) return;
            if (!fits()) { strokes = []; undone = []; }
            if (pen === 'eraser') pen = 'pen';  // a new drawing has nothing to take away
            owner = project.id;
            const size = boardSize(project.width, project.height);
            for (const canvas of [board, kept]) Object.assign(canvas, size);
            board.hidden = false;
            again();
        }

        /** Draw every finished stroke again, after one was taken back. */
        function again() {
            const ink = kept.getContext('2d');
            ink.clearRect(0, 0, kept.width, kept.height);
            for (const stroke of strokes) paint(ink, stroke, kept.width, kept.height);
            show();
        }

        function show() {
            const ink = board.getContext('2d');
            ink.clearRect(0, 0, board.width, board.height);
            ink.drawImage(kept, 0, 0);
            if (now) paint(ink, now, board.width, board.height);
            fill();
        }

        function fill() {
            for (const button of document.querySelectorAll('[data-pen]')) {
                button.classList.toggle('active', button.dataset.pen === pen);
                button.setAttribute('aria-pressed', String(button.dataset.pen === pen));
            }
            for (const button of document.querySelectorAll('[data-ink]')) button.classList.toggle('active', button.dataset.ink === $('drawColour').value);
            $('drawUndo').disabled = $('drawDone').disabled = $('drawClear').disabled = !strokes.length || sending;
        }

        const spot = event => {
            const box = board.getBoundingClientRect();
            return [(event.clientX - box.left) / box.width, (event.clientY - box.top) / box.height];
        };

        board.onpointerdown = event => {
            if (event.button || sending || host.busy() || now) return;
            event.preventDefault();
            event.stopPropagation();
            document.activeElement?.blur?.();
            try { board.setPointerCapture(event.pointerId); } catch { return; }  // it has already let go
            host.pause();
            now = {pen, colour: $('drawColour').value, size: Number($('drawSize').value), points: [spot(event)]};
            show();
        };
        board.onpointermove = event => {
            if (!now) return;
            const moves = event.getCoalescedEvents?.() || [];
            for (const move of moves.length ? moves : [event]) now.points.push(spot(move));
            if (now.pen === 'arrow') now.points = [now.points[0], now.points[now.points.length - 1]];
            if (!queued) { queued = true; requestAnimationFrame(() => { queued = false; if (active()) show(); }); }
        };
        board.onpointerup = () => {
            if (!now) return;
            const stroke = now;
            now = null;
            // An arrow without a length or an eraser on an empty board would be nothing to see, and nothing to undo.
            if (stroke.pen === 'eraser' ? strokes.length : stroke.pen !== 'arrow' || stroke.points.length > 1) {
                strokes.push(stroke);
                undone = [];
                paint(kept.getContext('2d'), stroke, kept.width, kept.height);
            }
            show();
        };
        board.onpointercancel = board.onlostpointercapture = () => { if (now) { now = null; show(); } };

        function undo(forward = false) {
            const from = forward ? undone : strokes, to = forward ? strokes : undone;
            if (!active() || now || sending || !from.length) return false;
            to.push(from.pop());
            again();
            return true;
        }

        /** Wipe the board. Redo brings the strokes back, one by one. */
        function clear() {
            undone = [...strokes].reverse();
            strokes = [];
            now = null;
            if (active()) again();
        }

        /** Put the drawing on the video as a layer. `quiet` leaves what is selected as it is. */
        async function finish(quiet = false) {
            now = null;
            if (sending || !strokes.length || !fits()) return;
            sending = true;
            fill();
            try {
                const file = await new Promise(done => kept.toBlob(done, 'image/png'));
                const place = await host.keep(file, quiet);
                if (place) { strokes = []; undone = []; }
            } finally {
                sending = false;
                if (active()) again();
            }
        }

        /** Another tool was chosen. What is drawn goes on the video, so that nothing is lost. */
        function close() {
            if (!active()) return;
            board.hidden = true;
            host.run(() => finish(true));
        }

        /** Another project was opened: the board belongs to that one now. */
        function projectChanged() {
            if (!active() || fits()) return;
            board.hidden = true;
            open();
        }

        for (const button of document.querySelectorAll('[data-pen]')) button.onclick = () => { pen = button.dataset.pen; fill(); };
        for (const button of document.querySelectorAll('[data-ink]')) button.onclick = () => { $('drawColour').value = button.dataset.ink; if (pen === 'eraser') pen = 'pen'; fill(); };
        $('drawColour').oninput = () => { if (pen === 'eraser') pen = 'pen'; fill(); };
        $('drawUndo').onclick = () => undo();
        $('drawClear').onclick = clear;
        $('drawDone').onclick = () => host.run(() => finish());

        return {open, close, finish, undo, active, projectChanged};
    }

    return {mount, paint, boardSize};
})();
if (typeof module !== 'undefined' && module.exports) module.exports = CaptionDrawing;
