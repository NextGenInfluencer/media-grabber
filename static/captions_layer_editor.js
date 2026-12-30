/* Layers in the Captions Studio editor: pictures, videos, texts, stickers and sounds on top of the main video.

   This file shows the layers on the preview, gives each one a row on the timeline and fills the
   Layers panel. It keeps no copy of the project: the editor (captions.js) hands over what it needs
   as `host`, and every sum comes from captions_layers.js, which the export is tested against. So
   what is dragged here is what the exported video shows. */
const CaptionLayerEditor = (() => {
    const Layers = CaptionLayers, Key = CaptionLayerKey;
    const SNAP = 1.5;           // a dragged layer jumps to a guide when it is this near, in % of the frame
    const SLOP = 3;             // a press becomes a drag after this many pixels
    const SNAP_TURN = 3;        // a turned layer stops at every eighth of a turn when it is this many degrees near
    const SNAP_SECONDS = 0.08;  // a dragged block stops at the start or end of another one when it is this near
    const TURN_REACH = 26;      // the handle that turns a layer sits this many pixels above its frame
    const ONE_STEP = 800;       // presses on the arrow keys within this many milliseconds are one undo step
    const TYPING_PAUSE = 300;   // a text is drawn anew when nothing was typed for this many milliseconds
    const NEW_TEXT = T('Your text');
    const NEAR_POINT = 0.05;    // the red line is on a mark when it is this many seconds near it
    const COPY_SHIFT = 3;       // a duplicate lies this much to the right and down, in % of the frame
    const OFF_PLAYING = 0.3;    // a playing video layer jumps to its place when it is this many seconds off
    const IN_STEP = 0.04;       // ... runs a little faster or slower when it is less off than that, and is left alone within one picture
    const OFF_PAUSED = 0.03;    // a paused one is put right when it is about one picture off
    const READY_AHEAD = 1;      // a video layer finds its first picture this long before it starts
    const CAN_BE_A_LAYER = /\.(png|jpe?g|webp|gif|mp4|mov|mkv|webm|avi|m4v|mp3|wav|m4a|flac|ogg)$/i, CLIP = /\.(gif|mp4|mov|mkv|webm|avi|m4v)$/i, CAN_LIE_BEHIND = /\.(png|jpe?g|webp|mp4|mov|mkv|webm|avi|m4v)$/i;
    const TOO_MANY_VIDEOS = T('Up to {count} videos can play at the same moment. Move or shorten one of them.', {count: Layers.MOST_VIDEOS_AT_ONCE});
    const TOO_MANY_LAYERS = T('A project can hold up to {count} layers. Delete one to add another.', {count: Layers.MOST_LAYERS});
    const NOT_A_LAYER = T('A layer can be a picture (PNG, JPG, WebP or GIF), a video (MP4, MOV, MKV, WebM, AVI or M4V) or a sound (MP3, WAV, M4A, FLAC or OGG).');
    // Small line drawings for the buttons beside each timeline row, on a 16 by 16 grid.
    const ICONS = {
        shown: '<path d="M1.5 8S4 3.5 8 3.5 14.5 8 14.5 8 12 12.5 8 12.5 1.5 8 1.5 8Z"/><circle cx="8" cy="8" r="2"/>',
        hidden: '<path d="M1.5 8S4 3.5 8 3.5 14.5 8 14.5 8 12 12.5 8 12.5 1.5 8 1.5 8Z"/><path d="M2.5 13.5l11-11"/>',
        locked: '<rect x="3.5" y="7" width="9" height="6.5" rx="1.5"/><path d="M5.5 7V5a2.5 2.5 0 0 1 5 0v2"/>',
        heard: '<path d="M2.5 6.2v3.6h2.3L8 12.5v-9L4.8 6.2Z"/><path d="M10.3 6a3 3 0 0 1 0 4M12 4.3a5.4 5.4 0 0 1 0 7.4"/>',
        muted: '<path d="M2.5 6.2v3.6h2.3L8 12.5v-9L4.8 6.2Z"/><path d="M10.5 6.2l3.5 3.6M14 6.2l-3.5 3.6"/>',
        unlocked: '<rect x="3.5" y="7" width="9" height="6.5" rx="1.5"/><path d="M5.5 7V5a2.5 2.5 0 0 1 4.8-1"/>',
    };
    // Where each corner of the selection frame sits: its share of the frame's width and of its height.
    const CORNERS = {nw: [0, 0], ne: [1, 0], sw: [0, 1], se: [1, 1]};
    const SIDES = {left: [0, 0.5], right: [1, 0.5], top: [0.5, 0], bottom: [0.5, 1]};
    // The one-click places: a part of the frame, in shares of its width and height.
    const PLACES = {
        layerFill: {left: 0, top: 0, width: 1, height: 1},
        layerTop: {left: 0, top: 0, width: 1, height: 0.5},
        layerBottom: {left: 0, top: 0.5, width: 1, height: 0.5},
    };
    /** Names that the app gave, such as "Blur box", are English in the project. */
    const titleOf = layer => translateMessage(layer.name);
    const CORNER_ORDER = ['ne', 'se', 'sw', 'nw'];
    // Each box of the panel and the number of the layer it shows. `times` turns a share into a percentage.
    const FIELDS = {
        layer_width: {key: 'width'}, layer_opacity: {key: 'opacity', times: 100}, layer_x: {key: 'x'}, layer_y: {key: 'y'},
        layer_start: {key: 'start'}, layer_duration: {key: 'duration'}, layer_fade_in: {key: 'fade_in'}, layer_fade_out: {key: 'fade_out'},
        layer_rotation: {key: 'rotation'}, layer_volume: {key: 'volume', times: 100}, layer_radius: {key: 'radius'}, layer_border: {key: 'border'}, layer_shadow: {key: 'shadow'},
        layer_brightness: {key: 'brightness', times: 100}, layer_contrast: {key: 'contrast', times: 100}, layer_saturation: {key: 'saturation', times: 100},
        layer_blur: {key: 'blur'}, layer_key_strength: {key: 'key_strength'}, layer_key_soft: {key: 'key_soft'},
        layer_speed: {key: 'speed', times: 100}, layer_enter_time: {key: 'enter_time'}, layer_leave_time: {key: 'leave_time'},
    };

    // The boxes that hold a word or a colour.
    const WORDS = {layer_filter: 'filter', layer_audio_effect: 'audio_effect', layer_blend: 'blend', layer_border_color: 'border_color', layer_key_color: 'key_color',
                   layer_enter: 'enter', layer_leave: 'leave'};

    // The boxes that say how a text looks, and what each one is called in the text's own settings.
    /** The fonts of the caption list, under the same headings. */
    function fontOptions(fonts) {
        const groups = new Map(), top = [];
        for (const [name, value, group] of fonts) {
            if (group && !groups.has(group)) {
                const heading = document.createElement('optgroup');
                heading.label = group;
                groups.set(group, heading);
                top.push(heading);
            }
            const option = new Option(name, value);
            if (group) groups.get(group).append(option); else top.push(option);
        }
        return top;
    }
    const TEXT_LOOK = {layer_font: 'font', layer_align: 'align', layer_text_color: 'color', layer_outline_color: 'outline_color', layer_plate_color: 'plate_color',
                       layer_outline: 'outline', layer_plate: 'plate', layer_rest: 'rest', layer_glow: 'glow', layer_glow_color: 'glow_color'};
    const OLDER_TEXT = {rest: 100, glow: 0, glow_color: '#ff2fa0'};  // what a text from before these could be chosen has

    const copy = value => JSON.parse(JSON.stringify(value));
    const within = (value, low, high) => Math.max(low, Math.min(high, value));
    const tenth = value => Math.round(value * 10) / 10;
    const hundredth = value => Math.round(value * 100) / 100;
    const pixels = value => value + 'px';

    /** A press on a layer takes the keyboard from a text box, as a press anywhere else does, so that Delete and undo mean the layer. */
    const leaveTextBox = () => document.activeElement?.blur?.();

    /** Keep getting this pointer's moves wherever it goes. False when it has already let go, so that no drag begins. */
    function hold(target, event) {
        try {
            target.setPointerCapture(event.pointerId);
            return true;
        } catch {
            return false;
        }
    }

    /**
     * Where a dragged centre comes to rest on one axis: the middle of the frame, the layer's edge on the
     * frame's edge, or its middle or edge on a line of another layer (`others`). The nearest one wins.
     */
    function restingPlace(value, half, others = []) {
        const places = [[50, 50], [half, 0], [100 - half, 100], ...others.flatMap(line => [[line, line], [line + half, line], [line - half, line]])];
        let best = {value, guide: null}, nearest = SNAP;
        for (const [centre, guide] of places) {
            const off = Math.abs(value - centre);
            if (off < nearest) { nearest = off; best = {value: centre, guide}; }
        }
        return best;
    }

    /** An angle as the shortest turn that gives it: above -180 and up to 180 degrees. */
    function shortestTurn(degrees) {
        const turn = ((degrees % 360) + 360) % 360;
        return turn > 180 ? turn - 360 : turn;
    }

    const newId = () => 'ly_' + crypto.randomUUID().replaceAll('-', '').slice(0, 12);
    const several = event => Boolean(event?.ctrlKey || event?.metaKey || event?.shiftKey);

    /** A clip's second after its start was moved; a repeating clip wraps round, another one stops at its first second. */
    function clipSecond(second, length, repeats) {
        return repeats ? ((second % length) + length) % length : Math.max(0, second);
    }

    function icon(name) {
        const drawing = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
        drawing.setAttribute('viewBox', '0 0 16 16');
        drawing.setAttribute('aria-hidden', 'true');
        drawing.innerHTML = ICONS[name];
        return drawing;
    }

    function mount(host) {
        const $ = id => document.getElementById(id), video = host.video;
        const shown = new Map();         // layer id -> what shows it on the preview: {box, inner, source, drawn}
        const rows = new Map();          // layer id -> its timeline row: {block, label}
        const previewsAsked = new Set(); // the missing preview copies that were asked for already
        let picked = new Set();          // the ids of the selected layers
        let cropping = null;             // the id of the layer whose sides are being cut
        let choosing = null;             // the id of the layer whose screen colour the next press picks
        let onPreview = false;           // whether the last press was on the preview: then the arrow keys move the layer
        let nudged = {at: 0, layers: null};  // the last move by an arrow key, and the list of layers it changed
        let copied = null;               // layers taken by Ctrl+C: {project, layers, words}
        let writing = {count: 0, timer: null, undo: null};  // texts sent to be drawn: only the last answer counts, and one burst of typing is one undo step
        let waiting = [];                // files that become layers after the one that is on its way
        let awaited = null;              // while a new layer is on its way: the layers before it, for undo
        let sliding = null;              // while a slider is being dragged: the layers before it, for undo
        let openProject = null;          // the project the selection belongs to
        let settingsOf = null;           // the layer whose settings the panel showed last

        const all = () => host.project()?.layers || [];
        const follow = CaptionFollow.mount({
            Layers, video, media: host.media, project: host.project, busy: host.busy, say: host.say, job: (what, options) => host.job(what, options), ask: (what, body) => ask(what, body),
            run: work => run(work), change: make => change(make), find: id => find(id), selected: () => selected(), select: id => select(id), redraw: () => redraw(),
        });
        const fileOf = layer => Layers.layerFile(layer, host.project().layer_media, host.project().width, host.project().height);
        const find = id => all().find(layer => layer.id === id);
        const selection = () => host.pane() === 'layer' ? all().filter(layer => picked.has(layer.id)) : [];
        /** The selected layer, when it is the only one. */
        const selected = () => { const layers = selection(); return layers.length === 1 ? layers[0] : undefined; };
        /** A layer as it is at the red line. One that has no marks is itself. */
        const glides = layer => layer.points.length > 0 || Boolean(Layers.trackOf(layer));
        /** The second that is drawn. The video stops at its very end, where every layer is over already: then its last picture is still seen. */
        const drawnAt = () => Layers.drawnSecond(video.currentTime, host.project()?.duration);
        const seat = layer => glides(layer) ? Layers.seatedLayer(layer, drawnAt()) : layer;
        const localTime = layer => within(Math.round((drawnAt() - layer.start) * 1000) / 1000, 0, layer.duration);
        const markHere = layer => layer.points.find(point => Math.abs(point.t - localTime(layer)) < NEAR_POINT);

        /** Give a layer another place. One that has marks gets it at the red line: the mark there is changed, or a new one is made. */
        function settle(layer, place) {
            for (const key of Object.keys(place)) place[key] = within(place[key], ...Layers.LAYER_LIMITS[key]);
            const track = Layers.trackOf(layer);
            if (track) {
                // It lies differently beside what it follows, all the way.
                const plain = {...layer.follow, across: 0, down: 0, size: 1, turns: false}, thing = Layers.loneAt({...layer, rotation: 0, follow: plain}, drawnAt());
                // While two clips change into each other a cover is larger than it lies on either face, so only what was changed counts.
                const seen = Layers.placeAt(layer, drawnAt()), lone = Layers.loneAt(layer, drawnAt()), wanted = {...seen, ...place};
                const now = {x: lone.x + wanted.x - seen.x, y: lone.y + wanted.y - seen.y, width: lone.width * wanted.width / seen.width};
                if (place.rotation !== undefined) layer.rotation = shortestTurn(place.rotation - (seen.rotation - layer.rotation));
                Object.assign(layer.follow = {...layer.follow}, CaptionFollow.besides(now, {x: thing.x, y: thing.y, size: thing.width}, track.shape));
                return;
            }
            if (!layer.points.length) { Object.assign(layer, place); return; }
            const mark = markHere(layer);
            if (mark) Object.assign(mark, place);
            else if (layer.points.length < Layers.MOST_POINTS) putMark(layer, {...Layers.placeAt(layer, drawnAt()), ...place});
        }

        function putMark(layer, place) {
            place.rotation = shortestTurn(place.rotation);
            layer.points = [...layer.points, {t: localTime(layer), ...place}].sort((one, other) => one.t - other.t);
        }

        const drawn = layer => layer.kind !== 'audio';  // a sound has no place on the preview
        const tooManyVideos = () => Layers.mostVideosAtOnce(all()) > Layers.MOST_VIDEOS_AT_ONCE;
        const redraw = () => { host.redrawTimeline(); drawPanel(); };
        const run = work => work().catch(error => host.say(error.message, true));

        /** Make one change to the layers that undo can take back. Returns whether the change was kept. */
        function change(make) {
            const project = host.project(), before = copy(project.layers);
            make(project);
            if (tooManyVideos()) {
                project.layers = before;
                host.say(TOO_MANY_VIDEOS, true);
                redraw();
                return false;
            }
            host.remember(before);
            host.changed();
            return true;
        }

        /** Select one layer, or with `add` put it in or take it out of those that are selected. */
        function select(id, {add = false, redrawRows = true} = {}) {
            if (!add || host.pane() !== 'layer') picked = new Set([id]);
            else if (!picked.delete(id)) picked.add(id);
            if (cropping !== selected()?.id) cropping = null;
            if (choosing !== selected()?.id) choosing = null;
            if (host.pane() !== 'layer') host.openPane('layer');
            if (redrawRows) host.redrawTimeline(); else markRows();
            drawPanel();

            rows.get(id)?.label.scrollIntoView?.({block: 'nearest'});
        }

        function deselect() {
            picked.clear();
            cropping = choosing = null;
            markRows();
            drawPanel();
        }

        /** The selected layers that may be changed. Says so when every one of them is locked. */
        function changeable() {
            const layers = selection(), open = layers.filter(layer => !layer.locked);
            if (layers.length && !open.length) host.say(layers.length === 1 ? T('This layer is locked. Unlock it first.') : T('These layers are locked. Unlock them first.'), true);
            return open;
        }

        // The preview

        /** The elements that show one layer, made when the layer or its file is new. */
        function pieceFor(layer, file) {
            // A preview copy with the layer's colour filter in it, once it is made. Until then the window imitates the filter.
            // (With a key colour the filter stays imitated: it would change the very colour that is looked for.)
            const looked = !layer.key && file.looks?.[layer.filter], blur = layer.kind === 'blur';
            const source = blur ? 'blur' : host.media((!drawn(layer) && host.withEffects(layer)) || looked || file.preview || file.file);
            let piece = shown.get(layer.id);
            if (piece?.source === source) return piece;
            piece?.box.remove();
            if (blur) return showPiece(layer, null, source);
            const inner = document.createElement(!drawn(layer) ? 'audio' : file.kind === 'video' ? 'video' : 'img');
            if (file.kind !== 'image') Object.assign(inner, {muted: true, playsInline: true, preload: 'auto', disablePictureInPicture: true});
            else Object.assign(inner, {alt: '', draggable: false});
            inner.src = source;
            return showPiece(layer, inner, source);
        }

        function showPiece(layer, inner, source) {
            const box = document.createElement('div');
            box.className = 'stageLayer';
            if (inner) box.append(inner);
            box.onpointerdown = event => startMove(event, layer.id);
            box.ondblclick = () => crop(layer.id);
            const piece = {box, inner, source, drawn: '', keyer: undefined};
            shown.set(layer.id, piece);
            return piece;
        }

        /** Keep a video layer on the second it should show, playing while the main video plays. */
        function keepInStep(clip, layer, file, time, on) {
            if (!on) {
                if (!clip.paused) clip.pause();
                const until = layer.start - time;
                if (until > 0 && until < READY_AHEAD && !clip.seeking && Math.abs(clip.currentTime - layer.source_start) > OFF_PAUSED) clip.currentTime = layer.source_start;
                return;
            }
            // The copy for the preview can be a few pictures shorter than the file it was made from.
            const second = Math.min(Layers.layerMediaTime(layer, file, time), (clip.duration || Infinity) - 0.05);
            const ahead = clip.currentTime - second;
            if (video.paused || video.seeking) {
                if (!clip.paused) clip.pause();
                if (Math.abs(ahead) > OFF_PAUSED && !clip.seeking) clip.currentTime = second;
                return;
            }
            if (Math.abs(ahead) > OFF_PLAYING && !clip.seeking) clip.currentTime = second;
            // A jump shows as a stutter, so a clip that is only a little off catches up or waits by its speed, in steps of 5%.
            const speed = video.playbackRate * layer.speed * (Math.abs(ahead) < IN_STEP ? 1 : 1 - Math.round(within(ahead, -0.15, 0.15) * 20) / 20);
            if (clip.playbackRate !== speed) clip.playbackRate = speed;
            if (clip.paused) clip.play()?.catch(() => {});
        }

        /** Draw a layer as its numbers say, in the order the export does it (`_layer` in composition_render.py). */
        function place(piece, layer, file, width, height, time) {
            // A picked layer is there to be worked on, so while the video rests it shows whole, even at a moment when it is still coming in.
            const seen = video.paused && host.pane() === 'layer' && picked.has(layer.id) ? {...layer, enter: 'none', leave: 'none', fade_in: 0, fade_out: 0} : layer;
            const box = Layers.layerBox(layer, file, width, height), opacity = Layers.layerOpacity(seen, time), {style} = piece.box;
            const pose = Layers.layerPose(seen, file, width, height, time);
            Object.assign(box, {left: pose.x - box.width / 2, top: pose.y - box.height / 2});
            const drawn = [...Object.values(box), pose.scale, pose.rotation, opacity, ...Object.keys(Layers.LAYER_LIMITS).map(key => layer[key]),
                           layer.mirror, layer.locked, layer.key, layer.filter, layer.blend, layer.border_color].join();
            if (drawn === piece.drawn) return;
            piece.drawn = drawn;
            const shadow = Layers.layerShadow(layer, width), blur = layer.kind === 'blur', side = layer.mirror ? -1 : 1;
            Object.assign(style, {left: pixels(box.left), top: pixels(box.top), width: pixels(box.width), height: pixels(box.height),
                                  opacity: String(opacity), mixBlendMode: layer.blend,
                                  transform: `rotate(${pose.rotation}deg)` + (pose.scale === 1 ? '' : ` scale(${pose.scale})`) + (layer.mirror ? ' scaleX(-1)' : ''),
                                  borderRadius: pixels(Layers.layerCorner(layer, box)),
                                  filter: layer.shadow > 0 && !blur ? `drop-shadow(${side * shadow.x}px ${shadow.y}px ${shadow.soft}px rgba(0,0,0,${shadow.dark}))` : '',
                                  backdropFilter: blur ? `blur(${Layers.layerBlur(layer, width)}px)` : ''});
            style.setProperty('--edge', pixels(blur ? 0 : Math.min(layer.border / 100 * width, box.width / 2, box.height / 2)));
            style.setProperty('--edgeColour', layer.border_color);
            piece.box.classList.toggle('locked', layer.locked);
            if (!piece.inner) return;
            // The box is the part that is seen; the picture inside is the whole file, moved so the cut parts fall outside.
            const whole = {width: box.width / (1 - (layer.crop_left + layer.crop_right) / 100), height: box.height / (1 - (layer.crop_top + layer.crop_bottom) / 100)};
            const imitated = layer.filter !== 'none' && (layer.key || !file.looks?.[layer.filter]) ? host.imitated(layer.filter) + ' ' : '';
            const shape = {width: pixels(whole.width), height: pixels(whole.height),
                           left: pixels(-whole.width * layer.crop_left / 100), top: pixels(-whole.height * layer.crop_top / 100),
                           filter: `${imitated}brightness(${layer.brightness}) contrast(${layer.contrast}) saturate(${layer.saturation})`};
            Object.assign(piece.inner.style, shape);
            if (piece.keyer) Object.assign(piece.keyer.canvas.style, shape);
        }

        /** Show a layer without its key colour: a canvas takes the place of the picture or clip, which goes on underneath, unseen. */
        function removeColour(piece, layer) {
            const key = layer.id === choosing ? null : Layers.layerKey(layer);  // the screen is shown while its colour is picked
            if (key && piece.keyer === undefined) {
                piece.keyer = Key.keyer();
                if (piece.keyer) { piece.box.append(piece.keyer.canvas); piece.drawn = ''; }
            }
            if (!piece.keyer) return;
            piece.keyer.canvas.hidden = !key;
            piece.inner.style.visibility = key ? 'hidden' : '';
            if (key) piece.keyer.draw(piece.inner, key);
        }

        /** Put the layers' elements in their order, back to front. Later elements cover earlier ones, and only a layer that is out of place is moved. */
        function putInOrder(boxes, holder = $('stageLayers')) {
            boxes.forEach((box, index) => {
                const there = holder.children[index];
                if (there === box) return;
                if (holder.moveBefore && box.isConnected) holder.moveBefore(box, there || null);  // a clip that is moved this way keeps playing
                else holder.insertBefore(box, there || null);
            });
        }

        function drawStage() {
            const project = host.project(), wanted = new Set();
            if (project?.width && all().length) {
                const stage = $('stage'), width = stage.clientWidth, height = stage.clientHeight, time = drawnAt();
                all().forEach(layer => {
                    const file = fileOf(layer);
                    if (!file) return;
                    wanted.add(layer.id);
                    const piece = pieceFor(layer, file), on = Layers.layerVisible(layer, time);
                    if (file.kind !== 'image') {
                        const loud = Layers.layerLoudness(layer, file, time);
                        if (piece.inner.volume !== loud) piece.inner.volume = loud;
                        if (piece.inner.muted !== !loud) piece.inner.muted = !loud;
                        keepInStep(piece.inner, layer, file, time, on);
                    }
                    const seen = on && drawn(layer);
                    if (piece.box.hidden !== !seen) piece.box.hidden = !seen;
                    if (seen) {
                        if (piece.inner) removeColour(piece, layer);
                        place(piece, layer, file, width, height, time);
                    }
                    piece.box.classList.toggle('cropping', layer.id === cropping);
                    piece.box.classList.toggle('choosing', layer.id === choosing);
                    piece.box.classList.toggle('picked', picked.size > 1 && host.pane() === 'layer' && picked.has(layer.id));
                });
            }
            for (const [id, piece] of shown) {
                if (!wanted.has(id)) { piece.box.remove(); shown.delete(id); }
            }
            const lying = behind => all().filter(layer => shown.has(layer.id) && Boolean(layer.behind && host.personThere?.()) === behind).map(layer => shown.get(layer.id).box);
            if ($('stageBehind')) putInOrder(lying(true), $('stageBehind'));
            putInOrder(lying(false));
        }

        /** The frame round the selected layer. A handle that lies outside the picture waits at the picture's edge, in reach. */
        function drawFrame() {
            const frame = $('layerFrame'), layer = selected();
            const on = Boolean(layer) && drawn(layer) && !host.busy() && Layers.layerVisible(layer, drawnAt());
            if (frame.hidden !== !on) frame.hidden = !on;
            if (!on) return;
            const now = seat(layer), stage = $('stage'), box = Layers.layerBox(now, fileOf(layer), stage.clientWidth, stage.clientHeight);
            Object.assign(frame.style, {left: pixels(box.left), top: pixels(box.top), width: pixels(box.width), height: pixels(box.height),
                                        transform: `rotate(${now.rotation}deg)`});
            frame.classList.toggle('locked', layer.locked);
            frame.classList.toggle('cropping', layer.id === cropping);
            frame.classList.toggle('stretches', layer.kind === 'blur' && !glides(layer));
            const middle = {x: box.left + box.width / 2, y: box.top + box.height / 2};
            for (const grip of frame.children) {
                const {corner, side} = grip.dataset, [across, down] = CORNERS[corner] || SIDES[side] || [0.5, 0], lift = corner || side ? 0 : TURN_REACH;
                // The frame is turned as a whole, so a handle is placed along the frame's own sides, but it is kept in reach on the stage.
                const at = Layers.alongStage((across - 0.5) * box.width, (down - 0.5) * box.height - lift, now.rotation);
                const inside = Layers.alongLayer(within(middle.x + at.x, 0, stage.clientWidth) - middle.x, within(middle.y + at.y, 0, stage.clientHeight) - middle.y, now.rotation);
                grip.style.left = pixels(tenth(box.width / 2 + inside.x));
                grip.style.top = pixels(tenth(box.height / 2 + inside.y));
            }
        }

        function showGuides(across, down, words) {
            const line = (id, edge, at) => {
                $(id).hidden = at === null;
                if (at !== null) $(id).style[edge] = at >= 100 ? 'calc(100% - 1px)' : at + '%';
            };
            line('snapGuideX', 'left', across);
            line('snapGuideY', 'top', down);
            $('dragCoordHud').hidden = words === null;
            if (words !== null) $('dragCoordHud').textContent = words;
        }

        /** One drag on the preview: `during` gets each move, and the layers are saved when it ends somewhere new. */
        function drag(event, during, pressed = () => {}) {
            const target = event.currentTarget, project = host.project(), before = copy(project.layers);
            let moved = false;
            onPreview = true;
            event.preventDefault(); event.stopPropagation();
            if (!hold(target, event)) return;
            video.pause();
            target.onpointermove = now => {
                if (!moved && Math.hypot(now.clientX - event.clientX, now.clientY - event.clientY) < SLOP) return;
                moved = true;
                during(now);
            };
            const finish = cancelled => {
                target.onpointermove = target.onpointerup = target.onpointercancel = target.onlostpointercapture = null;
                showGuides(null, null, null);
                if (cancelled) project.layers = before;
                else if (moved && follow.settled(before)) { /* only the stretch at the red line is put right */ }
                else if (moved) { host.remember(before); host.changed(); }
                else pressed();
                drawPanel();
            };
            target.onpointerup = () => finish(false);
            target.onpointercancel = target.onlostpointercapture = () => finish(true);
        }

        /** The lines that other layers on screen offer to a dragged one: their edges and middles, in % of the frame. */
        function linesOfOthers(moving, stage) {
            const lines = {x: [], y: []};
            for (const layer of all()) {
                if (moving.includes(layer) || !drawn(layer) || !Layers.layerVisible(layer, drawnAt())) continue;
                const now = seat(layer), box = Layers.turnedBox(Layers.layerBox(now, fileOf(layer), stage.width, stage.height), now.rotation);
                for (const share of [0, 0.5, 1]) {
                    lines.x.push((box.left + share * box.width) / stage.width * 100);
                    lines.y.push((box.top + share * box.height) / stage.height * 100);
                }
            }
            return lines;
        }

        /** Move layers together by a share of the frame. The whole group stops when one of them has gone as far as it can. */
        function moveTogether(group, places, across, down) {
            for (const [key, delta] of [['x', across], ['y', down]]) {
                const [low, high] = Layers.LAYER_LIMITS[key], from = places.map(place => place[key]);
                const kept = within(delta, low - Math.min(...from), high - Math.max(...from));
                group.forEach((layer, number) => settle(layer, {[key]: tenth(from[number] + kept)}));
            }
        }

        /** Drag a layer on the preview to move it, with every other selected one. Holding Alt places it freely, without the guides. */
        function startMove(event, id) {
            leaveTextBox();
            const layer = find(id);
            if (!layer || host.busy() || host.placingCaption() || layer.locked || event.button) return;
            onPreview = true;
            if (choosing === id) {
                event.preventDefault(); event.stopPropagation();
                pickColour(event, layer);
                return;
            }
            if (several(event)) {
                event.preventDefault(); event.stopPropagation();
                select(id, {add: true});
                return;
            }
            if (!picked.has(id) || host.pane() !== 'layer') select(id);
            const stage = $('stage').getBoundingClientRect(), from = seat(layer);
            const group = selection().filter(other => drawn(other) && !other.locked), places = group.map(seat).map(({x, y}) => ({x, y}));
            const box = Layers.turnedBox(Layers.layerBox(from, fileOf(layer), stage.width, stage.height), from.rotation);
            const half = {x: box.width / stage.width * 50, y: box.height / stage.height * 50}, lines = linesOfOthers(group, stage);
            drag(event, now => {
                const free = {x: from.x + (now.clientX - event.clientX) / stage.width * 100, y: from.y + (now.clientY - event.clientY) / stage.height * 100};
                const across = now.altKey ? {value: free.x, guide: null} : restingPlace(free.x, half.x, lines.x);
                const down = now.altKey ? {value: free.y, guide: null} : restingPlace(free.y, half.y, lines.y);
                moveTogether(group, places, across.value - from.x, down.value - from.y);
                showGuides(across.guide, down.guide, `X ${Math.round(seat(layer).x)}% · Y ${Math.round(seat(layer).y)}%`);
            }, () => { if (picked.size > 1) select(id); });
        }

        /** Drag a corner of the frame to make the layer bigger or smaller round its middle. */
        function startResize(event) {
            leaveTextBox();
            const layer = selected();
            if (!layer || host.busy() || layer.locked || event.button) return;
            const stage = $('stage').getBoundingClientRect(), now = seat(layer), from = now.width, high = layer.height;
            const box = Layers.layerBox(now, fileOf(layer), stage.width, stage.height);
            const tall = box.height / stage.height * 100 / from;  // the height in % of the frame for each % of width
            const middle = {x: stage.left + stage.width * now.x / 100, y: stage.top + stage.height * now.y / 100};
            const reach = at => Math.hypot(at.clientX - middle.x, at.clientY - middle.y), first = Math.max(8, reach(event));
            drag(event, at => {
                let width = from * reach(at) / first;
                // It stops for a moment where it is exactly as wide or as tall as the frame.
                const upright = !at.altKey && now.rotation === 0;
                if (upright && Math.abs(width - 100) < SNAP) width = 100;
                else if (upright && Math.abs(width * tall - 100) < SNAP) width = 100 / tall;
                settle(layer, {width: tenth(width)});
                if (layer.kind === 'blur' && !glides(layer)) layer.height = within(tenth(high * layer.width / from), ...Layers.LAYER_LIMITS.height);
                showGuides(null, null, T('Size {percent}%', {percent: Math.round(seat(layer).width)}));
            });
        }

        /** Drag the handle above the frame to turn the layer round its middle. */
        function startTurn(event) {
            leaveTextBox();
            const layer = selected();
            if (!layer || host.busy() || layer.locked || event.button) return;
            const stage = $('stage').getBoundingClientRect(), seated = seat(layer), from = seated.rotation;
            const middle = {x: stage.left + stage.width * seated.x / 100, y: stage.top + stage.height * seated.y / 100};
            const angle = at => Math.atan2(at.clientY - middle.y, at.clientX - middle.x) * 180 / Math.PI, first = angle(event);
            drag(event, now => {
                const free = shortestTurn(from + angle(now) - first), stop = Math.round(free / 45) * 45;
                const turn = shortestTurn(!now.altKey && Math.abs(free - stop) < SNAP_TURN ? stop : Math.round(free));
                settle(layer, {rotation: turn});
                showGuides(null, null, T('Turn {degrees}°', {degrees: turn}));
            });
        }

        /** Start or stop cutting a layer's sides. While it lasts, the cut parts show through, dimmed. */
        function crop(id) {
            const layer = find(id);
            if (!layer || !drawn(layer) || layer.kind === 'blur' || host.busy()) return;
            if (layer.locked) { host.say(T('This layer is locked. Unlock it first.'), true); return; }
            const starts = cropping !== id;
            if (starts) {
                select(id);
                video.pause();
                if (!Layers.layerVisible({...layer, hidden: false}, drawnAt())) video.currentTime = layer.start + 0.01;
            }
            cropping = starts ? id : null;
            drawPanel();
        }

        /** Drag one side of a blur box to make it wider or taller. The opposite side stays where it is. */
        function stretch(event, layer, side) {
            const stage = $('stage').getBoundingClientRect(), from = {...layer}, flat = side === 'left' || side === 'right', sign = side === 'left' || side === 'top' ? -1 : 1;
            const key = flat ? 'width' : 'height', size = flat ? stage.width : stage.height;
            drag(event, now => {
                const along = Layers.alongLayer(now.clientX - event.clientX, now.clientY - event.clientY, layer.rotation);
                layer[key] = within(tenth(from[key] + sign * (flat ? along.x : along.y) / size * 100), ...Layers.LAYER_LIMITS[key]);
                const grown = (layer[key] - from[key]) / 100 * size * sign / 2, middle = Layers.alongStage(flat ? grown : 0, flat ? 0 : grown, layer.rotation);
                layer.x = within(hundredth(from.x + middle.x / stage.width * 100), ...Layers.LAYER_LIMITS.x);
                layer.y = within(hundredth(from.y + middle.y / stage.height * 100), ...Layers.LAYER_LIMITS.y);
                showGuides(null, null, `${Math.round(layer.width)}% × ${Math.round(layer.height)}%`);
            });
        }

        /** Drag one side of the frame inward to cut the layer there, or outward to bring back what was cut. */
        function startCrop(event) {
            leaveTextBox();
            const layer = selected(), {side} = event.currentTarget.dataset;
            if (!layer || host.busy() || layer.locked || event.button) return;
            if (layer.kind === 'blur') { stretch(event, layer, side); return; }
            const stage = $('stage').getBoundingClientRect(), from = {...layer}, file = fileOf(layer), turned = seat(layer).rotation;
            drag(event, now => {
                const along = Layers.alongLayer(now.clientX - event.clientX, now.clientY - event.clientY, turned);
                cutSide(layer, from, file, stage.width, stage.height, side, side === 'left' || side === 'right' ? along.x : along.y);
                const cut = [layer.crop_left + layer.crop_right, layer.crop_top + layer.crop_bottom].map(value => Math.round(100 - value));
                showGuides(null, null, T('Shows {width}% × {height}%', {width: cut[0], height: cut[1]}));
            });
        }

        /** Cut one side. Every mark of a layer that moves follows, so that the picture itself stays where it was at each of them. */
        function cutSide(layer, from, file, width, height, side, shift) {
            const {start} = from, seated = from.points.length ? Layers.seatedLayer(from, drawnAt()) : from;
            const next = Layers.layerCropped(seated, file, width, height, side, shift), grown = (next.width ?? seated.width) / seated.width;
            const low = Layers.LAYER_LIMITS.width[0], places = from.points.length ? from.points : [from];
            if (Math.min(from.width, ...places.map(place => place.width)) * grown < low) return;  // too narrow to be a layer: it stays as it was
            // How far the middle went, along the layer's own sides and for a layer of width 1.
            const went = Layers.alongLayer((next.x - seated.x) * width, (next.y - seated.y) * height, seated.rotation);
            const moved = place => {
                const by = Layers.alongStage(went.x * place.width / seated.width, went.y * place.width / seated.width, place.rotation);
                const at = {x: place.x + by.x / width, y: place.y + by.y / height, width: place.width * grown};
                return Object.fromEntries(Object.entries(at).map(([key, value]) => [key, within(Math.round(value * 1000) / 1000, ...Layers.LAYER_LIMITS[key])]));
            };
            const cuts = Object.fromEntries(Object.entries(next).filter(([key]) => key.startsWith('crop_')));
            Object.assign(layer, cuts, moved(from), {start, points: from.points.map(point => ({...point, ...moved(point)}))});
        }

        /** Bring back everything that was cut. The part that was seen stays where it is. */
        function resetCrop() {
            const layer = selected(), {width, height} = host.project();
            if (!layer || host.busy() || layer.locked) return;
            const far = 1e9;  // farther than any side can go
            change(() => {
                for (const side of Object.keys(SIDES)) cutSide(layer, {...layer}, fileOf(layer), width, height, side, side === 'left' || side === 'top' ? -far : far);
            });
        }

        // One-click places

        function fillPart(part) {
            const layer = selected(), {width, height} = host.project();
            if (!layer || host.busy() || layer.locked) return;
            change(() => {
                if (layer.kind !== 'blur') {
                    const {x, y, width: wide, rotation, ...cuts} = Layers.layerFilling(fileOf(layer), width, height, part);
                    Object.assign(layer, cuts);
                    settle(layer, {x, y, width: wide, rotation});
                } else Object.assign(layer, {x: (part.left + part.width / 2) * 100, y: (part.top + part.height / 2) * 100, width: part.width * 100, height: part.height * 100, rotation: 0});
            });
        }

        /** Send the layer to a corner; when it is in one already, to the next. */
        function toCorner() {
            const layer = selected(), {width, height} = host.project();
            if (!layer || host.busy() || layer.locked) return;
            const now = seat(layer), place = corner => {
                return Layers.layerInCorner(now, fileOf(layer), width, height, corner);
            };
            const there = CORNER_ORDER.findIndex(corner => Math.abs(place(corner).x - now.x) < 0.2 && Math.abs(place(corner).y - now.y) < 0.2);
            const next = place(CORNER_ORDER[(there + 1) % CORNER_ORDER.length]);
            change(() => {
                if (layer.kind === 'blur' && !glides(layer)) layer.height = tenth(layer.height * next.width / layer.width);
                settle(layer, next);
            });
        }

        /** Move the selected layers with an arrow key. False when the arrow keys are not theirs: after a press on the timeline. */
        function nudge(across, down) {
            const project = host.project();
            if (!onPreview || host.busy() || !selection().some(drawn)) return false;
            const group = changeable().filter(drawn);
            if (!group.length) return true;
            const before = copy(project.layers), goesOn = nudged.layers === project.layers && Date.now() - nudged.at < ONE_STEP;
            moveTogether(group, group.map(seat).map(({x, y}) => ({x, y})), across, down);
            nudged = {at: Date.now(), layers: project.layers};
            if (!goesOn) host.remember(before);
            host.changed();
            return true;
        }

        // The timeline

        function markRows() {
            const current = new Set(selection().map(layer => layer.id));
            for (const [id, row] of rows) {
                row.block.classList.toggle('selected', current.has(id));
                row.label.classList.toggle('selected', current.has(id));
            }
        }

        function switchButton(layer, key, drawing, words, lit = layer[key]) {
            const button = document.createElement('button');
            button.type = 'button';
            button.className = 'rowSwitch' + (lit ? ' on' : '');
            button.title = words;
            button.setAttribute('aria-label', `${words}: ${titleOf(layer)}`);
            button.disabled = host.busy();
            button.append(icon(drawing));
            button.onclick = event => { event.stopPropagation(); flip(layer.id, key); };
            return button;
        }

        function rowFor(layer, project) {
            const file = fileOf(layer), lane = document.createElement('div'), block = document.createElement('button'), label = document.createElement('div');
            lane.className = 'lane layerLane';
            lane.onclick = event => {
                if (event.target === lane) video.currentTime = (event.clientX - lane.getBoundingClientRect().left) / lane.clientWidth * project.duration;
            };
            block.type = 'button';
            block.className = `trackBlock layer ${layer.kind}${layer.hidden || (!drawn(layer) && layer.muted) ? ' off' : ''}${layer.locked ? ' locked' : ''}`;
            block.textContent = block.title = titleOf(layer);
            block.style.left = layer.start / project.duration * 100 + '%';
            block.style.width = layer.duration / project.duration * 100 + '%';
            if (!layer.locked) {
                for (const side of ['left', 'right']) {
                    const edge = document.createElement('span');
                    edge.className = 'edge ' + side;
                    edge.title = side === 'left' ? T('Drag to change when it starts') : T('Drag to change when it ends');
                    block.append(edge);
                }
            }
            block.onpointerdown = event => startTimeDrag(event, layer.id, block);
            block.onclick = event => { if (!host.busy() && !event?.detail) select(layer.id); };  // for the keyboard: a press with the mouse was handled already
            // A small diamond for each mark. A press on one takes the red line there.
            for (const point of layer.points.filter(one => one.t >= 0 && one.t <= layer.duration)) {
                const mark = document.createElement('span');
                mark.className = 'mark';
                mark.title = T('A mark: the layer glides from one to the next');
                mark.style.left = point.t / layer.duration * 100 + '%';
                mark.onpointerdown = event => { event.stopPropagation(); if (host.busy()) return; video.currentTime = layer.start + point.t; select(layer.id); };
                block.append(mark);
            }
            // Where the app was not sure of what the layer follows. A press takes the red line there.
            for (const [from, to] of Layers.unsureAt(layer)) {
                const doubt = document.createElement('span');
                doubt.className = 'doubt';
                doubt.title = T('Please check: the app was not sure here');
                Object.assign(doubt.style, {left: (from - layer.start) / layer.duration * 100 + '%', width: (to - from) / layer.duration * 100 + '%'});
                doubt.onpointerdown = event => { event.stopPropagation(); if (host.busy()) return; video.currentTime = Math.min(from + 0.02, (from + to) / 2); select(layer.id); };
                block.append(doubt);
            }
            lane.append(block);
            label.className = 'layerLabel';
            label.onclick = event => { onPreview = false; if (!host.busy()) select(layer.id, {add: several(event)}); };
            // A sound that is not to be heard is muted; there is nothing of it to hide.
            if (drawn(layer) || layer.hidden) label.append(switchButton(layer, 'hidden', layer.hidden ? 'hidden' : 'shown', layer.hidden ? T('Show') : T('Hide')));
            if (Layers.hasSound(file)) label.append(switchButton(layer, 'muted', layer.muted ? 'muted' : 'heard', layer.muted ? T('Turn its sound on') : T('Mute'), !layer.muted));
            label.append(switchButton(layer, 'locked', layer.locked ? 'locked' : 'unlocked', layer.locked ? T('Unlock') : T('Lock')));
            rows.set(layer.id, {block, label});
            return {lane, label};
        }

        /** One row for each layer: pictures and videos above the Video row, with the one in front at the top, and sounds under the main sound. */
        function drawRows() {
            const project = host.project(), layers = project?.duration ? all() : [];
            rows.clear();
            for (const [name, shownHere] of [['layer', layers.filter(drawn).reverse()], ['sound', layers.filter(layer => !drawn(layer))]]) {
                const made = shownHere.map(layer => rowFor(layer, project));
                $(name + 'Lanes').replaceChildren(...made.map(row => row.lane));
                $(name + 'Labels').replaceChildren(...made.map(row => row.label));
            }
            markRows();
        }

        /** Let a layer start at another moment and end when it did. A clip keeps showing the same seconds at the same time. */
        function startAt(layer, from, file, second) {
            layer.start = second;
            layer.duration = from.start + from.duration - second;
            if (file.kind !== 'image') layer.source_start = clipSecond(from.source_start + (second - from.start) * from.speed, file.duration, from.loop);
            layer.points = Layers.shiftedPoints(from, second - from.start);
        }
        /** The soonest a layer can start without changing when it ends: a clip cannot start before its own first second. */
        const soonest = (layer, file) => file.kind !== 'image' && !layer.loop ? Math.max(0, layer.start - layer.source_start / layer.speed) : 0;

        /** Where blocks dragged along their rows come to rest: their start or end on another layer's, on the red line, or on a beat. */
        function restingTime(from, delta, low, high, moments, playhead) {
            const wanted = from.start + within(delta, low, high), length = from.duration;
            if (host.snaps()) {
                for (const lead of [0, length]) {
                    const moment = [...moments, playhead].find(time => Math.abs(time - wanted - lead) < SNAP_SECONDS);
                    if (moment !== undefined) return within(moment - lead - from.start, low, high);
                }
            }
            return host.snapTime(wanted, from.start + low, from.start + high, playhead) - from.start;
        }

        /** Drag a layer along its row, with every other selected one, or drag one of its ends, to change when it shows. */
        function startTimeDrag(event, id, block) {
            leaveTextBox();  // a name typed in the panel is kept first, which draws the rows again
            const project = host.project(), layer = find(id);
            if (!layer || host.busy() || event.button) return;
            event.preventDefault(); video.pause();
            onPreview = false;
            if (several(event)) { select(id, {add: true}); return; }
            const playhead = drawnAt(), onScreen = Layers.layerVisible({...layer, hidden: false}, playhead);
            const side = event.target.classList.contains('left') ? 'start' : event.target.classList.contains('right') ? 'end' : 'move';
            const together = side === 'move' && picked.has(id) && host.pane() === 'layer';
            if (!hold(block, event)) { select(id); return; }
            // The rows are drawn again when the drag ends: a new block would not get this pointer's moves.
            if (together) markRows(); else select(id, {redrawRows: false});
            const file = fileOf(layer), from = {...layer}, before = copy(project.layers), end = from.start + from.duration;
            const group = selection().filter(other => !other.locked), starts = group.map(other => other.start);
            const moments = all().filter(other => !group.includes(other) && other !== layer).flatMap(other => [other.start, other.start + other.duration]);
            const low = -Math.min(...starts), high = Math.max(0, project.duration - Math.max(...group.map(other => other.start + other.duration)));
            const width = $('timeline').clientWidth;
            let moved = false;
            host.dragging(true);
            block.onpointermove = now => {
                if (layer.locked || (!moved && Math.abs(now.clientX - event.clientX) < SLOP)) return;
                moved = true;
                const delta = (now.clientX - event.clientX) / width * project.duration;
                if (side === 'move') {
                    const shift = restingTime(from, delta, low, high, moments, playhead);
                    group.forEach((other, number) => { other.start = starts[number] + shift; });
                } else if (side === 'end') layer.duration = host.snapTime(end + delta, from.start + Layers.SHORTEST, project.duration, playhead, moments) - from.start;
                else startAt(layer, from, file, host.snapTime(from.start + delta, soonest(from, file), end - Layers.SHORTEST, playhead, moments));
                for (const other of side === 'move' ? group : [layer]) {
                    Layers.fitLayerTime(other, fileOf(other), project.duration);
                    const {style} = rows.get(other.id).block;
                    style.left = other.start / project.duration * 100 + '%';
                    style.width = other.duration / project.duration * 100 + '%';
                }
                if (side !== 'move') video.currentTime = side === 'end' ? Math.max(layer.start, layer.start + layer.duration - OFF_PAUSED) : layer.start;
            };
            const finish = cancelled => {
                block.onpointermove = block.onpointerup = block.onpointercancel = block.onlostpointercapture = null;
                host.dragging(false);
                if (moved && (cancelled || tooManyVideos())) {
                    project.layers = before;
                    if (!cancelled) host.say(TOO_MANY_VIDEOS, true);
                } else if (moved) {
                    host.remember(before);
                    host.changed();
                    return;
                } else {
                    if (picked.size > 1) select(id);
                    if (!onScreen) video.currentTime = Math.min(project.duration, layer.start + 0.01);  // a click shows the layer
                }
                redraw();
            };
            block.onpointerup = () => finish(false);
            block.onpointercancel = block.onlostpointercapture = () => finish(true);
        }

        /** Cut every selected layer in two at the red line. The second parts are selected then. */
        function split() {
            if (host.busy() || !selection().length) { if (!host.busy()) host.say(T('Pick a layer to split first.'), true); return; }
            const second = new Map(), at = drawnAt();
            for (const layer of changeable()) {
                const parts = Layers.layerSplit(layer, fileOf(layer), at, newId());
                if (parts) second.set(layer.id, parts);
            }
            if (!second.size) {
                if (selection().some(layer => !layer.locked)) host.say(T('Move the red line to a moment inside the layer, then split it.'), true);
                return;
            }
            if (all().length + second.size > Layers.MOST_LAYERS) { host.say(TOO_MANY_LAYERS, true); return; }
            change(project => {
                project.layers = project.layers.flatMap(layer => second.get(layer.id) || [layer]);
                picked = new Set([...second.values()].map(parts => parts[1].id));
            });
        }

        /** Let the selected layers start ('start') or end ('end') at the red line. */
        function trim(edge) {
            const at = edge === 'end' ? video.currentTime : drawnAt(), usable = [];  // at the very end of the video a layer ends right there
            if (host.busy()) return;
            const group = changeable();
            for (const layer of group) {
                const end = layer.start + layer.duration;
                if (edge === 'start' ? at <= end - Layers.SHORTEST : at >= layer.start + Layers.SHORTEST) usable.push(layer);
            }
            if (!usable.length) {
                if (group.length) host.say(edge === 'start' ? T('The red line is behind this layer. Move it to where the layer should start.')
                                                             : T('The red line is before this layer. Move it to where the layer should end.'), true);
                return;
            }
            change(project => {
                for (const layer of usable) {
                    const file = fileOf(layer);
                    if (edge === 'start') startAt(layer, {...layer}, file, Math.max(at, soonest(layer, file)));
                    else layer.duration = at - layer.start;
                    Layers.fitLayerTime(layer, file, project.duration);
                }
            });
        }

        // The panel

        function show(input, value, fixed) {
            input.disabled = fixed;
            input.value = value;
            const badge = input.nextElementSibling;
            if (input.type === 'range' && badge?.classList?.contains('rangeVal')) badge.textContent = Math.round(value) + '%';
        }

        function drawPanel() {
            fillPanel();
            host.panelDrawn?.();
        }
        function fillPanel() {
            const layer = selected(), layers = selection(), busy = host.busy(), none = !all().length;
            const open = layers.some(other => !other.locked);
            $('layerEmpty').hidden = !none;
            $('layerPick').hidden = none || Boolean(layers.length);
            $('layerSettings').hidden = !layer;
            $('layerActions').hidden = !layers.length;
            $('layerMany').hidden = layers.length < 2;
            $('layerMany').textContent = T('{count} layers selected. Drag one of them to move them all.', {count: layers.length});
            for (const id of ['layerFile', 'layerFromLibrary']) $(id).disabled = busy || !host.project();
            $('layerHide').hidden = !layers.some(other => drawn(other) || other.hidden);
            $('layerHide').textContent = layers.length && layers.every(other => other.hidden) ? T('Show') : T('Hide');
            $('layerLock').textContent = layers.length && !open ? T('Unlock') : T('Lock');
            $('layerHide').disabled = $('layerLock').disabled = busy;
            for (const id of ['layerDelete', 'layerSplit', 'layerDuplicate']) $(id).disabled = busy || !open;
            follow.fill(layer, busy);
            if (!layer) { settingsOf = null; return; }
            for (const part of ['layerMark', 'layerMarksNote']) $(part).hidden = Boolean(layer.follow);
            const file = fileOf(layer), index = all().indexOf(layer), fixed = busy || layer.locked;
            show($('layerName'), titleOf(layer), fixed);
            const blur = layer.kind === 'blur', now = seat(layer);
            $('layerFacts').textContent = blur ? T('Blurs what lies under it. Drag its sides to fit it.') : file.text ? '' : file.kind === 'image' ? T('Picture, {width} × {height}', {width: file.width, height: file.height})
                : T('{kind}, {seconds} seconds long', {kind: file.moving ? T('Moving picture') : drawn(layer) ? T('Video') : T('Sound'), seconds: tenth(file.duration)});
            $('layerLook').hidden = $('layerOrder').hidden = !drawn(layer);
            $('layerSound').hidden = !Layers.hasSound(file);
            $('layerMute').textContent = layer.muted ? T('Turn sound on') : T('Mute');
            $('layerSeparate').hidden = !drawn(layer);
            // A sound that is picked shows its own settings, not how to add another one.
            if (settingsOf !== layer.id && !drawn(layer)) setTimeout(() => $('layerSettings').scrollIntoView?.({block: 'start'}), 0);
            settingsOf = layer.id;
            $('layerSoundEffects').hidden = drawn(layer);
            $('layerSoundHint').hidden = !drawn(layer);
            for (const key of ['noise_cancel', 'voice_isolation']) { $('layer_' + key).checked = layer[key]; $('layer_' + key).disabled = fixed; }
            $('layerColourReset').hidden = !(layer.brightness !== 1 || layer.contrast !== 1 || layer.saturation !== 1);
            $('layerColourReset').disabled = fixed;
            for (const id of ['layerMute', 'layerSeparate']) $(id).disabled = fixed;
            for (const [id, field] of Object.entries(FIELDS)) show($(id), hundredth(now[field.key] * (field.times || 1)), fixed);
            for (const [id, key] of Object.entries(WORDS)) { $(id).value = layer[key]; $(id).disabled = fixed; }
            $('layerBlurRow').hidden = !blur;
            $('layerSpeedRow').hidden = file.kind === 'image';
            $('layerTextLook').hidden = layer.kind !== 'text';
            if (layer.kind === 'text') drawTextPanel(file.text, fixed);
            $('layerEnterRow').hidden = layer.enter === 'none';
            $('layerLeaveRow').hidden = layer.leave === 'none';
            $('layerMark').textContent = markHere(layer) ? T('Remove this mark') : T('Mark this place');
            $('layerMarksClear').hidden = !layer.points.length;
            $('layerMarksNote').textContent = layer.points.length === 1 ? T('Now move the red line, then move the layer. It glides from the mark to there.')
                : layer.points.length ? T('{count} marks. It glides from one to the next.', {count: layer.points.length}) : '';
            $('layerMark').disabled = $('layerMarksClear').disabled = fixed;
            $('layer_key').checked = layer.key;
            $('layer_key').disabled = $('layerKeyPick').disabled = fixed;
            $('layerKeyRow').hidden = !layer.key;
            $('layerKeyPick').textContent = choosing === layer.id ? T('Cancel') : T('Pick it on the layer');
            $('layerPictureLook').hidden = $('layerCropRow').hidden = blur;
            fillCutOut(layer, file, fixed);
            $('layerLoopRow').hidden = file.kind === 'image';
            $('layer_loop').checked = layer.loop;
            $('layer_loop').disabled = fixed;
            $('layerForward').disabled = fixed || index === all().length - 1;
            $('layerBack').disabled = fixed || index === 0;
            $('layerCrop').textContent = cropping === layer.id ? T('Done cropping') : T('Crop');
            $('layerCropReset').hidden = !(layer.crop_left || layer.crop_right || layer.crop_top || layer.crop_bottom);
            $('layerMirror').classList.toggle('on', layer.mirror);
            $('layerBehindRow').hidden = layer.kind === 'blur';
            $('layer_behind').checked = layer.behind; $('layer_behind').disabled = fixed;
            $('layerMirror').setAttribute('aria-pressed', String(layer.mirror));
            for (const id of ['layerCrop', 'layerCropReset', 'layerMirror', 'layerCorner', ...Object.keys(PLACES)]) $(id).disabled = fixed;
            $('layerLockedNote').hidden = !layer.locked;
        }
        /** Set the volume of several layers as one step. `volumes` names them by their id. */
        function setVolumes(volumes) {
            change(() => { for (const layer of all()) if (volumes[layer.id] !== undefined) layer.volume = volumes[layer.id]; });
        }
        /** What the toolbar needs to know of the selected layers: how many there are, and what a single one is. */
        function chosen() {
            const layer = selected();
            return {count: selection().length, layer: layer && {id: layer.id, kind: layer.kind, drawn: drawn(layer), sound: Layers.hasSound(fileOf(layer))}};
        }

        function drawTextPanel(spec, fixed) {
            const fonts = host.fonts();
            if ([...$('layer_font').options].map(option => option.textContent).join() !== fonts.map(([name]) => name).join()) $('layer_font').replaceChildren(...fontOptions(fonts));
            if (document.activeElement !== $('layer_text')) $('layer_text').value = spec.text;  // never under the hands of someone who types
            const look = {...OLDER_TEXT, ...spec};
            for (const [id, key] of Object.entries(TEXT_LOOK)) show($(id), look[key], fixed);
            $('layerRestRow').hidden = !spec.text.includes('\n');
            $('layerGlowColour').hidden = !look.glow;
            $('layer_text').disabled = $('layerTextLikeCaptions').disabled = fixed;
        }

        /** A box of the panel changed. A slider shows its change while it moves and is saved when it is let go. */
        function typed(input, field, done) {
            const project = host.project(), layer = selected();
            if (!layer || host.busy() || layer.locked) return;
            sliding ??= copy(project.layers);
            const [low, high] = Layers.LAYER_LIMITS[field.key], value = Number(input.value) / (field.times || 1);
            if (input.value !== '' && Number.isFinite(value)) {
                // A new start moves the layer as it is; only a new length makes it longer or shorter.
                if (Layers.PLACE.includes(field.key)) settle(layer, {[field.key]: value});
                else if (field.key === 'speed') {
                    // The same part of the clip plays, in less time or in more, and the marks stay on what they were set on.
                    const from = sliding.find(other => other.id === layer.id), slower = from.speed / within(value, low, high);
                    Object.assign(layer, {speed: within(value, low, high), duration: from.duration * slower, points: from.points.map(point => ({...point, t: Math.round(point.t * slower * 1000) / 1000}))});
                } else layer[field.key] = field.key === 'start' ? within(value, 0, Math.max(0, project.duration - layer.duration)) : within(value, low, high);
                if (field.key === 'volume' && value > 0) layer.muted = false;  // a volume is set to be heard
                Layers.fitLayerTime(layer, fileOf(layer), project.duration);
            }
            if (!done) {
                show(input, input.value, false);
                return;
            }
            const before = sliding;
            sliding = null;
            if (tooManyVideos()) {
                project.layers = before;
                host.say(TOO_MANY_VIDEOS, true);
            } else if (JSON.stringify(before) !== JSON.stringify(project.layers)) {
                host.remember(before);
                host.changed();
                return;
            }
            redraw();
        }

        /** A box that holds a word or a colour changed. */
        function chooseWord(key, value) {
            const layer = selected();
            if (!layer || host.busy() || layer.locked || layer[key] === value) return;
            change(() => { layer[key] = value; });
            if (key === 'filter') askForPreviews(host.project());
        }

        /** Take a colour away, or stop that. The first time, the colour that fills the picture's edge is taken: that is the screen. */
        function toggleKey() {
            const layer = selected();
            if (!layer || host.busy() || layer.locked) return;
            const inner = shown.get(layer.id)?.inner, found = $('layer_key').checked && layer.key_color === Layers.LAYER_COLOURS.key_color && inner ? Key.guess(inner) : null;
            choosing = null;
            change(() => { layer.key = $('layer_key').checked; if (found) layer.key_color = found; });
        }

        /** The next press on the layer picks the colour that is taken away. */
        function choosePlace() {
            const layer = selected();
            if (!layer || host.busy() || layer.locked) return;
            choosing = choosing === layer.id ? null : layer.id;
            if (choosing) {
                video.pause();
                if (!Layers.layerVisible({...layer, hidden: false}, drawnAt())) video.currentTime = layer.start + 0.01;
                host.say(T('Click the colour to remove on the layer.'));
            }
            drawPanel();
        }

        function pickColour(event, layer) {
            const {inner} = shown.get(layer.id), at = name => parseFloat(inner.style[name]);
            // The place inside the box is given along the box's own sides, however it is turned or mirrored.
            const colour = Key.colourAt(inner, (event.offsetX - at('left')) / at('width'), (event.offsetY - at('top')) / at('height'));
            choosing = null;
            if (colour) change(() => { layer.key_color = colour; }); else drawPanel();
        }

        function resetColours() {
            const layer = selected();
            if (!layer || host.busy() || layer.locked) return;
            change(() => Object.assign(layer, {brightness: 1, contrast: 1, saturation: 1}));
        }

        /** Mark where the layer is at the red line, or take the mark there away. Between two marks it glides, grows and turns. */
        function toggleMark() {
            const layer = selected();
            if (!layer || !drawn(layer)) return false;
            if (host.busy() || layer.locked || layer.follow) return true;
            if (!Layers.layerVisible({...layer, hidden: false}, drawnAt())) { host.say(T('Move the red line to a moment when the layer shows, then mark its place.'), true); return true; }
            const here = markHere(layer);
            if (!here && layer.points.length >= Layers.MOST_POINTS) { host.say(T('A layer can have up to {count} marks.', {count: Layers.MOST_POINTS}), true); return true; }
            video.pause();
            change(() => {
                const place = Layers.placeAt(layer, drawnAt());
                if (!here) putMark(layer, place);
                else if (layer.points.length > 1) layer.points = layer.points.filter(point => point !== here);
                else clearMarks(layer, place);
            });
            return true;
        }

        /** Without marks a layer stays where it is now. */
        function clearMarks(layer, place) {
            layer.points = [];
            if (layer.kind === 'blur') layer.height = within(tenth(layer.height * place.width / layer.width), ...Layers.LAYER_LIMITS.height);
            settle(layer, {...place, rotation: shortestTurn(place.rotation)});
        }

        function flip(id, key) {
            if (host.busy() || !find(id)) return;
            change(() => { const layer = find(id); layer[key] = !layer[key]; });
        }

        /** Hide or lock every selected layer; when all of them are, show or unlock them. */
        function flipAll(key) {
            const layers = selection();
            if (host.busy() || !layers.length) return;
            const on = !layers.every(layer => layer[key]);
            change(() => { for (const layer of layers) layer[key] = on; });
        }

        function mirror() {
            const layer = selected();
            if (!layer || host.busy() || layer.locked) return;
            change(() => { layer.mirror = !layer.mirror; });
        }

        /** Move the selected layer one place towards the front (1) or the back (-1). */
        function restack(step) {
            const layer = selected(), from = all().indexOf(layer), to = from + step;
            if (!layer || host.busy() || layer.locked || to < 0 || to >= all().length) return;
            change(project => { project.layers.splice(from, 1); project.layers.splice(to, 0, layer); });
        }

        function rename() {
            const layer = selected(), name = $('layerName').value.replace(/\s+/g, ' ').trim().slice(0, 120);
            if (!layer || host.busy() || layer.locked) return;
            if (name && name !== titleOf(layer)) change(() => { layer.name = name; });
            else drawPanel();
        }

        function repeat() {
            const layer = selected();
            if (!layer || host.busy() || layer.locked) return;
            change(project => { layer.loop = $('layer_loop').checked; Layers.fitLayerTime(layer, fileOf(layer), project.duration); });
        }

        /** Delete the selected layers. Their files stay in the project for a while, so undo brings them back. */
        function remove() {
            if (host.busy() || !selection().length) return;
            const gone = new Set(changeable());
            if (gone.size) change(project => { project.layers = project.layers.filter(layer => !gone.has(layer)); picked.clear(); cropping = null; });
        }

        /** Put new layers into the project, each made from one that is there, and select them. */
        function addCopies(sources, make, join) {
            if (all().length + sources.length > Layers.MOST_LAYERS) { host.say(TOO_MANY_LAYERS, true); return; }
            const copies = new Map(sources.map(layer => [layer.id, {...copy(layer), ...make(layer), locked: false, id: newId()}]));
            const chosen = picked;
            picked = new Set([...copies.values()].map(layer => layer.id));
            if (!change(project => { project.layers = join(project.layers, copies); })) { picked = chosen; redraw(); }
        }

        /** A second copy of each selected layer, at the same time, a little to the side and just in front of it. */
        function duplicate() {
            const sources = selection(), aside = (layer, key) => within(layer[key] + COPY_SHIFT, ...Layers.LAYER_LIMITS[key]);
            if (host.busy() || !sources.length) return;
            const shifted = place => ({x: aside(place, 'x'), y: aside(place, 'y')});
            addCopies(sources, layer => ({...shifted(layer), points: layer.points.map(point => ({...point, ...shifted(point)}))}),
                      (layers, copies) => layers.flatMap(layer => copies.has(layer.id) ? [layer, copies.get(layer.id)] : [layer]));
        }

        /** Give a video layer's sound a block of its own, which can be moved and cut without the picture. The video itself falls silent. */
        function separateSound() {
            const layer = selected();
            if (!layer || !drawn(layer) || !Layers.hasSound(fileOf(layer)) || host.busy() || layer.locked) return;
            addCopies([layer], () => ({kind: 'audio', name: `Sound of ${layer.name}`.slice(0, 120), hidden: false, muted: false}),
                      (layers, copies) => { layer.muted = true; return [...layers, ...copies.values()]; });
        }

        /** Put a blur box in the middle of the picture, from the red line on. It needs no file, so it is there at once. */
        function addBlur() {
            const project = host.project();
            if (!project?.duration || host.busy()) return;
            if (all().length >= Layers.MOST_LAYERS) { host.say(TOO_MANY_LAYERS, true); return; }
            const box = Layers.fullLayer({id: newId(), kind: 'blur', media: null, name: 'Blur box', start: Math.min(drawnAt(), project.duration - Layers.SHORTEST)});
            Layers.fitLayerTime(box, {kind: 'image'}, project.duration);
            if (host.pane() !== 'layer') host.openPane('layer');
            picked = new Set([box.id]);
            cropping = null;
            change(() => { project.layers = [...project.layers, box]; });
        }

        // Texts and stickers

        /** The look of the captions, as a text says it. */
        function captionLook() {
            const {font, color, outline, outline_color: edge, size, background, background_opacity: plate, background_color: box, greek_match: greek} = host.captionStyle();
            return {font, color, outline_color: edge, greek_match: Boolean(greek), glow: 0, outline: within(tenth(outline / 3.6 / size * 100), 0, 20),
                    plate: background ? plate : 0, plate_color: box};
        }

        const lettersWide = file => file.width / file.em;

        /** Put a picture that the app has just made on the video, from the red line on. `quiet` leaves what is selected as it is. */
        function addMade(kind, {media, entry}, width, more = {}, quiet = false) {
            const project = host.project();
            const layer = Layers.fullLayer({id: newId(), kind, media, name: entry.name, width, start: Math.min(drawnAt(), project.duration - Layers.SHORTEST), ...more});
            Layers.fitLayerTime(layer, entry, project.duration);
            if (!quiet) {
                if (host.pane() !== 'layer') host.openPane('layer');
                picked = new Set([layer.id]);
                cropping = choosing = null;
            }
            change(() => { project.layer_media[media] = entry; project.layers = [...project.layers, layer]; });
        }

        const mayAdd = () => {
            if (!host.project()?.duration || host.busy()) return false;
            if (all().length < Layers.MOST_LAYERS) return true;
            host.say(TOO_MANY_LAYERS, true);
            return false;
        };
        /** Hide a face in one go: a round blur over the whole video, and then the click on the face. */
        async function hideFace() {
            if (!mayAdd()) return;
            const project = host.project(), box = Layers.fullLayer({id: newId(), kind: 'blur', media: null, name: 'Hidden face', start: 0, duration: project.duration, blur: 100, radius: 100, width: 25, height: 16, y: 35});
            Layers.fitLayerTime(box, {kind: 'image'}, project.duration);
            if (host.pane() !== 'layer') host.openPane('layer');
            picked = new Set([box.id]);
            cropping = null;
            change(() => { project.layers = [...project.layers, box]; });
            host.openTool('follow');
            $('followHow').value = 'cover';
            await follow.pick(box);
        }
        const ask = (what, body) => host.api(`/api/captions/${host.project().id}/${what === 'track-face' ? what : 'layers/' + what}`, 'POST', body);

        /** A new text, in the look of the captions and a little larger, ready to be typed over. */
        async function addText() {
            if (!mayAdd()) return;
            video.pause();
            const project = host.project(), made = await ask('text', {text: NEW_TEXT, ...captionLook()});
            if (host.project()?.id !== project.id) return;
            const letters = project.height * host.captionStyle().size / 100 * 1.3;
            addMade('text', made, within(tenth(lettersWide(made.entry) * letters / project.width * 100), 1, 90), {y: 30});
            $('layer_text').focus?.();
            $('layer_text').select?.();
        }

        /** A ready title (captions_titles.js) as a new text, ready to be typed over. */
        async function addTitle(title) {
            if (!mayAdd()) return;
            video.pause();
            const project = host.project(), made = await ask('text', {text: title.words, ...title.look});
            if (host.project()?.id !== project.id) return;
            const width = within(tenth(lettersWide(made.entry) * project.height * title.size / 100 / project.width * 100), 1, 86);
            addMade('text', made, width, {...title.layer, x: title.side ? tenth(title.side + width / 2) : 50});
            $('layer_text').focus?.();
            $('layer_text').select?.();
        }

        /** Press on a ready title: the selected text takes its look and keeps its words, or a new text is made. */
        const pressTitle = title => run(() => selected()?.kind === 'text' ? rewrite(title.look, {shadow: title.layer.shadow || 0}) : addTitle(title));

        /** Keep a drawing on the video, where it was drawn. Returns whether it is there. */
        async function addDrawing(file, quiet) {
            if (!mayAdd()) return false;
            const form = new FormData(), project = host.project();
            form.append('file', file, 'drawing.png');
            const made = await ask('drawing', form);
            if (host.project()?.id !== project.id) return false;
            addMade('image', made, made.place.width, {x: made.place.x, y: made.place.y}, quiet);
            return true;
        }

        async function addEmoji(emoji) {
            if (!mayAdd()) return;
            video.pause();
            const project = host.project(), made = await ask('emoji', {emoji});
            if (host.project()?.id === project.id) addMade('image', made, 25, {enter: 'pop', enter_time: 0.2});
        }

        /** Draw the selected text again with something changed. Its letters keep their size, so the layer gets wider or narrower with the words. */
        async function rewrite(changes, more = {}) {
            const layer = selected();
            if (layer?.kind !== 'text' || host.busy() || layer.locked) return;
            const {id} = layer, asked = host.project().id, {text: old} = fileOf(layer), spec = {...old, ...changes};
            if (!spec.text.trim() || JSON.stringify(spec) === JSON.stringify(old)) return;
            const number = ++writing.count, {media, entry} = await ask('text', spec);
            const project = host.project(), now = project?.id === asked && find(id);
            if (number !== writing.count || !now || host.busy()) return;  // something newer was typed, or it is gone
            const before = copy(project.layers), grown = lettersWide(entry) / lettersWide(fileOf(now));
            project.layer_media[media] = entry;
            if (now.name === fileOf(now).name) now.name = entry.name;
            const wider = width => within(Math.round(width * grown * 1000) / 1000, ...Layers.LAYER_LIMITS.width);
            Object.assign(now, {...more, media, width: wider(now.width), points: now.points.map(point => ({...point, width: wider(point.width)}))});
            if (writing.undo !== id) host.remember(before);
            writing.undo = 'text' in changes ? id : null;
            host.changed();
        }

        function typeText() {
            clearTimeout(writing.timer);
            writing.timer = setTimeout(() => run(() => rewrite({text: $('layer_text').value})), TYPING_PAUSE);
        }

        /** The text box lost the keyboard: what was typed last is drawn at once, and the next typing is a step of its own. */
        function endTyping() {
            clearTimeout(writing.timer);
            const {value} = $('layer_text');
            run(async () => { await rewrite({text: value}); writing.undo = null; if (!value.trim()) drawPanel(); });
        }

        function showStickers() {
            $('layerStickers').open = true;
            $('layerStickers').scrollIntoView?.({block: 'nearest'});
        }

        // Without its background

        let cutting = null;  // the layer whose background is being taken away
        async function cutOut() {
            const layer = selected();
            if (!layer || host.busy() || layer.locked) return;
            const file = fileOf(layer);
            if (file.cut_from) {
                const old = host.project().layer_media[file.cut_from];
                if (!old) throw Error(T('The file with its background is no longer in this project.'));
                change(() => { Object.assign(layer, {media: file.cut_from, source_start: Math.round((layer.source_start + (file.cut_at || 0)) * 1000) / 1000}); Layers.fitLayerTime(layer, old, host.project().duration); });
                return;
            }
            const long = layer.loop ? file.duration : layer.duration * layer.speed, asks = {media: layer.media, second: layer.loop ? 0 : layer.source_start, length: file.kind === 'image' ? 1 : long};
            cutting = {token: Math.random().toString(36).slice(2), id: layer.id, project: host.project().id, media: layer.media};
            try { await host.job('layers/cut-out', {...asks, token: cutting.token}); }
            catch (error) { cutting = null; if (error.setupHint) window.openAISetup?.(error.setupHint); throw error; }
        }

        /** The background is gone from what was asked for: the layer shows the new file from now on. */
        function cutOutDone() {
            const project = host.project(), made = project?.cut_out, wanted = cutting;
            cutting = null;
            if (!wanted || !made || made.token !== wanted.token || project.id !== wanted.project) return;
            const layer = find(wanted.id), file = project.layer_media[made.media];
            if (!layer || !file || layer.media !== wanted.media) return;
            change(() => {
                Object.assign(layer, {media: made.media, key: false, source_start: Math.max(0, Math.round((layer.source_start - (file.cut_at || 0)) * 1000) / 1000)});
                Layers.fitLayerTime(layer, file, project.duration);
            });
        }

        /** Say how long it would take, for a video. */
        let askedFor = '';
        function fillCutOut(layer, file, fixed) {
            const can = ['image', 'video'].includes(layer.kind) && !file.text, back = Boolean(file.cut_from);
            $('layerCutOutRow').hidden = !can;
            $('layerCutOut').disabled = fixed;
            $('layerCutOut').textContent = back ? T('Bring the background back') : T('Remove the background');
            if (!can || back || fixed || host.openTool === undefined) { $('layerCutOutNote').textContent = ''; askedFor = ''; return; }
            const now = [layer.id, layer.media, layer.duration, layer.speed].join();
            if (now === askedFor) return;
            askedFor = now;
            $('layerCutOutNote').textContent = '';
            ask('cut-out', {media: layer.media, length: file.kind === 'image' ? 1 : layer.duration * layer.speed, estimate: true})
                .then(({seconds}) => { if (askedFor === now) $('layerCutOutNote').textContent = `${T('Works best with one person or thing clearly in front. In a crowd, parts go missing.')} ${CaptionBetter.about(seconds)}`; }).catch(() => {});
        }

        /** Put the layer on a face the app finds at the red line. */
        async function putOnFace() {
            const layer = selected();
            if (!layer || host.busy() || layer.locked) return;
            video.pause();
            const {id} = layer, found = await ask('track-face', {time: drawnAt(), target: $('layerFaceSpot').value});
            const now = find(id);
            if (!found.found) throw Error(found.message || T('No face was found at this moment. Move the red line and try again.'));
            if (!now || host.busy()) return;
            change(() => settle(now, {x: found.x, y: found.y, width: within(found.scale, 10, 80)}));
            host.say(T('Placed on the face. To follow it, mark this place, move the red line and press the button again.'));
        }

        function selectAll() {
            if (host.pane() !== 'layer' || !all().length) return false;
            picked = new Set(all().map(layer => layer.id));
            if (picked.size > 1) cropping = null;
            redraw();
            return true;
        }

        /** Leave cropping, or let go of the selected layers. False when there was nothing to leave. */
        function leave() {
            if (cropping || choosing) { cropping = choosing = null; drawPanel(); return true; }
            if (!selection().length) return false;
            deselect();
            return true;
        }

        // The clipboard

        /** Ctrl+C on selected layers: the clipboard gets a line of text that stands for them. False when no layer is selected. */
        function takeCopy(clipboard) {
            const layers = selection();
            if (!layers.length) return false;
            const names = layers.map(layer => layer.name).join(', ');
            copied = {project: host.project().id, layers: copy(layers), words: `Media Grabber layer: ${names}`};
            clipboard.setData('text/plain', copied.words);
            host.say(layers.length === 1 ? T('Layer copied. Paste it with Ctrl + V at the red line.') : T('{count} layers copied. Paste them with Ctrl + V at the red line.', {count: layers.length}));
            return true;
        }

        /** Ctrl+V: a copied picture or file becomes a layer, and copied layers appear again at the red line. False when it holds neither. */
        function paste(clipboard) {
            const files = [...clipboard.files];
            if (files.length) {
                // Windows calls every copied picture "image.png".
                addFiles(files.map(file => file.name === 'image.png' ? new File([file], 'Pasted picture.png', {type: file.type}) : file));
                return true;
            }
            if (!copied || clipboard.getData('text/plain') !== copied.words) return false;
            const project = host.project();
            if (host.busy()) return true;
            if (copied.project !== project.id || copied.layers.some(layer => layer.media && !project.layer_media[layer.media])) {
                host.say(T('Layers can only be pasted into the project they were copied from.'), true);
                return true;
            }
            const first = Math.min(...copied.layers.map(layer => layer.start)), at = Math.min(drawnAt(), project.duration - Layers.SHORTEST);
            if (host.pane() !== 'layer') host.openPane('layer');
            addCopies(copied.layers, layer => Layers.fitLayerTime({...layer, hidden: false, start: at + layer.start - first}, fileOf(layer), project.duration),
                      (layers, copies) => [...layers, ...copies.values()]);
            return true;
        }

        // Adding

        /** Add files one after another; `at` is where they were dropped on the preview, in % of the frame. */
        function addFiles(files, at = null) {
            if (!host.project()?.duration) return;
            if (host.busy()) { host.say(T('The app is still working on this project. Try again when it is done.'), true); return; }
            const usable = files.filter(file => CAN_BE_A_LAYER.test(file.name));
            if (!usable.length) { host.say(NOT_A_LAYER, true); return; }
            waiting = usable.map((file, number) => ({file, at: at && {x: within(at.x + number * COPY_SHIFT, 0, 100), y: within(at.y + number * COPY_SHIFT, 0, 100)}}));
            addNext();
        }

        /** Take the next waiting file. One that cannot be added stops the rest, so that its message stays to be read. */
        function addNext() {
            if (waiting.length) run(() => add(waiting.shift()).catch(error => { waiting = []; throw error; }));
        }

        async function add(source) {
            const project = host.project();
            if (!project || host.busy()) return;
            // The first picture of a song belongs behind its words, for all of it.
            if (CAN_LIE_BEHIND.test(source.file?.name || source.path || '') && host.plainBehind?.()) { host.putBehind(source); return; }
            if (all().length >= Layers.MOST_LAYERS) throw Error(TOO_MANY_LAYERS);
            // A new layer starts at the red line. When that moment is full of videos, say so before the file is sent.
            const playing = all().filter(layer => layer.kind === 'video' && Layers.layerVisible(layer, drawnAt())).length;
            if (CLIP.test(source.file?.name || source.path) && playing >= Layers.MOST_VIDEOS_AT_ONCE) {
                throw Error(T('{count} videos already play at this moment. Move the red line to another moment, or move or shorten one of them.', {count: playing}));
            }
            video.pause();
            await host.save();
            const form = new FormData();
            form.append('revision', host.project().revision);
            form.append('time', drawnAt().toFixed(3));
            if (source.file) form.append('file', source.file); else if (source.effect) form.append('effect', source.effect); else if (source.sound) form.append('sound', source.sound); else form.append('path', source.path);
            if (source.at) for (const side of ['x', 'y']) form.append(side, source.at[side].toFixed(1));
            awaited = copy(all());
            // Nothing else changes while the file is on its way, so the layer joins the project as it was saved.
            host.working(T('Adding your layer…'));
            try {
                host.adopt(await host.api(`/api/captions/${project.id}/layers`, 'POST', form));
            } catch (error) {
                awaited = null;
                host.idle();
                throw error;
            }
        }

        /** Have the preview copies made that are missing: of a layer from before layers existed, and of files with a colour filter. Each is asked for once. */
        function askForPreviews(project) {
            if (project.state === 'busy') return;
            const missing = [];
            for (const layer of all()) {
                const file = layer.media && project.layer_media[layer.media];
                if (!file) continue;
                if (file.kind !== 'image' && !file.preview) missing.push(`${project.id} ${layer.media}`);
                if (layer.kind !== 'audio' && layer.filter !== 'none' && !layer.key && !file.looks?.[layer.filter]) missing.push(`${project.id} ${layer.media} ${layer.filter}`);
            }
            if (!missing.some(name => !previewsAsked.has(name))) return;
            missing.forEach(name => previewsAsked.add(name));
            host.save().then(() => host.api(`/api/captions/${project.id}/layers/previews`, 'POST', {revision: host.project().revision}))
                .then(next => { if (host.project()?.id === next.id) host.adopt(next); }, () => {});
        }

        /** The editor has a project from the app: one that was opened, or the same one after a job. */
        function projectChanged() {
            const project = host.project();
            if (project.id !== openProject) {
                openProject = project.id;
                picked.clear();
                waiting = [];
                cropping = choosing = awaited = sliding = null;
            }
            if (awaited && project.state !== 'busy') {
                const known = new Set(awaited.map(layer => layer.id)), fresh = all().find(layer => !known.has(layer.id)), before = awaited;
                awaited = null;
                if (fresh) {
                    host.remember(before);
                    picked = new Set([fresh.id]);
                    cropping = null;
                    host.openPane('layer');
                    if (!Layers.layerVisible(fresh, drawnAt())) video.currentTime = fresh.start;
                }
            }
            askForPreviews(project);
            follow.load();
            drawPanel();
            if (project.state === 'error') waiting = [];
            // The editor finishes taking in this project first.
            else if (project.state === 'ready' && waiting.length) Promise.resolve().then(addNext);
        }

        $('layerHideFace').onclick = $('layerHideFaceToo').onclick = () => run(hideFace);
        for (const [id, field] of Object.entries(FIELDS)) {
            const input = $(id);
            if (input.type === 'range') input.oninput = () => typed(input, field, false);
            input.onchange = () => typed(input, field, true);
        }
        $('layerName').onchange = rename;
        $('layer_loop').onchange = repeat;
        $('layerForward').onclick = () => restack(1);
        $('layerBack').onclick = () => restack(-1);
        $('layerHide').onclick = () => flipAll('hidden');
        $('layerLock').onclick = () => flipAll('locked');
        $('layerDelete').onclick = remove;
        $('layerDuplicate').onclick = duplicate;
        $('layerSplit').onclick = split;
        $('layerMirror').onclick = mirror;
        $('layer_behind').onchange = () => { const layer = selected(); if (layer && !layer.locked && layer.behind !== $('layer_behind').checked) flip(layer.id, 'behind'); };
        $('layerMute').onclick = () => { const layer = selected(); if (layer && !layer.locked) flip(layer.id, 'muted'); };
        $('layerSeparate').onclick = separateSound;
        for (const key of ['noise_cancel', 'voice_isolation']) $('layer_' + key).onchange = () => chooseWord(key, $('layer_' + key).checked);
        $('layerBlurAdd').onclick = addBlur;
        $('layerTextAdd').onclick = () => run(addText);
        CaptionTitles.show($('titles'), pressTitle);
        for (const button of document.querySelectorAll('#layerStickers .emojiBtn')) button.onclick = () => run(() => addEmoji(button.dataset.emoji));
        $('layer_text').oninput = typeText;
        $('layer_text').onchange = endTyping;
        for (const [id, key] of Object.entries(TEXT_LOOK)) {
            const input = $(id);
            if (input.type === 'range') input.oninput = () => show(input, input.value, false);
            input.onchange = () => run(() => rewrite({[key]: input.type === 'range' ? Number(input.value) : input.value}));
        }
        $('layerTextLikeCaptions').onclick = () => run(() => rewrite(captionLook()));
        $('layerCutOut').onclick = () => run(cutOut);
        $('layerFace').onclick = () => run(putOnFace);
        $('layerColourReset').onclick = resetColours;
        $('layer_key').onchange = toggleKey;
        $('layerKeyPick').onclick = choosePlace;
        $('layerMark').onclick = toggleMark;
        $('layerMarksClear').onclick = () => { const layer = selected(); if (layer && !layer.locked && !host.busy()) change(() => clearMarks(layer, Layers.placeAt(layer, drawnAt()))); };
        for (const [id, key] of Object.entries(WORDS)) $(id).onchange = () => chooseWord(key, $(id).value);
        $('layerCrop').onclick = () => { const layer = selected(); if (layer) crop(layer.id); };
        $('layerCropReset').onclick = resetCrop;
        $('layerCorner').onclick = toCorner;
        for (const [id, part] of Object.entries(PLACES)) $(id).onclick = () => fillPart(part);
        $('layerFile').onchange = () => {
            const files = [...$('layerFile').files];
            $('layerFile').value = '';
            if (files.length) addFiles(files);
        };
        $('layerFromLibrary').onclick = () => window.chooseSavedFile({
            title: T('Choose a picture, video or sound'), types: ['image', 'video', 'audio'],
            other: [T('From this PC'), () => $('layerFile').click()], done: file => run(() => add({path: file.full_path})),
        });
        for (const grip of $('layerFrame').children) {
            grip.onpointerdown = grip.dataset.corner ? startResize : grip.dataset.side ? startCrop : startTurn;
            if (!grip.dataset.corner && !grip.dataset.side) grip.ondblclick = () => { const layer = selected(); if (layer && !layer.locked && !host.busy() && seat(layer).rotation) change(() => settle(layer, {rotation: 0})); };
        }
        // A press on the picture itself, beside every layer, lets go of the selected layer.
        $('stage').addEventListener('pointerdown', event => {
            if (picked.size && host.pane() === 'layer' && [$('stage'), $('video'), $('stageLayers')].includes(event.target)) deselect();
        });
        $('timeline').addEventListener('pointerdown', () => { onPreview = false; });
        // Files dropped on the preview become layers where they were dropped.
        const holdsFiles = event => Boolean(host.project()?.duration) && [...event.dataTransfer?.types || []].includes('Files');
        const stage = $('stage');
        stage.addEventListener('dragover', event => {
            if (!holdsFiles(event)) return;
            event.preventDefault();
            event.dataTransfer.dropEffect = 'copy';
            stage.classList.add('dropping');
        });
        stage.addEventListener('dragleave', event => { if (!stage.contains(event.relatedTarget)) stage.classList.remove('dropping'); });
        stage.addEventListener('drop', event => {
            stage.classList.remove('dropping');
            if (!holdsFiles(event)) return;
            event.preventDefault();
            const box = stage.getBoundingClientRect();
            addFiles([...event.dataTransfer.files], {x: (event.clientX - box.left) / box.width * 100, y: (event.clientY - box.top) / box.height * 100});
        });
        // Many layers scroll up and down; the buttons beside the rows move with them.
        for (const name of ['layer', 'sound']) {
            const lanes = $(name + 'Lanes'), labels = $(name + 'Labels');
            labels.onscroll = () => { lanes.scrollTop = labels.scrollTop; };
            lanes.onscroll = () => { labels.scrollTop = lanes.scrollTop; };
        }

        /** The panel's numbers follow the red line when the layer moves, except while one of them is being changed. */
        let shownAt = null;
        function followTime() {
            const layer = selected();
            if (!layer || !glides(layer) || !video.paused || sliding || drawnAt() === shownAt || $('layerSettings').contains(document.activeElement)) return;
            shownAt = drawnAt();
            drawPanel();
        }

        return {tick() { drawStage(); drawFrame(); followTime(); }, drawRows, drawPanel, projectChanged, remove, chosen, setVolumes, addFile: file => add({file}), addEffect: effect => add({effect}), addOwnSound: sound => add({sound}), letGo: () => { if (picked.size) deselect(); }, addBlur, addText: () => run(addText), addDrawing, follow, cutOutDone, showStickers,
                split, trim, toggleMark, duplicate, selectAll, leave, nudge, takeCopy, paste};
    }

    return {mount, restingPlace, shortestTurn, clipSecond};
})();
if (typeof module !== 'undefined' && module.exports) module.exports = CaptionLayerEditor;
