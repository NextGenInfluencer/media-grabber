/* The Colour and Filters panels of Captions Studio. What is chosen is kept as text in the hidden box `comp_grade`
   (captions_colour.js says how); the page saves it like every other setting of the video. */
const CaptionColourPanel = (() => {
    'use strict';
    const SAVED = 'captionColours';
    const Colour = CaptionColour;

    function mount(host) {
        const $ = id => document.getElementById(id), box = $('comp_grade');
        let part = 'all', band = 0;
        const grade = () => Colour.parse(box.value);

        /** Take over changed settings: shown at once, and saved as one step when `done`. */
        function change(next, done) {
            const text = Colour.textOf(next);
            if (done) { if (box.dataset.before !== undefined) box.value = box.dataset.before; delete box.dataset.before; } else if (box.dataset.before === undefined) box.dataset.before = box.value;
            const moved = text !== box.value;
            box.value = text;
            draw();
            if (done && moved) box.dispatchEvent(new Event('change'));
        }

        /** Set every colour at once, brightness, contrast and strength too, as one step. */
        function setAll(next, simple = null) {
            host.setSimple(simple);
            box.value = Colour.textOf(next);
            draw();
            box.dispatchEvent(new Event('change'));
        }

        // ─── Sliders ───
        for (const key of Colour.SLIDERS) {
            const input = $('grade_' + key), use = done => change({ ...grade(), [key]: Number(input.value) }, done);
            input.oninput = () => use(false); input.onchange = () => use(true);
            input.ondblclick = () => { input.value = '0'; use(true); };
        }

        // ─── One colour at a time ───
        const hsl = () => grade().hsl || Colour.BANDS.map(() => [0, 0, 0]);
        const dots = Colour.BANDS.map((hue, index) => {
            const dot = document.createElement('button');
            dot.type = 'button'; dot.className = 'hueDot'; dot.style.setProperty('--hue', String(hue));
            dot.setAttribute('aria-label', T('Colour {number}', { number: index + 1 }));
            dot.onclick = () => { band = index; draw(); };
            return dot;
        });
        $('hslDots').replaceChildren(...dots);
        ['hsl_hue', 'hsl_strength', 'hsl_light'].forEach((id, index) => {
            const use = done => { const next = hsl().map(values => [...values]); next[band][index] = Number($(id).value); change({ ...grade(), hsl: next }, done); };
            $(id).oninput = () => use(false); $(id).onchange = () => use(true);
            $(id).ondblclick = () => { $(id).value = '0'; use(true); };
        });

        // ─── The curve ───
        const canvas = $('gradeCurve'), points = () => (grade().curves?.[part] || [[0, 0], [255, 255]]).map(point => [...point]);
        const setPoints = (next, done) => change({ ...grade(), curves: { ...grade().curves, [part]: next } }, done);
        for (const button of document.querySelectorAll('[data-curve]')) button.onclick = () => { part = button.dataset.curve; draw(); };
        const placeOf = event => { const seen = canvas.getBoundingClientRect(); return [(event.clientX - seen.left) / seen.width * 255, 255 - (event.clientY - seen.top) / seen.height * 255].map(value => Math.round(Math.max(0, Math.min(255, value)))); };
        const nearest = ([x, y], among) => among.findIndex(point => Math.hypot(point[0] - x, point[1] - y) < 16);
        canvas.onpointerdown = event => {
            if (host.busy()) return;
            const at = placeOf(event), now = points();
            let index = nearest(at, now);
            if (index < 0) {
                if (now.length >= 8 || now.some(point => Math.abs(point[0] - at[0]) < 8)) return;
                now.push(at); now.sort((one, other) => one[0] - other[0]); index = now.indexOf(at);
            }
            canvas.setPointerCapture(event.pointerId);
            const move = moved => {
                const [x, y] = placeOf(moved), low = index ? now[index - 1][0] + 4 : 0, high = index < now.length - 1 ? now[index + 1][0] - 4 : 255;
                now[index] = [Math.max(low, Math.min(high, x)), y];
                setPoints(now.map(point => [...point]), false);
            };
            canvas.onpointermove = move;
            canvas.onpointerup = canvas.onpointercancel = () => { canvas.onpointermove = canvas.onpointerup = canvas.onpointercancel = null; setPoints(now, true); };
            move(event);
        };
        canvas.ondblclick = event => {
            const now = points(), index = nearest(placeOf(event), now);
            if (index > 0 && index < now.length - 1) setPoints(now.filter((_, number) => number !== index), true);
        };
        $('curveReset').onclick = () => setPoints([[0, 0], [255, 255]], true);
        function drawCurve() {
            const paint = canvas.getContext('2d'), wide = canvas.width, line = Colour.curve(points()), colour = { all: '#f3f3f1', red: '#ff6b5e', green: '#6fd08a', blue: '#6aa8ff' }[part];
            paint.clearRect(0, 0, wide, wide);
            paint.strokeStyle = '#ffffff1c'; paint.lineWidth = 1;
            for (const at of [0.25, 0.5, 0.75]) { paint.beginPath(); paint.moveTo(at * wide, 0); paint.lineTo(at * wide, wide); paint.moveTo(0, at * wide); paint.lineTo(wide, at * wide); paint.stroke(); }
            paint.strokeStyle = colour; paint.lineWidth = 3; paint.beginPath();
            for (let x = 0; x <= wide; x += 2) paint.lineTo(x, wide - Math.max(0, Math.min(1, line(x / wide))) * wide);
            paint.stroke();
            paint.fillStyle = colour;
            for (const [x, y] of points()) { paint.beginPath(); paint.arc(x / 255 * wide, wide - y / 255 * wide, 7, 0, 7); paint.fill(); }
        }

        // ─── Colour wheels ───
        const TURNS = [0, 2 * Math.PI / 3, 4 * Math.PI / 3];
        for (const wheel of document.querySelectorAll('[data-wheel]')) {
            const name = wheel.dataset.wheel, use = (event, done) => {
                const seen = wheel.getBoundingClientRect(), x = (event.clientX - seen.left) / seen.width * 2 - 1, y = (event.clientY - seen.top) / seen.height * 2 - 1;
                const far = Math.min(1, Math.hypot(x, y)), angle = Math.atan2(y, x), values = far < 0.08 ? [0, 0, 0] : TURNS.map(turn => Math.round(far * Math.cos(angle - turn) * 100));
                change({ ...grade(), wheels: { ...grade().wheels, [name]: values } }, done);
            };
            wheel.onpointerdown = event => {
                if (host.busy()) return;
                wheel.setPointerCapture(event.pointerId); use(event, false);
                wheel.onpointermove = moved => use(moved, false);
                wheel.onpointerup = wheel.onpointercancel = ended => { wheel.onpointermove = wheel.onpointerup = wheel.onpointercancel = null; use(ended, true); };
            };
            wheel.ondblclick = () => change({ ...grade(), wheels: { ...grade().wheels, [name]: [0, 0, 0] } }, true);
        }
        function drawWheels() {
            for (const wheel of document.querySelectorAll('[data-wheel]')) {
                const values = grade().wheels?.[wheel.dataset.wheel] || [0, 0, 0], sum = way => values.reduce((total, value, index) => total + value / 100 * way(TURNS[index]), 0) * 2 / 3;
                Object.assign(wheel.firstElementChild.style, { left: `${50 + sum(Math.cos) * 50}%`, top: `${50 + sum(Math.sin) * 50}%` });
            }
        }

        // ─── What fits the picture ───
        /** The colours of a picture or a video file, taken from a small copy of it. A clip's strip holds its whole length. */
        async function look(source) {
            const video = source.video, node = video ? document.createElement('video') : new Image();
            if (video) Object.assign(node, { muted: true, preload: 'auto' });
            await new Promise((resolve, reject) => {
                node.onerror = () => reject(Error(T('This picture could not be opened.')));
                if (video) { node.onloadedmetadata = () => { node.currentTime = Math.min(1, node.duration / 2 || 0); }; node.onseeked = resolve; } else node.onload = resolve;
                node.src = source.url;
            });
            const small = document.createElement('canvas');
            Object.assign(small, { width: 240, height: 60 });
            const paint = small.getContext('2d', { willReadFrequently: true });
            paint.drawImage(node, 0, 0, 240, 60);
            return Colour.measure(paint.getImageData(0, 0, 240, 60).data);
        }
        $('gradeAuto').onclick = host.act(async () => {
            const seen = await look(host.clipPicture());
            setAll({ ...grade(), temperature: 0, tint: 0, highlights: 0, shadows: 0, whites: 0, blacks: 0, ...Colour.automatic(seen) });
            host.say(T('Colours adjusted. You can still move every slider.'));
        });
        async function matchTo(source) {
            const own = await look(host.clipPicture()), wanted = await look(source);
            host.setMatch(Colour.matching(own, wanted));
            host.say(T('This clip now has the colours of the other picture.'));
        }
        $('matchFromLibrary').onclick = () => window.chooseSavedFile({ title: T('Choose a picture or video'), types: ['image', 'video'],
            other: [T('From this PC'), () => $('matchFile').click()], done: host.act(file => matchTo({ url: file.url, video: file.type === 'video' })) });
        $('matchFile').onchange = host.act(async () => {
            const [file] = $('matchFile').files;
            $('matchFile').value = '';
            if (!file) return;
            const url = URL.createObjectURL(file);
            try { await matchTo({ url, video: file.type.startsWith('video/') }); } finally { URL.revokeObjectURL(url); }
        });
        $('matchClip').onchange = host.act(async () => { const index = $('matchClip').value; $('matchClip').value = ''; if (index !== '') await matchTo(host.clipPicture(Number(index))); });
        $('matchOff').onclick = () => host.setMatch(null);

        // ─── My colours ───
        const saved = () => { try { return JSON.parse(localStorage.getItem(SAVED) || '[]'); } catch { return []; } };
        const keep = list => localStorage.setItem(SAVED, JSON.stringify(list));
        $('gradeSave').onclick = () => {
            const name = $('gradeName').value.trim() || T('My colours {number}', { number: saved().length + 1 });
            keep([...saved().filter(one => one.name !== name), { name, grade: box.value, simple: host.simple() }].slice(-24));
            $('gradeName').value = '';
            drawSaved();
            host.say(T('Saved "{name}". It is there in every project.', { name }));
        };
        function drawSaved() {
            $('gradeSaved').replaceChildren(...saved().map(one => {
                const row = document.createElement('span'), use = document.createElement('button'), gone = document.createElement('button');
                row.className = 'savedColour'; use.type = gone.type = 'button';
                use.textContent = one.name; use.onclick = () => { if (!host.busy()) setAll(Colour.parse(one.grade), one.simple); };
                gone.textContent = '✕'; gone.setAttribute('aria-label', T('Remove {name}', { name: one.name })); gone.onclick = () => { keep(saved().filter(other => other.name !== one.name)); drawSaved(); };
                row.append(use, gone);
                return row;
            }));
        }
        $('gradeReset').onclick = () => { if (!host.busy()) setAll({}); };

        // ─── Filters as pictures ───
        /** Put a small copy of the picture that is seen now on each filter, with the filter over it. */
        function drawFilters() {
            const node = host.node(), wide = node?.videoWidth || node?.naturalWidth, high = node?.videoHeight || node?.naturalHeight, tables = host.filterTables();
            if (!wide || !tables) return;
            const side = Math.min(wide, high), base = document.createElement('canvas');
            base.width = base.height = 88;
            const from = base.getContext('2d', { willReadFrequently: true });
            try { from.drawImage(node, (wide - side) / 2, (high - side) / 2, side, side, 0, 0, 88, 88); } catch { return; }
            const data = from.getImageData(0, 0, 88, 88);
            for (const button of document.querySelectorAll('[data-filter-pill]')) {
                const canvas = button.querySelector('canvas'), copy = new ImageData(new Uint8ClampedArray(data.data), 88, 88);
                Colour.paint(copy.data, host.tableWith(button.dataset.filterPill));
                canvas.getContext('2d').putImageData(copy, 0, 0);
            }
        }

        /** Put a slider on its place, with its number beside it. */
        function show(input, value) {
            input.value = String(value);
            if (input.nextElementSibling) input.nextElementSibling.textContent = input.value;
        }
        function draw() {
            const now = grade();
            for (const key of Colour.SLIDERS) show($('grade_' + key), now[key] || 0);
            const values = hsl()[band];
            ['hsl_hue', 'hsl_strength', 'hsl_light'].forEach((id, index) => show($(id), values[index]));
            dots.forEach((dot, index) => { dot.setAttribute('aria-pressed', String(index === band)); dot.classList.toggle('used', hsl()[index].some(Boolean)); });
            for (const button of document.querySelectorAll('[data-curve]')) button.classList.toggle('active', button.dataset.curve === part);
            drawCurve(); drawWheels();
        }
        /** The panel comes to the front, or the project changed. */
        function refresh(tool) {
            draw();
            if (tool === 'colour') {
                const clips = host.clips(), match = $('gradeMatch');
                match.hidden = !host.onClip();
                $('matchOff').hidden = !host.match();
                $('matchClip').replaceChildren(new Option(T('Another clip…'), ''), ...clips.filter(clip => !clip.own).map(clip => new Option(clip.name, String(clip.index))));
                $('matchClip').hidden = clips.length < 2;
                drawSaved();
            }
            if (tool === 'filters') drawFilters();
        }
        return { draw, refresh };
    }
    return { mount };
})();
