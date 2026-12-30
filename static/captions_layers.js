/* What lies on top of the picture in the Captions Studio preview: where each thing sits and how it
   looks at one moment. Only sums live here, no page elements, so the same numbers can be tested
   without a window. The export does the matching sums in caption_layers.py and composition_render.py,
   and tests/fixtures/layer_examples.json holds the answers both sides must give. */
const CaptionLayers = (() => {
    /* Layers: pictures and videos on top of the main video. A layer holds numbers that do not depend
       on the size of the stage: its centre and width as shares of the frame, the share cut from each
       side, how far it is turned, when it starts, how long it stays and which second of its clip it
       starts from. A layer is cut first, then mirrored, then turned round its middle. */

    // Each number a layer holds: the lowest and highest value it can take, and its value when it is missing.
    const LAYER_LIMITS = {
        start: [0, 7200, 0], duration: [0.1, 7200, 4], source_start: [0, 7200, 0],
        x: [-50, 150, 50], y: [-50, 150, 50], width: [1, 400, 40],
        crop_left: [0, 95, 0], crop_right: [0, 95, 0], crop_top: [0, 95, 0], crop_bottom: [0, 95, 0],
        opacity: [0, 1, 1], fade_in: [0, 60, 0], fade_out: [0, 60, 0],
        rotation: [-180, 180, 0],  // degrees, clockwise
        volume: [0, 1, 1],
        height: [1, 400, 20],  // of a blur box, in % of the frame's height
        radius: [0, 100, 0],   // how round the corners are; at 100 a square is a circle
        border: [0, 10, 0],    // drawn inside the edge, in % of the frame's width
        shadow: [0, 100, 0],
        brightness: [0, 2, 1], contrast: [0, 2, 1], saturation: [0, 2, 1],
        blur: [1, 100, 40],    // of a blur box
        key_strength: [1, 100, 40], key_soft: [0, 100, 20],  // how much is taken away with the key colour, and how soft the edge is
        speed: [0.25, 4, 1],  // of a clip or a sound
        enter_time: [0.1, 5, 0.4], leave_time: [0.1, 5, 0.4],
    };
    const MOVES = ['none', 'left', 'right', 'top', 'bottom', 'pop', 'zoom'];  // slides from a side of the frame, or grows
    // A layer that moves has points: where it is at some moments, counted from its start. Between two points it glides.
    const PLACE = ['x', 'y', 'width', 'rotation'];
    const MOST_POINTS = 40;
    const POP = 1.70158;  // how far a pop goes beyond its size before it settles
    // Words a layer holds: what they may be, and the one it has when it is missing.
    const LAYER_CHOICES = {
        filter: [['none', 'bw', 'sepia', 'vintage', 'cyberpunk', 'warm', 'cool', 'dramatic', 'dreamy', 'beauty', 'vhs', 'teal_orange', 'vaporwave', 'bling', 'fisheye', 'noir'], 'none'],
        blend: [['normal', 'screen', 'multiply', 'overlay'], 'normal'],
        enter: [MOVES, 'none'], leave: [MOVES, 'none'],
        audio_effect: [['none', 'echo', 'concert_hall', 'studio_vocal', 'lofi_radio', 'bass_boost', 'chorus', 'slowed_reverb', 'nightcore', 'vocal_remover'], 'none'],
    };
    const LAYER_COLOURS = {border_color: '#ffffff', key_color: '#00ff00'};
    // A layer's shadow, in shares of the frame's width: how soft it is and how far down it falls. Then how dark it is at 100.
    const SHADOW_SOFT = 0.012, SHADOW_FALL = 0.008, SHADOW_DARKEST = 0.8;
    const FOLLOWED_BLUR = 0.22;   // and over something it follows, as a share of its own largest width
    const BLUR_STRONGEST = 0.05;  // how soft a blur box is at 100, as a share of the frame's width
    const LAYER_SWITCHES = {loop: false, hidden: false, locked: false, mirror: false, muted: true, key: false, behind: false, noise_cancel: false, voice_isolation: false};
    const MOST_LAYERS = 40, MOST_VIDEOS_AT_ONCE = 4;
    const SHORTEST = 0.1;  // the shortest time a layer can stay
    const MOST_CROPPED = 95;  // the two sides together never cut more than this share, so something is always left
    const CORNER_WIDTH = 30, CORNER_MARGIN = 4;  // a layer sent to a corner: its width and its distance from the edges, in % of the frame's width
    const thousandth = value => Math.round(value * 1000) / 1000;
    const tenth = value => Math.round(value * 10) / 10;
    const between = (value, low, high) => Math.max(low, Math.min(high, value));

    /** A layer with every value it may have left out. */
    function fullLayer(layer) {
        const full = {...LAYER_SWITCHES, ...LAYER_COLOURS, ...Object.fromEntries(Object.entries(LAYER_CHOICES).map(([key, [, missing]]) => [key, missing])), points: [], ...layer};
        for (const [key, [, , missing]] of Object.entries(LAYER_LIMITS)) if (full[key] === undefined) full[key] = missing;
        return full;
    }

    /** What a layer shows. A blur box has no file; it counts as a picture with the shape of the box. */
    function layerFile(layer, media, frameWidth, frameHeight) {
        return layer.kind === 'blur' ? {kind: 'image', width: frameWidth * layer.width, height: frameHeight * layer.height} : media[layer.media];
    }

    /** The radius of a layer's rounded corners, in the pixels of `box`. */
    const layerCorner = (layer, box) => layer.radius / 100 * Math.min(box.width, box.height) / 2;

    /**
     * How a layer's key colour (a green screen, say) is taken away, or null. `tint` is a strong colour's U and V as video holds
     * them, `near` and `soft` are distances from 0 to 1, and `spill` names the screen's light that is taken off what stays.
     */
    function layerKey(layer) {
        if (!layer.key) return null;
        const colour = [1, 3, 5].map(at => parseInt(layer.key_color.slice(at, at + 2), 16)), [red, green, blue] = colour;
        const tint = [-0.14822 * red - 0.29099 * green + 0.43922 * blue, 0.43922 * red - 0.36779 * green - 0.07143 * blue].map(value => Math.floor(value + 128.5));
        const fourth = value => Math.round(value * 10000) / 10000;
        return {colour, tint: Math.max(...colour) - Math.min(...colour) > 60 ? tint : null,
                near: fourth(layer.key_strength / 100 * 0.4), soft: fourth(layer.key_soft / 100 * 0.3),
                spill: green > Math.max(red, blue) + 40 ? 'green' : blue > Math.max(red, green) + 40 ? 'blue' : null};
    }

    /** A layer's shadow on a stage of this width: how soft and dark it is, and where it lies along the layer's own sides, so that it falls straight down. */
    function layerShadow(layer, stageWidth) {
        const {x, y} = alongLayer(0, stageWidth * SHADOW_FALL, layer.rotation);
        return {x, y, soft: stageWidth * SHADOW_SOFT, dark: layer.shadow / 100 * SHADOW_DARKEST};
    }

    /** How soft a blur box makes what lies under it, in stage pixels. */
    function layerBlur(layer, stageWidth) {
        const path = trackOf(layer);
        // Over something large that it follows it is stronger: a large face can be told through a blur that hides a small one.
        return layer.blur / 100 * stageWidth * Math.max(BLUR_STRONGEST, path ? Math.max(...path.size) * layer.follow.size / 100 * FOLLOWED_BLUR : 0);
    }

    /** The part of a layer that is seen, on a stage of this size, in stage pixels. */
    function layerBox(layer, media, stageWidth, stageHeight) {
        const seenAcross = 1 - (layer.crop_left + layer.crop_right) / 100;
        const seenDown = 1 - (layer.crop_top + layer.crop_bottom) / 100;
        const width = stageWidth * layer.width / 100;
        const height = width * (media.height * seenDown) / (media.width * seenAcross);
        return {left: stageWidth * layer.x / 100 - width / 2, top: stageHeight * layer.y / 100 - height / 2, width, height};
    }

    /** The upright box that holds a box once it is turned round its middle. */
    function turnedBox(box, degrees) {
        const angle = degrees * Math.PI / 180, across = Math.abs(Math.cos(angle)), down = Math.abs(Math.sin(angle));
        const width = box.width * across + box.height * down, height = box.width * down + box.height * across;
        return {left: box.left + (box.width - width) / 2, top: box.top + (box.height - height) / 2, width, height};
    }

    /** A move along a turned layer's own sides, as a move across and down the stage. */
    function alongStage(across, down, degrees) {
        const angle = degrees * Math.PI / 180;
        return {x: across * Math.cos(angle) - down * Math.sin(angle), y: across * Math.sin(angle) + down * Math.cos(angle)};
    }

    /** A move across and down the stage, as a move along a turned layer's own sides. */
    const alongLayer = (x, y, degrees) => alongStage(x, y, -degrees);

    /**
     * Cut more or less from one side of a layer, as when that side of its frame is dragged by `shift`
     * stage pixels along the layer's own sides (to the right or down counts as more). `side` is the side
     * as it is seen, so on a mirrored layer the left side cuts the right of the file. The picture
     * itself stays where it is: only what is seen of it changes. Returns the values that change.
     */
    function layerCropped(layer, media, stageWidth, stageHeight, side, shift) {
        const box = layerBox(layer, media, stageWidth, stageHeight), flat = side === 'left' || side === 'right';
        const first = side === 'left' || side === 'top';  // the side a larger cut moves to the right, or down
        const cut = flat ? `crop_${layer.mirror === (side === 'left') ? 'right' : 'left'}` : `crop_${side}`;
        const other = flat ? (cut === 'crop_left' ? 'crop_right' : 'crop_left') : (cut === 'crop_top' ? 'crop_bottom' : 'crop_top');
        const whole = flat ? box.width / (1 - (layer.crop_left + layer.crop_right) / 100) : box.height / (1 - (layer.crop_top + layer.crop_bottom) / 100);
        const wanted = layer[cut] + (first ? shift : -shift) / whole * 100;
        const value = tenth(between(wanted, 0, MOST_CROPPED - layer[other]));
        const edge = (value - layer[cut]) * whole / 100 * (first ? 1 : -1);  // how far the dragged side really went
        const middle = alongStage(flat ? edge / 2 : 0, flat ? 0 : edge / 2, layer.rotation);
        const changed = {[cut]: value, x: layer.x + middle.x / stageWidth * 100, y: layer.y + middle.y / stageHeight * 100};
        if (flat) changed.width = (box.width + (first ? -edge : edge)) / stageWidth * 100;
        return changed;
    }

    /**
     * Make a layer fill one part of the frame exactly, the way a photo fills a frame: upright, with
     * the same amount cut from two opposite sides when its shape differs. `part` is in shares of
     * the frame: {left, top, width, height}. Returns the values that change.
     */
    function layerFilling(media, frameWidth, frameHeight, part) {
        const shape = (frameWidth * part.width) / (frameHeight * part.height), own = media.width / media.height;
        const sides = between((1 - shape / own) * 50, 0, MOST_CROPPED / 2), ends = between((1 - own / shape) * 50, 0, MOST_CROPPED / 2);
        return {x: (part.left + part.width / 2) * 100, y: (part.top + part.height / 2) * 100, width: part.width * 100, rotation: 0,
                crop_left: thousandth(sides), crop_right: thousandth(sides), crop_top: thousandth(ends), crop_bottom: thousandth(ends)};
    }

    /** Where a layer goes when it is sent to a corner ('ne', 'se', 'sw' or 'nw'): small, a little in from both edges. */
    function layerInCorner(layer, media, frameWidth, frameHeight, corner) {
        const small = {...layer, width: Math.min(layer.width, CORNER_WIDTH)};
        const holds = turnedBox(layerBox(small, media, frameWidth, frameHeight), layer.rotation), margin = frameWidth * CORNER_MARGIN / 100;
        const across = corner.includes('w') ? margin + holds.width / 2 : frameWidth - margin - holds.width / 2;
        const down = corner.includes('n') ? margin + holds.height / 2 : frameHeight - margin - holds.height / 2;
        return {width: small.width, x: tenth(across / frameWidth * 100), y: tenth(down / frameHeight * 100)};
    }

    /**
     * The two layers a layer becomes when it is split at `time`, or null when that moment is not inside it.
     * The second one is given `id`; a clip goes on from the second it had reached, and neither part
     * fades at the cut.
     */
    function layerSplit(layer, media, time, id) {
        const at = thousandth(time), end = thousandth(layer.start + layer.duration);
        if (at < layer.start + SHORTEST || at > end - SHORTEST) return null;
        const first = {...layer, duration: thousandth(at - layer.start), fade_out: 0};
        const second = {...layer, id, start: at, duration: thousandth(end - at), fade_in: 0};
        if (media.kind !== 'image') {
            const reached = layer.source_start + (at - layer.start) * layer.speed;
            second.source_start = thousandth(layer.loop ? reached % media.duration : reached);
        }
        second.points = shiftedPoints(layer, at - layer.start);
        first.fade_in = Math.min(first.fade_in, first.duration);
        second.fade_out = Math.min(second.fade_out, second.duration);
        return [first, second];
    }

    /** A layer's points when it starts `seconds` later: they stay with the moments they were set on. */
    const shiftedPoints = (layer, seconds) => layer.points.map(point => ({...point, t: thousandth(point.t - seconds)}));

    /** The points a layer glides through, with angles that never go the long way round. A layer that stays has one. */
    function layerPath(layer) {
        const points = [];
        for (const point of layer.points.length ? layer.points : [{t: 0, ...Object.fromEntries(PLACE.map(key => [key, layer[key]]))}]) {
            const before = points.at(-1)?.rotation;
            points.push(before === undefined ? point : {...point, rotation: before + (((point.rotation - before + 180) % 360) + 360) % 360 - 180});
        }
        return points;
    }

    /** The tracks that layers follow (face_track.py), by the name of their file, once the page has them. */
    const tracks = new Map();
    const trackOf = layer => layer.follow ? tracks.get(layer.follow.track) : undefined;

    /** Where a layer that follows something is at a time, or null when the thing is not there. As `followed` in caption_layers.py. */
    function followed(layer, path, time) {
        const {follow} = layer, last = path.x.length - 1, both = path.also || {}, at = between((time - follow.since) * path.rate, 0, last);
        let number = Math.min(last, Math.floor(at + 1e-6)), share = Math.max(0, at - number);
        if (number < last && (path.cuts.includes(number + 1) && !(covers(layer, path) && both[number] && both[number + 1]) || !path.size[number] || !path.size[number + 1])) { number += share >= 0.75 ? 1 : 0; share = 0; }  // it jumps at a cut
        if (!path.size[number]) return null;
        const here = picturePlace(layer, path, number), there = picturePlace(layer, path, Math.min(last, number + 1));
        return Object.fromEntries(PLACE.map(key => [key, here[key] + (there[key] - here[key]) * share]));
    }
    /** How high a blur box is for its width, both in pixels. Other layers count as squares, as in the export, which does not know their shape here. */
    const tall = (layer, path) => layer.kind === 'blur' && layer.height ? layer.height / layer.width / path.shape : 1;
    /** Whether a layer hides the thing it follows, and does not lie beside it, as a hat does. As `covers` in caption_layers.py. */
    function covers(layer, path) {
        const across = Math.abs(layer.follow.across), down = Math.abs(layer.follow.down), {size} = layer.follow;
        if (layer.kind === 'blur') return across < (size + 1) / 2 && down < (size * tall(layer, path) + 1) / 2;
        return Math.max(across, down) <= Math.max(0.5, (size - 1) / 2);
    }
    /** Where it is on one picture of the track. While one clip changes into the next the thing can be at two places (`also`), and a layer that
     *  covers it covers both. As `_picture_place` in caption_layers.py. */
    function picturePlace(layer, path, number) {
        const {follow, rotation} = layer, lies = (x, y, size) => [x + follow.across * size, y + follow.down * size * path.shape, size * follow.size];
        const [x, y, width] = lies(path.x[number], path.y[number], path.size[number]), other = covers(layer, path) && path.also?.[number];
        const place = {x, y, width, rotation: rotation + (follow.turns ? path.turn[number] : 0)};
        if (!other) return place;
        // A flat one has to grow more to reach up or down.
        const [across, down, wide] = lies(...other), apart = Math.hypot(across - x, (down - y) / path.shape / Math.min(1, tall(layer, path))), inside = apart + Math.min(wide, place.width) / 2 <= Math.max(wide, place.width) / 2;
        const share = inside ? Number(wide > place.width) : 0.5 + (wide - place.width) / 4 / apart;
        return {...place, x: x + (across - x) * share, y: y + (down - y) * share, width: inside ? Math.max(wide, place.width) : apart + (wide + place.width) / 2};
    }

    /** Whether what a layer follows is out of the picture at this time. */
    const goneAt = (layer, time) => { const path = trackOf(layer); return Boolean(path) && !followed(layer, path, time); };

    /** The unsure stretches of what a layer follows, in seconds of the video, and those in which the track has ended or not begun. */
    function unsureAt(layer) {
        const path = trackOf(layer);
        if (!path) return [];
        const {since} = layer.follow, end = layer.start + layer.duration, long = path.x.length / path.rate;
        return [...(layer.start < since - 0.1 ? [[layer.start, since]] : []), ...path.unsure.map(([from, to]) => [from + since, to + since]), ...(end > since + long + 0.1 ? [[since + long, end]] : [])]
            .map(([from, to]) => [Math.max(from, layer.start), Math.min(to, end)]).filter(([from, to]) => to - from > 0.001);
    }

    /** Where a layer is at this time: x, y, width and rotation. It starts and stops gently at each point. */
    function placeAt(layer, time) {
        const path = trackOf(layer);
        if (path) return followed(layer, path, time) || Object.fromEntries(PLACE.map(key => [key, layer[key]]));
        const points = layerPath(layer), at = time - layer.start, place = point => Object.fromEntries(PLACE.map(key => [key, point[key]]));
        if (at <= points[0].t) return place(points[0]);
        for (let number = 1; number < points.length; number++) {
            const before = points[number - 1], after = points[number];
            if (at >= after.t) continue;
            const even = (at - before.t) / (after.t - before.t), share = even * even * (3 - 2 * even);
            return Object.fromEntries(PLACE.map(key => [key, before[key] + (after[key] - before[key]) * share]));
        }
        return place(points.at(-1));
    }

    /** The same, but beside the thing in one clip only, also while two clips change into each other: how it lies beside the thing is read from that. */
    function loneAt(layer, time) {
        const path = trackOf(layer);
        return path && followed(layer, {...path, also: null}, time) || placeAt(layer, time);
    }

    /** The layer as it is at this time, with its place in x, y, width and rotation. */
    function seatedLayer(layer, time) {
        const place = placeAt(layer, time);
        return {...layer, ...place, height: layer.height * place.width / layer.width};
    }

    /** How a layer enters and leaves: for each, its kind, its seconds, and how far away it starts or ends, in stage pixels: where nothing of it is seen. */
    function comesAndGoes(layer, media, stageWidth, stageHeight) {
        const long = side => layer[side] === 'none' ? 0 : layer[side + '_time'];
        const fits = Math.min(1, layer.duration / (long('enter') + long('leave') || 1));
        const move = (side, time) => {
            const there = seatedLayer(layer, time), holds = turnedBox(layerBox(there, media, stageWidth, stageHeight), there.rotation);
            const [x, y] = {left: [-(holds.left + holds.width), 0], right: [stageWidth - holds.left, 0],
                            top: [0, -(holds.top + holds.height)], bottom: [0, stageHeight - holds.top]}[layer[side]] || [0, 0];
            return {kind: layer[side], seconds: long(side) * fits, x, y};
        };
        return {enter: move('enter', layer.start), leave: move('leave', layer.start + layer.duration)};
    }

    /** What a layer's place looks like at this time: its centre in stage pixels, its size against its own width, and its angle. */
    function layerPose(layer, media, stageWidth, stageHeight, time) {
        const place = placeAt(layer, time);
        let x = stageWidth * place.x / 100, y = stageHeight * place.y / 100, scale = place.width / layer.width;
        if (layer.enter !== 'none' || layer.leave !== 'none') {
            const moves = comesAndGoes(layer, media, stageWidth, stageHeight);
            for (const [move, gone] of [[moves.enter, time - layer.start], [moves.leave, layer.start + layer.duration - time]]) {
                if (move.kind === 'none' || gone >= move.seconds) continue;
                const rest = 1 - Math.max(0, gone / move.seconds);  // 1 when it is still away, 0 when it is there
                if (move.kind === 'pop') scale *= Math.max(0, 1 - (POP + 1) * rest ** 3 + POP * rest ** 2);
                else if (move.kind === 'zoom') scale *= 1 - rest ** 3;
                else { x += move.x * rest ** 3; y += move.y * rest ** 3; }
            }
        }
        return {x, y, scale, rotation: place.rotation};
    }

    /** The second whose picture is seen while the video stands at `time`: at its very end that is still the last picture. */
    const drawnSecond = (time, duration) => duration > 0 ? Math.min(time, Math.max(0, duration - 0.002)) : time;

    /** Whether a layer is on screen at this time: from its start up to, but not at, its end. */
    function layerVisible(layer, time) {
        return !layer.hidden && layer.start <= time && time < layer.start + layer.duration && !(layer.follow && goneAt(layer, time));
    }

    /** How far a layer has come in or gone out at this time, from 0 to 1. Its picture and its sound fade alike. */
    function faded(layer, time) {
        let share = 1;
        if (layer.fade_in > 0) share = Math.min(share, (time - layer.start) / layer.fade_in);
        if (layer.fade_out > 0) share = Math.min(share, (layer.start + layer.duration - time) / layer.fade_out);
        return Math.max(0, share);
    }

    /** How solid a layer is at this time, with its fade in and fade out. */
    const layerOpacity = (layer, time) => layer.opacity * faded(layer, time);

    /** Whether a file has sound that a layer can play. */
    const hasSound = media => media.kind === 'audio' || Boolean(media.has_audio);

    /** How loud a layer is at this time, from 0 to 1, with its fade in and fade out. */
    function layerLoudness(layer, media, time) {
        return hasSound(media) && !layer.muted && layerVisible(layer, time) ? layer.volume * faded(layer, time) : 0;
    }

    /** Which second of its clip a video layer shows at this time. */
    function layerMediaTime(layer, media, time) {
        if (media.kind === 'image') return 0;
        const at = layer.source_start + (time - layer.start) * layer.speed;
        return layer.loop ? at % media.duration : Math.min(at, media.duration);
    }

    /** Keep a layer inside the video and inside its own clip. Changes the layer and returns it. */
    function fitLayerTime(layer, media, duration) {
        layer.start = thousandth(Math.min(Math.max(0, layer.start), Math.max(0, duration - SHORTEST)));
        let length = Math.max(SHORTEST, Math.min(layer.duration, duration - layer.start));
        if (media.kind !== 'image') {
            layer.source_start = thousandth(Math.min(layer.source_start, Math.max(0, media.duration - SHORTEST)));
            if (!layer.loop) length = Math.min(length, Math.max(SHORTEST, (media.duration - layer.source_start) / layer.speed));
        } else {
            layer.source_start = 0;
            layer.loop = false;
            layer.speed = 1;
        }
        layer.duration = thousandth(length);
        layer.fade_in = thousandth(Math.min(layer.fade_in, length));
        layer.fade_out = thousandth(Math.min(layer.fade_out, length - layer.fade_in));
        return layer;
    }

    /** The largest number of video layers on screen at the same moment; hidden ones do not count. */
    function mostVideosAtOnce(layers) {
        const changes = [];
        for (const layer of layers) {
            if (layer.kind === 'video' && !layer.hidden) changes.push([layer.start, 1], [thousandth(layer.start + layer.duration), -1]);
        }
        changes.sort((a, b) => a[0] - b[0] || a[1] - b[1]);  // at the same moment an end comes before a start
        let most = 0, playing = 0;
        for (const [, change] of changes) { playing += change; most = Math.max(most, playing); }
        return most;
    }

    return {LAYER_LIMITS, LAYER_SWITCHES, LAYER_CHOICES, LAYER_COLOURS, SHADOW_SOFT, SHADOW_FALL, SHADOW_DARKEST, BLUR_STRONGEST, MOST_LAYERS, MOST_VIDEOS_AT_ONCE, SHORTEST, MOST_CROPPED,
            fullLayer, layerFile, layerCorner, layerKey, layerShadow, layerBlur, layerBox, turnedBox, alongStage, alongLayer, layerCropped, layerFilling, layerInCorner, layerSplit,
            tracks, trackOf, unsureAt, PLACE, MOST_POINTS, shiftedPoints, placeAt, loneAt, seatedLayer, comesAndGoes, layerPose,
            drawnSecond, layerVisible, layerOpacity, hasSound, layerLoudness, layerMediaTime, fitLayerTime, mostVideosAtOnce};
})();
if (typeof module !== 'undefined' && module.exports) module.exports = CaptionLayers;
