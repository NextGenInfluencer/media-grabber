/* "Follow a face" for the main video in Captions Studio: the choice of whom to follow, clicking a face on the preview, and where the
   crop goes for every picture. The app finds the faces (crop_follow.py); captions_player.js lays the clips out with what comes from here. */
const CaptionCrop = (() => {
    'use strict';
    const STACKED = 'split_screen', CLICKED = 'custom_point', RESTS = [1 / 3, 2 / 3];
    const within = (value, low, high) => Math.max(low, Math.min(high, value));

    /** The choice in the project's settings, or null. */
    function parse(text) {
        try { const chosen = JSON.parse(text || 'null'); return chosen?.who ? {who: chosen.who, points: chosen.points || {}} : null; } catch { return null; }
    }

    /** The choice that counts: a picture that is shown whole has nothing to follow with. */
    const active = settings => (settings.fit === 'fill' ? parse(settings.follow) : null);

    /** The middle of the crop at a second of a file, as shares of its width and height. `half` is 1 for the lower one of two people. */
    function middle(crop, second, half = 0) {
        const [across, down] = crop.tracks[half], at = within(Math.floor(second * crop.rate + 0.01) - crop.first, 0, across.length - 1);
        return [across[at], down[at]];
    }

    /** The part of a picture that fills a frame round a middle: left, top, width and height in the picture's own pixels. As _filled in composition_render.py. */
    function part([x, y], [width, height], [wide, high]) {
        const scale = Math.max(wide / width, high / height), [w, h] = [wide / scale, high / scale];
        return [within(x * width - w / 2, 0, width - w), within(y * height - h / 2, 0, height - h), w, h];
    }

    /** The same as the CSS `object-position` of a picture that covers its frame. */
    function position(at, size, frame) {
        const [left, top, w, h] = part(at, size, frame), share = (edge, room) => `${room > 0.01 ? Math.round(edge / room * 1e4) / 100 : 50}%`;
        return `${share(left, size[0] - w)} ${share(top, size[1] - h)}`;
    }

    /** The heights of both halves, and how thick the line between them is, for a frame that is `high` pixels high. As halves in crop_follow.py. */
    function halves(high) {
        const upper = Math.max(2, Math.round(high / 4) * 2);
        return [upper, high - upper, 4 * Math.max(1, Math.round(high / 960))];
    }

    /** Draw two people, one above the other. `line` is the colour between them, or '' to leave it clear, as for a person who is cut out. */
    function stack(canvas, source, size, crop, second, frame, line) {
        const paint = canvas.getContext('2d'), [upper, lower, thick] = halves(frame[1]), [wide, high] = [canvas.width, canvas.height], scale = high / frame[1];
        if (!line) paint.clearRect(0, 0, wide, high);
        [upper, lower].forEach((tall, half) => {
            const from = part(crop ? middle(crop, second, half) : [RESTS[half], 0.5], size, [frame[0], tall]);
            paint.drawImage(source, ...from, 0, half ? upper * scale : 0, wide, tall * scale);
        });
        if (line) { paint.fillStyle = line; paint.fillRect(0, (upper - thick / 2) * scale, wide, thick * scale); }
        else paint.clearRect(0, (upper - thick / 2) * scale, wide, thick * scale);
    }

    /** The file that was filmed, and its second, for a clip that was made out of another one. */
    function origin(assets, file, second) {
        for (let turn = 0; turn < 20; turn += 1) {
            const made = Object.values(assets).find(asset => asset.file === file && asset.made_of)?.made_of;
            if (!made) break;
            second = made.kind === 'freeze' ? made.begin : made.kind === 'curve' ? made.begin + CaptionCurve.plays(made.points, made.length, second) : made.begin + made.length - second;
            file = made.file;
        }
        return [file, Math.max(0, second)];
    }

    /** Which spot of a picture was clicked, when it is shown whole in the frame, or null beside it. Everything in shares. */
    function spotOf([x, y], size, frame, settings) {
        const scale = Math.min(frame[0] / size[0], frame[1] / size[1]), spare = [frame[0] - size[0] * scale, frame[1] - size[1] * scale];
        const at = [(x * frame[0] - spare[0] * settings.x / 100) / (size[0] * scale), (y * frame[1] - spare[1] * settings.y / 100) / (size[1] * scale)];
        return at.every(value => value >= 0 && value <= 1) ? at : null;
    }

    function mount(host) {
        const $ = id => document.getElementById(id), held = $('comp_follow'), on = $('cropFollow'), who = $('cropWho'), spots = $('cropSpots');
        let picking = false, asked = '', known = {who: '', files: {}};
        const hints = {
            largest: T('Follows whoever takes up most of the picture.'), custom_point: T('Follows the face you clicked.'),
            left: T('Follows the person on the left.'), right: T('Follows the person on the right.'),
            center: T('Moves smoothly to keep both people in the picture.'), split_screen: T('Puts one person above the other, like a podcast clip.'),
        };

        /** Get where the crop goes for the project as it is saved now. Until it is here, the one before stays. */
        async function load() {
            const project = host.project(), text = active(project?.studio?.settings || {}) ? project.studio.settings.follow : '';
            if (project?.state === 'busy') return;
            const now = project ? [project.id, text && [project.arrangement, text].join()].join() : '';
            if (now === asked) return;
            if (asked.split(',')[0] !== now.split(',')[0]) { known = {who: '', files: {}}; letGo(); }  // another project has files of the same names
            asked = now;
            if (!text) { known = {who: '', files: {}}; draw(); return; }
            try {
                const answer = await host.api(`/api/captions/${project.id}/crop`);
                if (asked === now) { known = answer; draw(); }
            } catch { if (asked === now) asked = ''; }
        }

        function change(chosen) {
            held.value = chosen ? JSON.stringify(chosen) : '';
            if (chosen) $('comp_fit').value = 'fill';
            draw();
            held.dispatchEvent(new Event('change'));
        }

        /** What is true for the clip at the red line, in words. */
        function note(chosen) {
            if (picking) return T('Click the face to follow');
            const film = host.film(), crop = film && known.files[film.file], [wide, high] = host.frame();
            if (chosen.who === CLICKED && film && !chosen.points[origin(host.assets(), film.file, film.second)[0]]) return T('Nobody was clicked in this clip yet, so the biggest face is followed.');
            if (known.who !== chosen.who || !crop) return hints[chosen.who];
            if (!crop.found) return T('No face was found in this clip, so its picture stays still.');
            if (chosen.who !== STACKED && Math.abs(crop.width / crop.height / (wide / high) - 1) < 0.01) return T('This clip already has the shape of the video, so there is nothing to move. Choose another shape above.');
            return hints[chosen.who];
        }

        function draw() {
            const chosen = active({fit: $('comp_fit').value, follow: held.value}), fixed = host.busy();
            on.checked = Boolean(chosen) || picking;
            on.disabled = who.disabled = $('cropPick').disabled = fixed;
            $('cropChoices').hidden = !chosen && !picking;
            const shown = picking ? CLICKED : chosen?.who || who.value;
            if (who.value !== shown) who.value = shown;
            $('cropPickRow').hidden = shown !== CLICKED;
            $('cropPick').textContent = picking ? T('Cancel') : T('Click a face');
            const words = chosen || picking ? note(chosen || {who: CLICKED, points: {}}) : '';
            if ($('cropNote').textContent !== words) $('cropNote').textContent = words;
        }

        /** Show the picture whole, so that every face in it can be clicked. */
        async function pick() {
            if (picking) { letGo(); return; }
            if (host.busy()) return;
            host.pause();
            await host.ready();
            if (!host.film()) { host.say(T('Move the red line inside the clip first.'), true); draw(); return; }
            picking = true;
            spots.hidden = false;
            draw(); host.redraw();
        }
        function letGo() {
            if (!picking) return;
            picking = false;
            spots.hidden = true;
            draw(); host.redraw();
        }
        spots.onclick = event => {
            const film = host.film(), box = spots.getBoundingClientRect(), size = film && host.size();
            const spot = size && spotOf([(event.clientX - box.left) / box.width, (event.clientY - box.top) / box.height], size, [box.width, box.height], host.settings());
            if (!spot || host.busy()) return;
            const [file, second] = origin(host.assets(), film.file, film.second), before = parse(held.value);
            letGo();
            change({who: CLICKED, points: {...before?.points, [file]: [second, ...spot].map(value => Math.round(value * 1e4) / 1e4)}});
        };

        const choose = () => {
            const points = parse(held.value)?.points || {};
            letGo();
            if (who.value === CLICKED && !Object.keys(points).length) return pick();
            change({who: who.value, points});
        };
        on.onchange = host.act(async () => { if (on.checked) await choose(); else { letGo(); change(null); } });
        who.onchange = host.act(choose);
        $('cropPick').onclick = host.act(pick);
        // Showing the whole picture and following a face are opposites.
        $('comp_fit').addEventListener('change', () => { if ($('comp_fit').value !== 'fill') { letGo(); held.value = ''; } draw(); }, true);  // before the change is sent

        return {load, draw, letGo, picking: () => picking,
            /** What the player needs: null while nobody is followed. */
            now: settings => {
                const chosen = active(settings), stacked = chosen?.who === STACKED;
                return chosen && {stacked, files: (known.who === STACKED) === stacked ? known.files : {}};  // one for the whole frame says nothing about its halves
            }};
    }

    return {mount, parse, active, middle, part, position, halves, stack, origin, spotOf, STACKED};
})();
if (typeof module !== 'undefined' && module.exports) module.exports = CaptionCrop;
