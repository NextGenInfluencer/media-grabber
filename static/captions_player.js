/* Plays the main video of Captions Studio.

   A project that has not been changed since it was last put together is one finished file, and the page's <video> plays it.
   After a change there is no finished file: this player shows the clips themselves, one after another, with the main sound
   under them, and keeps the time. To the rest of the page both look the same: it reads and sets `currentTime`, calls `play` and
   `pause`, and listens to the same events as on a <video>.

   Loaded before the layer editor and captions.js, which share its version number in the page. The export (composition_render.py)
   does the same sums, so what is seen and heard here is what the exported video holds. */
const CaptionPlayer = (() => {
    'use strict';

    const OFF_PAUSED = 0.04;     // seconds; at rest a clip is put on its place when it is further off than this
    const OFF_PLAYING = 0.3;     // while playing a clip jumps to its place when it is further off than this
    const IN_STEP = 0.02;        // closer than this counts as in step
    const READY_AHEAD = 3;       // a clip finds its first picture this long before it is shown
    const HEAD_START = 0.35;     // the next piece of sound runs silently for this long before it takes over, so that no gap is heard
    const LONGEST_WAIT = 2500;   // milliseconds; the time stands still this long at most while a sound is still loading
    const MOST_VIDEOS = 4;
    const FULL_WIDTH = {portrait: 1080, square: 1080, landscape: 1920, tall: 1080, classic: 1440};
    const fullWidth = settings => (settings.shape === 'original' ? (settings.own_size || [])[0] : FULL_WIDTH[settings.shape]) || 1080;
    // The blurred copy behind a picture that is shown whole, drawn as composition_render.py does: small, blurred, then made large.
    const BEHIND_SCALE = 8, BEHIND_BLUR = 10, BEHIND_EDGE = 32;
    const CROSSFADES = new Set(['fade', 'dissolve', 'wipeleft', 'wiperight', 'slideleft', 'slideright', 'circlecrop']);
    const Colour = typeof CaptionColour === 'undefined' ? null : CaptionColour;  // captions_colour.js
    const Person = typeof CaptionPerson === 'undefined' ? null : CaptionPerson;  // captions_person.js
    const Crop = typeof CaptionCrop === 'undefined' ? null : CaptionCrop;  // captions_crop.js
    const Framing = typeof CaptionFraming === 'undefined' ? null : CaptionFraming;  // captions_framing.js
    const Sound = typeof CaptionSound === 'undefined' ? null : CaptionSound;  // captions_sound.js
    const LIGHT = [0.2126, 0.7152, 0.0722];  // how much red, green and blue each add to the light
    const within = (value, low, high) => Math.max(low, Math.min(high, value));

    // The sums, without the page

    /** A clip's better copy (steadier, less noise, more pictures), when it holds everything that the clip shows. As better_copy in creator_composition.py. */
    function betterCopy(clip, asset, again = false) {
        const better = clip.better, length = Number(asset?.length) || 0;
        if (!better || asset?.kind !== 'video') return null;
        const first = Number(clip.source_start) || 0, last = first + clip.duration * (Number(clip.speed) || 1), end = better.begin + better.length;
        const whole = Boolean(length) && end >= length - 0.1 && (better.begin === 0 || !again);
        return first >= better.begin - 0.001 && (last <= end + 0.02 || whole) ? better : null;
    }

    /** What plays when, from the tracks that the app worked out. */
    function arrange(project, behind = false) {
        const {assets, settings, tracks} = project.studio, of = kind => tracks.find(track => track.kind === kind)?.clips || [], again = repeats(settings, of('background'));
        const kindOf = clip => Person && clip.asset !== 'audio';  // the main sound comes from its own file
        const place = clip => {
            const asset = assets[clip.asset];
            if (!asset) return null;
            const better = betterCopy({...clip, source_start: clip.source_offset}, asset, again), from = Math.max(0, (Number(clip.source_offset) || 0) - (better ? better.begin : 0));
            const person = behind && kindOf(clip) ? Person.viewOf(project, better ? better.file : asset.file, from) : null;
            const film = {file: asset.file, begin: (better ? better.begin : 0) + (person && person.kind === 'video' ? person.begin : 0)};  // whose pictures these are, and from which second on
            return {film, kind: asset.kind, file: person ? person.view : better ? better.view || better.file : asset.view || asset.file, length: Number(person && person.kind === 'video' ? person.length : better ? better.length : asset.length) || 0, person: Boolean(person), sounds: Boolean(asset.has_audio),
                            start: Number(clip.start) || 0, duration: Number(clip.duration) || 0, second: person && person.kind === 'video' ? Math.max(0, from - person.begin) : from, speed: Number(clip.speed) || 1,
                            volume: clip.volume ?? 1, muted: Boolean(clip.muted), linked: Boolean(clip.linked), match: clip.match || null, frame: clip.frame || null};
        };
        const sound = assets.audio?.has_audio === false ? [] : of('audio').filter(clip => clip.asset === 'audio').map(place).filter(Boolean);
        return {clips: of('background').map(place).filter(Boolean), sound, total: Number(project.duration) || 0, repeats: again};
    }

    /** Whether a clip that is shorter than its place starts again. Clips that carry their own sound never do. */
    function repeats(settings, clips) {
        return !clips.some(clip => clip.linked) && Boolean(settings.loop || settings.rest === 'color');
    }

    function indexAt(clips, time) {
        for (let index = clips.length - 1; index >= 0; index--) {
            if (time >= clips[index].start) return time < clips[index].start + clips[index].duration ? index : -1;
        }
        return -1;
    }

    /** The second of its file that a clip shows at a time. A clip that is over stands still, or starts again. */
    function secondAt(clip, time, again = false) {
        const second = clip.second + Math.max(0, time - clip.start) * clip.speed;
        if (!clip.length || second < clip.length - 0.05) return second;
        return again ? second % clip.length : Math.max(0, clip.length - 0.05);
    }

    /** How far off a clip that goes round and round is, the shorter way round. */
    function roundabout(off, length) {
        return off - Math.round(off / length) * length;
    }

    /** How long two clips are seen together at a change. */
    function overlap(clips, settings) {
        if (clips.length < 2 || (settings.sequence_transition || 'none') === 'none') return 0;
        const seconds = Math.min(within(Number(settings.sequence_transition_duration) || 0.5, 0.1, 2), Math.min(...clips.map(clip => clip.duration)) * 0.4);
        return seconds >= 0.05 ? seconds : 0;
    }

    /**
     * How the clip before and the clip after look when a change is `share` done, as the export's `xfade` draws it. `gone` and `come` are
     * the framings of the two: what cuts a clip off is counted on the clip itself, which is larger then.
     */
    function change(kind, share, width, height, goneFrame = null, comeFrame = null) {
        const gone = {opacity: 1, transform: '', clip: ''}, come = {opacity: 1, transform: '', clip: ''}, percent = value => `${Math.round(value * 1e4) / 100}%`;
        /** Where a place of the frame lies on a clip with this framing, in shares. */
        const on = (frame, key, place) => frame ? frame[key] / 100 + (place - frame[key] / 100) / frame.size : place;
        let cover = '';
        if (kind === 'wipeleft') come.clip = `inset(0 0 0 ${percent(on(comeFrame, 'x', 1 - share))})`;
        else if (kind === 'wiperight') come.clip = `inset(0 ${percent(1 - on(comeFrame, 'x', share))} 0 0)`;
        else if (kind === 'slideleft') { gone.transform = `translateX(${percent(-share)})`; come.transform = `translateX(${percent(1 - share)})`; }
        else if (kind === 'slideright') { gone.transform = `translateX(${percent(share)})`; come.transform = `translateX(${percent(share - 1)})`; }
        else if (kind === 'circlecrop') {
            const frame = share < 0.5 ? goneFrame : comeFrame, middle = frame ? `${percent(on(frame, 'x', 0.5))} ${percent(on(frame, 'y', 0.5))}` : 'center';
            const circle = `circle(${Math.round((2 * Math.abs(share - 0.5)) ** 3 * Math.hypot(width, height) / 2 / (frame?.size || 1) * 10) / 10}px at ${middle})`;
            Object.assign(share < 0.5 ? gone : come, {clip: circle});
            (share < 0.5 ? come : gone).opacity = 0;
            cover = '#000';
        } else come.opacity = share;
        return {gone, come, cover};
    }

    /** How a clip with a framing of its own is made larger, round the place that stays where it is. */
    function enlarged(look, frame) {
        if (!frame) return look;
        const larger = frame.size === 1 ? '' : `scale(${Number(frame.size.toFixed(5))})`;
        return {...look, frame, transform: [look.transform, larger].filter(Boolean).join(' '), origin: larger ? `${Number(frame.x.toFixed(3))}% ${Number(frame.y.toFixed(3))}%` : ''};
    }

    /** A clip that comes out of black or white and goes back into it: how solid it is `since` its start and `left` before its end. */
    function dip(seconds, since, left) {
        return seconds ? within(Math.min(since / seconds, left / seconds), 0, 1) : 1;
    }

    /** Brightness, contrast and colour strength as the export's `eq` does them, as a colour matrix, or '' when nothing is changed. */
    function tone({brightness = 0, contrast = 1, saturation = 1}) {
        const [b, c, s] = [brightness, contrast, saturation].map(Number), add = (111.5 * (1 - c) + 255 * b) / 219;
        return !b && c === 1 && s === 1 ? '' : colourMatrix(c, s, [add, add, add]);
    }

    /** A colour matrix that makes light `light` times as strong and colour `colour` times, and then adds something to red, green and blue. */
    function colourMatrix(light, colour, add) {
        const round = value => Math.round(value * 1e5) / 1e5;
        return add.map((more, row) => [...LIGHT.map((weight, column) => round((light - colour) * weight + (row === column ? colour : 0))), 0, round(more)].join(' ')).join(' ') + ' 0 0 0 1 0';
    }

    /**
     * Darkness and tint as the export's `drawbox` lays them on, or '' without any. A video keeps its colour at a quarter of its
     * size, and `drawbox` goes over each of those points four times, so the colour changes much more than the light does.
     */
    function shading({dim = 0, opacity = 0, overlay = '#000000'}) {
        const dark = 1 - Number(dim), clear = 1 - Number(opacity);
        if (dark === 1 && clear === 1) return '';
        const tint = [1, 3, 5].map(at => parseInt(overlay.slice(at, at + 2), 16) / 255), light = tint.reduce((sum, part, index) => sum + part * LIGHT[index], 0);
        return colourMatrix(dark * clear, (dark * clear) ** 4, tint.map(part => (1 - clear) * light + (1 - clear ** 4) * (part - light)));
    }

    /** How loud the main sound is at a time, with its fades. `begins` and `ends` are where it starts and stops. */
    function mainLoudness(settings, time, begins, ends) {
        const fadeIn = Number(settings.fade_in) || 0, fadeOut = Number(settings.fade_out) || 0;
        let share = 1;
        if (fadeIn > 0) share = Math.min(share, (time - begins) / fadeIn);
        if (fadeOut > 0) share = Math.min(share, (ends - time) / fadeOut);
        return Math.max(0, Number(settings.volume) || 0) * within(share, 0, 1);
    }

    /** How loud a clip's own sound is. Your own video's clips are silent here, because the main sound is theirs already. */
    function clipLoudness(clip, settings, time) {
        if (!clip.sounds || clip.linked || clip.muted) return 0;
        return (Number(settings.background_volume) || 0) * (settings.ducking && time >= (Number(settings.offset) || 0) ? 0.3 : 1) * clip.volume;
    }

    /** How much room music makes for the main sound at this loudness: a compressor with a ratio of 6, as in the export. */
    function musicUnder(level) {
        return level <= 0.06 ? 1 : Math.max(0.1, (0.06 / level) ** (5 / 6));
    }

    // The player

    function mount(element, host) {
        const EVENTS = ['play', 'pause', 'seeking', 'seeked', 'ratechange', 'ended', 'timeupdate'], listeners = new Map();
        const holder = host.holder, seats = [], pictures = new Map(), voices = [];
        let heldFile = null, live = false, plan = {clips: [], sound: [], total: 0, repeats: false}, time = 0, rolling = false, rate = 1;
        let last = 0, waiting = 0, seeking = false, told = 0, shown = null, shownFrame = null, kept = null, looked = null, effects = null, frame = null, behind = null, shade = null, curtain = null, context = null;
        const matrices = {}, painters = new Map(), cutters = new Map(), tables = new Map();
        let over = null;  // where the person is shown once more, over the words that lie behind them
        const stacks = new Map();  // two people, one above the other: the canvas that shows both parts of a clip
        let filter = null;  // {name, table, offset}: what the chosen filter does to every colour

        const now = () => (typeof performance === 'undefined' ? Date.now() : performance.now());
        function tell(type) {
            const event = {type, target: api};
            api['on' + type]?.(event);
            for (const listener of listeners.get(type) || []) listener(event);
        }
        for (const type of EVENTS) element.addEventListener?.(type, () => { if (!live) tell(type); });

        const make = (tag, className) => { const node = document.createElement(tag); node.className = className; return node; };
        function build() {
            // The effects of the caption style lie between the clips' own look and the darkness over them, as in the export.
            effects = make('div', 'clipEffects'); frame = make('div', 'clipFrame'); shade = make('div', 'clipShade'); curtain = make('div', 'clipCurtain');
            effects.append(frame);
            const drawing = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
            drawing.setAttribute('width', '0'); drawing.setAttribute('height', '0');
            drawing.innerHTML = ['clipTone', 'clipShading'].map(id => `<filter id="${id}" color-interpolation-filters="sRGB"><feColorMatrix type="matrix"/></filter>`).join('');
            for (const filter of drawing.children) matrices[filter.id] = filter.firstChild;
            holder.append(drawing, effects, shade, curtain);
            if (host.person) { over = make('div', 'clipFrame'); host.person.append(over); }
        }

        /** Leave the last picture of the finished file under the clips until the first of them is there, so that the stage is never empty in between. */
        function keepPicture() {
            if (!(element.readyState >= 2) || !element.videoWidth) return;
            kept?.remove();
            kept = make('canvas', 'clip');
            kept.width = element.videoWidth; kept.height = element.videoHeight;
            kept.getContext('2d').drawImage(element, 0, 0);
            style(kept, {zIndex: '-2', objectFit: 'contain'});
            frame.prepend(kept);
        }

        /** The CSS that applies a colour matrix, or '' when there is none. */
        function filterBy(id, values) {
            if (values && matrices[id].getAttribute('values') !== values) matrices[id].setAttribute('values', values);
            return values ? `url("#${id}")` : '';
        }

        /** Set how loud something plays. Louder than its file goes through an amplifier, which a window only gives while it plays. */
        function loud(node, value) {
            const level = Math.max(0, value), Context = window.AudioContext || window.webkitAudioContext;
            if (level > 1 && !node.amplifier && Context && !node.paused) {
                context = context || new Context();
                node.amplifier = context.createGain();
                context.createMediaElementSource(node).connect(node.amplifier).connect(context.destination);
                context.resume?.();
            }
            if (node.amplifier) { node.amplifier.gain.value = level; if (node.volume !== 1) node.volume = 1; }
            else if (Math.abs(node.volume - Math.min(1, level)) > 0.001) node.volume = Math.min(1, level);
            if (node.muted !== !level) node.muted = !level;
        }

        const set = (node, second) => { try { node.currentTime = Math.max(0, second); } catch { /* not loaded yet; the next look sets it */ } };
        const start = node => { if (node.paused) node.play()?.catch?.(() => {}); };
        const stop = node => { if (!node.paused) node.pause(); };

        /** An element that plays this clip: the one that has it, one that plays its file and is free, or a new one. */
        function seatFor(pool, key, clip, second, tag, needed) {
            let seat = pool.find(one => one.key === key && one.file === clip.file);
            if (seat) return seat;
            const free = pool.filter(one => one.key === key || !needed.has(one.key)), apart = one => Math.abs(one.node.currentTime - second);
            seat = free.filter(one => one.file === clip.file).sort((one, other) => apart(one) - apart(other))[0];
            if (!seat && pool.length < MOST_VIDEOS) {
                const node = make(tag, 'clip');
                Object.assign(node, {preload: 'auto', playsInline: true, muted: true, disablePictureInPicture: true});
                seat = {node, file: '', key: null};
                pool.push(seat);
                if (tag === 'video') { node.hidden = true; frame.append(node); watch(node); }
            }
            seat = seat || free[0];
            if (!seat) return null;
            if (seat.file !== clip.file) { seat.file = clip.file; seat.node.presented = null; seat.node.src = host.url(clip.file); }
            seat.key = key;
            return seat;
        }

        /** Note which picture of a video is on the screen, because its time alone is up to one picture off. */
        function watch(node) {
            node.requestVideoFrameCallback?.((moment, {mediaTime}) => { node.presented = mediaTime; watch(node); });
        }
        /** The second of its file that an element shows. */
        function secondOf(node) {
            if (node.tagName === 'IMG') return 0;
            const at = node.currentTime;
            return typeof node.presented === 'number' && Math.abs(node.presented - at) < 0.3 ? node.presented : at;
        }

        function pictureFor(clip) {
            let node = pictures.get(clip.file);
            if (!node) {
                node = make('img', 'clip');
                Object.assign(node, {alt: '', draggable: false, hidden: true, src: host.url(clip.file)});
                frame.append(node);
                pictures.set(clip.file, node);
            }
            return node;
        }

        /** Keep a clip on the second it should show. It catches up or waits by its speed, because a jump would be seen. */
        function keepInStep(node, clip, at, settings) {
            const second = Math.min(secondAt(clip, at, plan.repeats), (node.duration || Infinity) - 0.03);
            const ahead = plan.repeats && node.duration ? roundabout(node.currentTime - second, node.duration) : node.currentTime - second;
            if (node.loop !== plan.repeats) node.loop = plan.repeats;
            loud(node, rolling ? clipLoudness(clip, settings, at) : 0);
            const over = !plan.repeats && clip.length && clip.second + (at - clip.start) * clip.speed >= clip.length - 0.05;
            if (!rolling || over) {
                stop(node);
                if (Math.abs(ahead) > OFF_PAUSED && !node.seeking) set(node, second);
                return;
            }
            if (Math.abs(ahead) > OFF_PLAYING && !node.seeking) set(node, second);
            const speed = within(rate * clip.speed * (Math.abs(ahead) < IN_STEP ? 1 : 1 - Math.round(within(ahead, -0.15, 0.15) * 20) / 20), 0.1, 8);
            if (node.playbackRate !== speed) node.playbackRate = speed;
            start(node);
        }

        const style = (node, values) => { for (const [name, value] of Object.entries(values)) if (node.style[name] !== value) node.style[name] = value; };

        /**
         * Get a clip or a piece of sound that comes next ready, unseen and unheard. It waits a little before its first second and
         * sets off shortly before its turn: an element needs a moment to start, and at the cut it has to be there already.
         */
        function runUp(node, next) {
            const early = Math.min(HEAD_START, next.second / next.speed), until = next.start - time;
            loud(node, 0);
            if (!rolling || until > early * rate) {
                stop(node);
                if (Math.abs(node.currentTime - (next.second - early * next.speed)) > IN_STEP && !node.seeking) set(node, next.second - early * next.speed);
                return;
            }
            const nominal = rate * next.speed, needed = until > 0.03 ? (next.second - node.currentTime) / until * rate : nominal;
            const speed = within(within(needed, nominal * 0.6, nominal * 1.8), 0.1, 8);
            if (Math.abs(node.playbackRate - speed) > nominal * 0.03) node.playbackRate = speed;
            start(node);
        }

        /** The clip's element for this moment, or null while there is none. */
        function show(index, at, settings, needed) {
            const clip = plan.clips[index];
            if (clip.kind === 'image') return pictureFor(clip);
            const seat = seatFor(seats, index, clip, secondAt(clip, at, plan.repeats), 'video', needed);
            if (seat) keepInStep(seat.node, clip, at, settings);
            return seat?.node || null;
        }

        const ready = node => node && (node.tagName === 'IMG' ? node.complete : node.readyState >= 2);

        function drawPicture(settings) {
            const {clips} = plan, index = indexAt(clips, Math.min(time, plan.total - 0.001)), width = holder.clientWidth, height = holder.clientHeight;
            const kind = settings.sequence_transition || 'none', both = overlap(clips, settings), drawn = new Map(), needed = new Set();
            const follows = Crop && host.crop?.(settings), framed = clip => Framing && clip.frame && !follows?.stacked && !settings.whole ? Framing.at(clip.frame, (time - clip.start) / (clip.duration || 1)) : null;
            let cover = '';
            if (looked) {
                // While an end is dragged, the picture at that end is shown instead.
                const clip = {...looked, start: 0, duration: 1, speed: 1, length: 0, muted: true}, seat = clip.kind === 'image' ? null : seatFor(seats, 'look', clip, clip.second, 'video', needed);
                const node = clip.kind === 'image' ? pictureFor(clip) : seat?.node;
                if (seat) { stop(seat.node); if (Math.abs(seat.node.currentTime - clip.second) > OFF_PAUSED && !seat.node.seeking) set(seat.node, clip.second); }
                if (node) drawn.set(node, enlarged({}, framed({...clip, start: time})));
            } else if (index >= 0) {
                const clip = clips[index], since = time - clip.start, left = clip.start + clip.duration - time, changing = both && index > 0 && since < both && CROSSFADES.has(kind);
                needed.add(index);
                if (changing) needed.add(index - 1);
                if (clips[index + 1] && left < READY_AHEAD) needed.add(index + 1);
                if (changing) {
                    const {gone, come, cover: under} = change(kind, since / both, width, height, framed(clips[index - 1]), framed(clip)), before = show(index - 1, time, settings, needed);
                    cover = under;
                    if (before) drawn.set(before, enlarged(gone, framed(clips[index - 1])));
                    const node = show(index, time, settings, needed);
                    if (node) drawn.set(node, enlarged(come, framed(clip)));
                } else {
                    const node = show(index, time, settings, needed);
                    if (node) drawn.set(node, enlarged(both && (kind === 'fadeblack' || kind === 'fadewhite') ? {opacity: dip(both, since, left)} : {}, framed(clip)));
                    if (kind === 'fadeblack') cover = '#000'; else if (kind === 'fadewhite') cover = '#fff';
                }
                if (needed.has(index + 1)) {  // the next clip waits, unseen, on its first picture
                    const next = clips[index + 1];
                    if (next.kind === 'image') pictureFor(next);
                    else {
                        const seat = seatFor(seats, index + 1, next, next.second, 'video', needed);
                        if (seat && !drawn.has(seat.node)) runUp(seat.node, next);
                    }
                }
            }
            for (const seat of seats) if (!needed.has(seat.key) && !drawn.has(seat.node)) { stop(seat.node); if (seat.key === 'look' && !looked) seat.key = null; }
            // Until a clip's first picture is there, the picture before it stays, so that nothing flashes.
            if (drawn.size === 1 && shown && ![...drawn.keys()].every(ready) && !drawn.has(shown) && ready(shown)) { drawn.clear(); drawn.set(shown, enlarged({}, shownFrame)); }
            let order = 0;
            const size = [fullWidth(settings), Math.round(fullWidth(settings) * height / (width || 1) / 2) * 2];
            /** Where the crop goes for what an element shows: its middle on every picture, and the second it is at. */
            const cropOf = node => { const film = follows && (looked || clipOf(node))?.film, crop = film && follows.files[film.file]; return crop ? {crop, second: secondOf(node) + film.begin} : null; };
            const fitOf = node => {
                const at = follows && !follows.stacked ? cropOf(node) : null, {x, y} = drawn.get(node)?.frame || settings;
                return {objectFit: settings.fit === 'fill' ? 'cover' : 'contain', backgroundColor: settings.fit === 'fit' ? settings.color : 'transparent',
                        objectPosition: at?.crop.found ? Crop.position(Crop.middle(at.crop, at.second), [at.crop.width, at.crop.height], size) : `${x}% ${y}%`};
            };
            for (const node of [...seats.map(seat => seat.node), ...pictures.values()]) {
                const look = drawn.get(node);
                // A clip about to come on is laid under the others already: a window stops drawing the pictures of a video it hides.
                const soon = !look && rolling && !node.paused;
                if (node.hidden !== (!look && !soon)) node.hidden = !look && !soon;
                if (soon) style(node, {opacity: '0.001', zIndex: '-1', transform: '', transformOrigin: '', clipPath: ''});
                if (look) style(node, {...fitOf(node), opacity: String(look.opacity ?? 1), transform: look.transform || '', transformOrigin: look.origin || '', clipPath: look.clip || '', zIndex: String([...drawn.keys()].indexOf(node))});
                order += look ? 1 : 0;
            }
            const seen = layColours(settings, drawn, fitOf, height);
            stackUp(follows?.stacked ? seen || [...drawn] : [], cropOf, size, sharp(height));
            drawBehind(settings, seen || [...drawn], width, height);
            if (kept && order && [...drawn.keys()].every(ready)) { kept.remove(); kept = null; }
            if (order === 1) { shown = [...drawn.keys()][0]; shownFrame = drawn.get(shown).frame || null; }
            else if (!order) shown = null;
            drawLook(settings, width, cover, Boolean(seen));
        }

        /** The blurred copy of the picture that fills the frame around it. */
        function drawBehind(settings, drawn, width, height) {
            const on = settings.fit === 'blur' && drawn.length > 0 && width > 0;
            if (!behind) {
                if (!on) return;
                behind = {canvas: make('canvas', 'clipBehind'), small: document.createElement('canvas')};
                frame.prepend(behind.canvas);
            }
            if (behind.canvas.hidden !== !on) behind.canvas.hidden = !on;
            if (!on) return;
            const full = fullWidth(settings), wide = Math.round(full / BEHIND_SCALE), high = Math.round(full * height / width / BEHIND_SCALE), edge = BEHIND_EDGE, {canvas, small} = behind;
            for (const [node, extra] of [[canvas, 0], [small, edge * 2]]) if (node.width !== wide + extra || node.height !== high + extra) { node.width = wide + extra; node.height = high + extra; }
            const draft = small.getContext('2d'), final = canvas.getContext('2d');
            let some = false;
            for (const [node, look] of drawn) {
                const own = {IMG: [node.naturalWidth, node.naturalHeight], CANVAS: [node.width, node.height]}[node.tagName] || [node.videoWidth, node.videoHeight];
                if (node.tagName !== 'CANVAS' && !ready(node) || !own[0]) continue;
                const scale = Math.max(wide / own[0], high / own[1]), part = [wide / scale, high / scale];
                draft.globalAlpha = some ? Number(look.opacity ?? 1) : 1;
                draft.drawImage(node, (own[0] - part[0]) / 2, (own[1] - part[1]) / 2, ...part, edge, edge, wide, high);
                some = true;
            }
            if (!some) return;  // the last one stays until the next picture is there
            draft.globalAlpha = 1;
            // The rows at the rim go on outside the frame, so that the blur does not darken towards it.
            draft.drawImage(small, edge, edge, wide, 1, edge, 0, wide, edge); draft.drawImage(small, edge, edge + high - 1, wide, 1, edge, edge + high, wide, edge);
            draft.drawImage(small, edge, 0, 1, high + edge * 2, 0, 0, edge, high + edge * 2); draft.drawImage(small, edge + wide - 1, 0, 1, high + edge * 2, edge + wide, 0, edge, high + edge * 2);
            final.filter = `blur(${BEHIND_BLUR}px)`;
            final.drawImage(small, -edge, -edge);
        }

        /** The table for a clip, or null when nothing changes its colours in a way that needs one. */
        function tableFor(settings, match) {
            if (!Colour || !settings.grade && !filter && !match) return null;
            const key = [match, tone(settings), settings.grade, filter?.name].join('|');
            if (!tables.has(key)) {
                if (tables.size > 40) tables.clear();
                tables.set(key, Colour.table({match, tone: tone(settings), grade: Colour.parse(settings.grade), filter: filter?.table, offset: filter?.offset}));
            }
            return tables.get(key);
        }
        const hidePainters = keep => { for (const [node, painter] of painters) if (!keep.has(node) && !painter.canvas.hidden) painter.canvas.hidden = true; };
        function painterFor(node, place) {
            if (!painters.has(node)) {
                const painter = Colour.painter();
                if (!painter) return null;
                painter.canvas.className = 'clip';
                place(painter.canvas);
                painters.set(node, painter);
            }
            return painters.get(node);
        }
        const sharp = height => height * Math.min(2, window.devicePixelRatio || 1);
        const hexOf = colour => '#' + colour.map(value => Math.round(value * 255).toString(16).padStart(2, '0')).join('');
        const through = (table, colour) => (/^#[0-9a-f]{6}$/i.test(colour) ? hexOf(Colour.read(table, [1, 3, 5].map(at => parseInt(colour.slice(at, at + 2), 16) / 255))) : colour);

        /**
         * Show the clips with their colour table: a canvas takes the place of each clip that is seen. Returns those canvases with
         * how each is seen, or null when no table is needed, and then the clips show as they are.
         */
        function layColours(settings, drawn, fitOf, height) {
            const matches = new Map([...drawn.keys()].map(node => [node, plan.clips.find((clip, index) => clip.match && (seats.some(seat => seat.node === node && seat.key === index) || pictures.get(clip.file) === node))?.match || null]));
            const withPerson = new Set([...drawn.keys()].filter(node => clipOf(node)?.person));
            const plain = tableFor(settings, null) || ([...matches.values()].some(Boolean) || withPerson.size ? tableFor({...settings}, [1000, 1000, 1000, 0, 0, 0]) : null);
            if (!plain || !drawn.size) { hidePainters(new Map()); hideCutters(new Set()); return null; }
            const clarity = (Colour.parse(settings.grade).clarity || 0) * 0.006, seen = [], bars = settings.fit === 'fit' ? {backgroundColor: through(plain, settings.color)} : {};
            for (const [node, look] of drawn) {
                const painter = painterFor(node, canvas => node.after(canvas));
                if (!painter || !painter.draw(node, tableFor(settings, matches.get(node)) || plain, clarity, sharp(height), withPerson.has(node))) { if (painter) painter.canvas.hidden = true; seen.push([node, look]); continue; }
                const fits = fitOf(node);
                painter.canvas.hidden = false;
                painter.canvas.shows = node;
                style(painter.canvas, {...fits, ...bars, opacity: String(look.opacity ?? 1), transform: look.transform || '', transformOrigin: look.origin || '', clipPath: look.clip || '', zIndex: node.style.zIndex});
                style(node, {opacity: '0.001'});  // it goes on playing under its canvas
                if (withPerson.has(node)) cutOut(node, tableFor(settings, matches.get(node)) || plain, clarity, sharp(height), {...fits, backgroundColor: 'transparent', opacity: String(look.opacity ?? 1), transform: look.transform || '', transformOrigin: look.origin || '', clipPath: look.clip || '', zIndex: node.style.zIndex});
                seen.push([painter.canvas, look]);
            }
            hidePainters(drawn);
            hideCutters(withPerson);
            return seen;
        }

        const clipOf = node => plan.clips.find((clip, index) => seats.some(seat => seat.node === node && seat.key === index) || clip.kind === 'image' && pictures.get(clip.file) === node);
        const hideCutters = keep => {
            for (const [node, cutter] of cutters) if (!keep.has(node) && !cutter.canvas.hidden) cutter.canvas.hidden = true;
            if (host.person && host.person.hidden !== !keep.size) host.person.hidden = !keep.size;
        };
        /** The person of a clip once more, in the same place and the same colours, over the words. */
        function cutOut(node, table, clarity, tall, look) {
            if (!over) return;
            if (!cutters.has(node)) {
                const cutter = Colour.painter(true);
                if (!cutter) return;
                cutter.canvas.className = 'clip';
                over.append(cutter.canvas);
                cutters.set(node, cutter);
            }
            const cutter = cutters.get(node), drawn = cutter.draw(node, table, clarity, tall, true);
            cutter.canvas.hidden = !drawn;
            cutter.canvas.shows = node;
            style(cutter.canvas, look);
        }

        /** Two people, one above the other: each clip that is seen, and the person who is cut out of it, is drawn twice on a canvas in its place. */
        function stackUp(seen, cropOf, size, tall) {
            const all = [...seen.map(([node]) => node), ...(seen.length ? [...cutters.values()].map(one => one.canvas).filter(canvas => !canvas.hidden) : [])], high = Math.min(size[1], Math.max(360, Math.round(tall)));
            for (const [node, canvas] of stacks) {
                if (!node.isConnected && node.isConnected !== undefined) { canvas.remove(); stacks.delete(node); }
                else if (!all.includes(node) && !canvas.hidden) canvas.hidden = true;
            }
            for (const node of all) {
                const own = {IMG: [node.naturalWidth, node.naturalHeight], CANVAS: [node.width, node.height]}[node.tagName] || [node.videoWidth, node.videoHeight], cut = !seen.some(([one]) => one === node);
                if (!own[0] || node.tagName !== 'CANVAS' && !ready(node)) continue;
                if (!stacks.has(node)) { const canvas = make('canvas', 'clip'); node.after(canvas); stacks.set(node, canvas); }
                const canvas = stacks.get(node), wide = Math.round(high * size[0] / size[1]), at = cropOf(node.shows || node);
                if (canvas.width !== wide || canvas.height !== high) { canvas.width = wide; canvas.height = high; }
                Crop.stack(canvas, node, own, at?.crop, at?.second, size, cut ? '' : '#23232a');
                canvas.hidden = false;
                style(canvas, {opacity: node.style.opacity, transform: node.style.transform, clipPath: node.style.clipPath, zIndex: node.style.zIndex});
                style(node, {opacity: '0.001'});  // it goes on playing under its canvas
            }
        }

        /** The finished video of a project that has not been changed, with the filter that was chosen since. */
        function colourFinished() {
            const table = filter && tableFor({}, null), painter = table && painterFor(element, canvas => { canvas.className = 'finishedColours'; element.after(canvas); });
            const on = Boolean(painter && painter.draw(element, table, 0, sharp(element.clientHeight)));
            hidePainters(new Map(on ? [[element, 1]] : []));
            if (on) { painter.canvas.hidden = false; style(painter.canvas, {filter: element.style.filter, transform: element.style.transform, borderRadius: element.style.borderRadius}); }
        }

        /** The look that all clips share: slow zoom, colours, blur, darkness, tint and the fade at each end of the video. */
        function drawLook(settings, width, cover, tabled) {
            const number = key => Number(settings[key]) || 0, colours = tabled ? '' : tone(settings);
            const moves = number('keyframe_end_x') !== number('x') || number('keyframe_end_y') !== number('y'), done = plan.total ? within(time / plan.total, 0, 1) : 0;
            const zoom = number('zoom') || moves ? 1 + Math.max(number('zoom'), moves ? 0.04 : 0) * done : 1, along = (from, to) => number(from) + (number(to) - number(from)) * done;
            style(frame, {backgroundColor: cover || (tabled ? through(tableFor(settings, null) || tableFor(settings, [1000, 1000, 1000, 0, 0, 0]), settings.color || '#000000') : settings.color) || '#000', filter: filterBy('clipTone', colours),
                          transform: zoom === 1 ? '' : `scale(${zoom.toFixed(5)})`, transformOrigin: `${along('x', 'keyframe_end_x')}% ${along('y', 'keyframe_end_y')}%`});
            const blur = number('blur') * width / fullWidth(settings);
            const haze = [...(blur ? [`blur(${blur.toFixed(2)}px)`] : []), filterBy('clipShading', shading(settings))].filter(Boolean).join(' ');
            style(shade, {backdropFilter: haze, display: haze ? '' : 'none'});
            const open = Math.min(number('transition_in') ? time / number('transition_in') : 1, number('transition_out') ? (plan.total - time) / number('transition_out') : 1);
            style(curtain, {opacity: String(within(1 - open, 0, 1)), display: open < 1 ? '' : 'none'});
            if (over && !host.person.hidden) {
                style(over, {transform: frame.style.transform, transformOrigin: frame.style.transformOrigin});
                style(host.person, {filter: [effects.style.filter, haze, open < 1 ? `brightness(${within(open, 0, 1).toFixed(3)})` : ''].filter(Boolean).join(' '), transform: effects.style.transform, borderRadius: effects.style.borderRadius});
            }
        }

        /** Play the main sound. */
        function playSound(settings) {
            const {sound} = plan, index = indexAt(sound, time), next = sound.findIndex(piece => piece.start > time), needed = new Set();
            if (index >= 0) needed.add(index);
            if (next >= 0 && sound[next].start - time < READY_AHEAD) needed.add(next);
            const ends = sound.length ? sound[sound.length - 1].start + sound[sound.length - 1].duration : 0;
            if (index >= 0) {
                const piece = sound[index], second = piece.second + (time - piece.start) * piece.speed, seat = seatFor(voices, index, piece, second, 'audio', needed);
                if (seat) {
                    const {node} = seat;
                    const off = Math.abs(node.currentTime - second), speed = within(rate * piece.speed, 0.1, 8);
                    if (node.playbackRate !== speed) node.playbackRate = speed;
                    if ((node.paused || !rolling ? off > IN_STEP : off > OFF_PLAYING) && !node.seeking) set(node, second);
                    loud(node, mainLoudness(settings, time, sound[0].start, ends) * (settings.volume_line && Sound ? Sound.lineAt(Sound.parse(settings.volume_line), second * 1000) : 1));
                    if (rolling) start(node); else stop(node);
                }
            }
            if (needed.has(next)) {
                const piece = sound[next], seat = seatFor(voices, next, piece, piece.second, 'audio', needed);
                if (seat) {
                    runUp(seat.node, piece);
                }
            }
            for (const seat of voices) if (!needed.has(seat.key) || seat.file !== sound[seat.key].file) stop(seat.node);
        }

        /** Let the main sound come from the file with its effects, or from its own file when there is none. */
        function dress() {
            for (const piece of plan.sound) piece.file = heldFile || piece.plain;
        }

        /** Move the time on. The main sound leads it, so that what is seen follows what is heard. */
        function advance() {
            const moment = now(), passed = Math.min(1, (moment - last) / 1000) * rate;
            last = moment;
            if (!rolling) return;
            const index = indexAt(plan.sound, time), voice = index >= 0 ? voices.find(seat => seat.key === index && seat.file === plan.sound[index].file)?.node : null;
            if (voice && !voice.error) {
                if (voice.paused || voice.seeking || voice.readyState < 3) {
                    waiting = waiting || moment;
                    if (moment - waiting < LONGEST_WAIT) return;  // it is still loading: wait for it, as a <video> does
                    time += passed;
                } else {
                    const piece = plan.sound[index], ahead = piece.start + (voice.currentTime - piece.second) / piece.speed - (time + passed);
                    waiting = 0;
                    // Never backwards: at a cut that would bring the clip before it back for a moment.
                    time += Math.max(passed / 4, passed + (Math.abs(ahead) > OFF_PLAYING ? 0 : within(ahead * 0.2, -passed, passed)));
                }
            } else { waiting = 0; time += passed; }
            if (time >= plan.total) { time = plan.total; api.pause(); tell('ended'); }
        }

        function tick() {
            if (!live) { colourFinished(); return; }
            advance();
            const settings = host.settings();
            playSound(settings);
            drawPicture(settings);
            if (seeking && ![...seats, ...voices].some(seat => seat.node.seeking)) { seeking = false; tell('seeked'); }
            if (rolling && now() - told > 100) { told = now(); tell('timeupdate'); }
        }
        // A window in the background draws nothing, but the sound still has to change from piece to piece.
        setInterval(() => { if (live && rolling && document.hidden) tick(); }, 250);

        function drop(node) {
            for (const [shown, canvas] of stacks) if (shown === node || shown.shows === node) { canvas.remove(); stacks.delete(shown); }
            for (const all of [painters, cutters]) { all.get(node)?.free(); all.delete(node); }
        }

        const api = {
            get live() { return live; },
            get currentTime() { return live ? time : element.currentTime; },
            set currentTime(value) {
                if (!live) { element.currentTime = value; return; }
                time = within(Number(value) || 0, 0, plan.total); waiting = 0; seeking = true;
                tell('seeking');
            },
            get duration() { return live ? plan.total : element.duration; },
            get paused() { return live ? !rolling : element.paused; },
            get seeking() { return live ? seeking : element.seeking; },
            get playbackRate() { return live ? rate : element.playbackRate; },
            set playbackRate(value) { rate = Number(value) || 1; if (live) tell('ratechange'); else element.playbackRate = value; },
            get volume() { return live ? 1 : element.volume; },
            set volume(value) { if (!live) element.volume = value; },
            get style() { return live ? effects.style : element.style; },
            addEventListener(type, listener) { listeners.set(type, [...(listeners.get(type) || []), listener]); },
            play() {
                if (!live) return element.play();
                if (rolling) return Promise.resolve();
                if (time >= plan.total - 0.05) time = 0;
                rolling = true; last = now(); waiting = 0;
                context?.resume?.();
                tell('play');
                return Promise.resolve();
            },
            pause() {
                if (!live) { element.pause(); return; }
                if (!rolling) return;
                rolling = false;
                for (const seat of [...seats, ...voices]) stop(seat.node);
                tell('pause');
            },
            /** Show a project: its finished file at `url`, or its clips when there is none. The red line stays where it is. */
            show(project, url) {
                const at = api.currentTime || 0;
                if (!project.live) {
                    if (live) { api.pause(); api.empty(); }
                    if (element.getAttribute('src') !== url) element.src = url;
                    return;
                }
                if (!live) {
                    const going = !element.paused;
                    element.pause();
                    if (!frame) build();
                    keepPicture();
                    element.removeAttribute?.('src'); element.load?.();
                    live = true; rate = Number(element.playbackRate) || 1;
                    rolling = going; last = now(); waiting = 0;  // what was playing goes on
                }
                element.hidden = true; holder.hidden = false;
                plan = arrange(project, Boolean(host.behind?.()));
                for (const piece of plan.sound) piece.plain = piece.file;
                dress();
                for (const seat of [...seats, ...voices]) seat.key = null;  // the clips have new numbers; an element is found again by its file
                looked = null;
                time = Math.min(at, plan.total);
                const files = new Set(plan.clips.map(clip => clip.file));
                for (const [file, node] of pictures) if (!files.has(file)) { drop(node); node.remove(); pictures.delete(file); }
            },
            /** Leave the project that was shown. */
            empty() {
                if (!live) { element.pause(); return; }
                api.pause();
                for (const seat of [...seats, ...voices]) { seat.node.removeAttribute('src'); seat.node.load?.(); seat.node.remove(); }
                for (const node of [...painters.keys()]) drop(node);
                for (const node of pictures.values()) node.remove();
                kept?.remove(); kept = null;
                seats.length = voices.length = 0; pictures.clear();
                live = false; time = 0; shown = looked = null;
                if (host.person) host.person.hidden = true;
                element.hidden = false; holder.hidden = true;
            },
            /** The file that holds the main sound with its effects, or null for the plain sound. It takes over where the other one is. */
            get soundFile() { return heldFile; },
            set soundFile(file) { if (heldFile !== (file || null)) { heldFile = file || null; dress(); } },
            /** The pieces of the main sound as they play. */
            get pieces() { return plan.sound; },
            /** The chosen filter as {name, table, offset}, or null. */
            set filter(chosen) { filter = chosen || null; },
            /** The picture that is seen now, before its colours are changed, or null. */
            get node() { return live ? shown : element; },
            /** The clip at the red line: the file whose pictures it shows and the second of it, or null. */
            get film() {
                const clip = live ? plan.clips[indexAt(plan.clips, Math.min(time, plan.total - 0.001))] : null;
                return clip?.film ? {file: clip.film.file, second: secondAt(clip, time, plan.repeats) + clip.film.begin} : null;
            },
            /** How much of a part of the stage the person covers now, from 0 to 1, or null when that cannot be told. `part` is {left, top, right, bottom} in the window. */
            covers(part) {
                const cutter = [...cutters.values()].find(one => !one.canvas.hidden);
                if (!live || !cutter || host.person.hidden) return null;
                const own = stacks.get(cutter.canvas) || cutter.canvas, box = own.getBoundingClientRect(), fit = own.style.objectFit === 'contain' ? Math.min : Math.max;
                const scale = fit(box.width / own.width, box.height / own.height), [x, y] = (own.style.objectPosition || '50% 50%').split(' ').map(value => parseFloat(value) / 100);
                const left = box.left + (box.width - own.width * scale) * x, top = box.top + (box.height - own.height * scale) * y, small = document.createElement('canvas');
                [small.width, small.height] = [48, 16];
                const paint = small.getContext('2d', {willReadFrequently: true});
                paint.drawImage(own, (part.left - left) / scale, (part.top - top) / scale, (part.right - part.left) / scale, (part.bottom - part.top) / scale, 0, 0, 48, 16);
                const seen = paint.getImageData(0, 0, 48, 16).data;
                let sum = 0;
                for (let at = 3; at < seen.length; at += 4) sum += seen[at];
                return sum / 255 / 768;
            },
            /** Show a clip with another framing before the app has it. `of` is how many clips there are before they repeat. */
            framed(number, of, frame) {
                plan.clips.forEach((clip, index) => { if (index % of === number) { if (clip.own === undefined) clip.own = clip.frame; clip.frame = frame === undefined ? clip.own : frame; } });
            },
            /** How large the picture at the red line is when it just fills the frame or fits in it, and the frame, in pixels of the export. */
            fitting() {
                const settings = host.settings(), node = live ? shown : null, own = node && (node.tagName === 'IMG' ? [node.naturalWidth, node.naturalHeight] : [node.videoWidth, node.videoHeight]);
                if (!own?.[0]) return null;
                const wide = fullWidth(settings), box = [wide, wide * holder.clientHeight / (holder.clientWidth || 1)], follows = Crop && host.crop?.(settings);
                const scale = Math[settings.fit === 'fill' ? 'max' : 'min'](box[0] / own[0], box[1] / own[1]);
                return {frame: box, picture: follows ? box : own.map(side => side * scale)};
            },
            /** Show one second of a clip's file while one of its ends is dragged, or with nothing the video again. */
            look(clip) { looked = clip || null; },
            loud, tick,
        };
        return api;
    }

    return {mount, arrange, betterCopy, indexAt, secondAt, roundabout, overlap, change, enlarged, dip, tone, shading, mainLoudness, clipLoudness, musicUnder};
})();
if (typeof module !== 'undefined' && module.exports) module.exports = CaptionPlayer;
