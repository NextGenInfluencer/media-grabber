/* Two sound tools of Captions Studio: the volume line, which makes the main sound louder and softer from moment to moment,
   and recording your own voice.

   The points of the line belong to the main sound's own file, in milliseconds, so they stay with what is heard when the
   video is cut. The export draws the same line (`_volume_line` in composition_render.py). */
const CaptionSound = (() => {
    'use strict';
    const MOST = 40, LOUDEST = 200;
    const parse = text => { try { return text ? JSON.parse(text) : []; } catch { return []; } };

    /** How loud the line is at a millisecond of the file, as a share: 1 leaves the sound as it is. */
    function lineAt(points, at) {
        if (!points.length) return 1;
        const next = points.findIndex(point => point[0] > at);
        if (next === 0) return points[0][1] / 100;
        if (next < 0) return points[points.length - 1][1] / 100;
        const [begin, before] = points[next - 1], [end, after] = points[next];
        return (before + (after - before) * (at - begin) / (end - begin)) / 100;
    }

    /** Samples between -1 and 1 as a WAV file with one channel. */
    function wav(samples, rate) {
        const data = new DataView(new ArrayBuffer(44 + samples.length * 2)), words = (at, text) => [...text].forEach((letter, index) => data.setUint8(at + index, letter.charCodeAt(0)));
        words(0, 'RIFF'); data.setUint32(4, 36 + samples.length * 2, true); words(8, 'WAVEfmt ');
        data.setUint32(16, 16, true); data.setUint16(20, 1, true); data.setUint16(22, 1, true); data.setUint32(24, rate, true);
        data.setUint32(28, rate * 2, true); data.setUint16(32, 2, true); data.setUint16(34, 16, true); words(36, 'data'); data.setUint32(40, samples.length * 2, true);
        samples.forEach((sample, index) => data.setInt16(44 + index * 2, Math.max(-1, Math.min(1, sample)) * 32767, true));
        return data.buffer;
    }

    /** The sounds that come with the app. assets/sounds/sounds.json has the same ones, and says where each recording is from. */
    const EFFECTS = [['whoosh', T('Whoosh')], ['pop', T('Pop')], ['click', T('Click')], ['ding', T('Ding')], ['idea', T('Idea')], ['chimes', T('Chimes')],
        ['coin', T('Coins')], ['boom', T('Boom')], ['drum', T('Drum')], ['drum_roll', T('Drum roll')], ['cymbal', T('Cymbal')], ['gong', T('Gong')],
        ['shutter', T('Camera')], ['typing', T('Typing')], ['heartbeat', T('Heartbeat')], ['scratch', T('Record scratch')], ['laser', T('Laser')],
        ['glass', T('Broken glass')], ['splash', T('Splash')]];

    const MEMES = [['air_horn', T('Air horn')], ['party_horn', T('Party horn')], ['oogah', T('Old car horn')], ['joke', T('Joke drums')], ['crickets', T('Crickets')],
        ['boing', T('Boing')], ['buzzer', T('Buzzer')], ['punch', T('Punch')], ['slap', T('Slap')], ['fart', T('Fart')], ['burp', T('Burp')],
        ['evil_laugh', T('Evil laugh')], ['applause', T('Applause')], ['cheer', T('Cheering')], ['cat', T('Cat')], ['goat', T('Goat')], ['dog', T('Dog')],
        ['rooster', T('Rooster')]];

    let playing = null;
    /** One line for a sound: a press on its name plays it, and + puts it on the video. */
    function soundRow(title, source, host, put) {
        const row = document.createElement('div'), hear = document.createElement('button'), add = document.createElement('button');
        row.className = 'effectRow';
        hear.type = add.type = 'button';
        hear.textContent = '▶ ' + title;
        hear.title = `${title}: ${T('Listen')}`;
        hear.onclick = () => {
            const again = playing && !playing.paused && playing.source === source;
            playing?.pause();
            if (again) return;  // a second press stops it
            playing = Object.assign(new Audio(source), {source, volume: 0.8});
            playing.play()?.catch(() => {});
        };
        add.textContent = '+';
        add.title = T('Add it at the red line');
        add.setAttribute('aria-label', `${title}: ${add.title}`);
        add.onclick = host.act(async () => { playing?.pause(); if (!host.busy()) await put(); });
        row.append(hear, add);
        return row;
    }
    const showEffects = (box, effects, host) => box.replaceChildren(...effects.map(([name, title]) => soundRow(title, `/api/captions/sound-effects/${name}`, host, () => host.addEffect(name))));

    /** The person's own sounds, which are there in every project (my_sounds.py). */
    function mountOwnSounds(host) {
        const $ = id => document.getElementById(id), at = '/api/captions/my-sounds';
        let sounds = [], changing = false;

        function draw() {
            if (!sounds.length) changing = false;
            $('ownSoundEdit').hidden = !sounds.length;
            $('ownSoundEdit').textContent = changing ? T('Done') : T('Edit');
            $('ownSoundEdit').setAttribute('aria-pressed', String(changing));
            $('ownSoundList').replaceChildren(...sounds.map(sound => changing ? changeRow(sound) : soundRow(sound.name, `${at}/${sound.id}`, host, () => host.addOwnSound(sound.id))));
        }

        function changeRow(sound) {
            const row = document.createElement('div'), name = document.createElement('input'), remove = document.createElement('button');
            row.className = 'effectRow changing';
            name.value = sound.name; name.maxLength = 60;
            name.setAttribute('aria-label', T('Name of the sound'));
            name.onchange = host.act(async () => {
                if (!name.value.trim()) { name.value = sound.name; return; }
                ({sounds} = await host.api(`${at}/${sound.id}`, 'PUT', {name: name.value}));
            });
            remove.type = 'button'; remove.textContent = T('Delete');
            remove.onclick = host.act(async () => {
                if (!confirm(T('Delete “{name}” from My sounds? Videos that use it keep it.', {name: sound.name}))) return;
                playing?.pause();
                ({sounds} = await host.api(`${at}/${sound.id}`, 'DELETE'));
                draw();
            });
            row.append(name, remove);
            return row;
        }

        async function add(field, value) {
            const form = new FormData();
            form.append(field, value);
            host.say(T('Adding your sound…'));
            ({sounds} = await host.api(at, 'POST', form));
            draw();
        }
        $('ownSoundFile').onchange = host.act(async () => {
            const files = [...$('ownSoundFile').files];
            $('ownSoundFile').value = '';
            for (const file of files) await add('file', file);
            if (files.length) host.say(Tn(files.length, '{count} sound added to My sounds.', '{count} sounds added to My sounds.'));
        });
        $('ownSoundFromLibrary').onclick = () => host.fromLibrary({title: T('Choose a sound'), types: ['audio', 'video'], first: 'audio', input: 'ownSoundFile',
            done: async file => { await add('path', file.full_path); host.say(Tn(1, '{count} sound added to My sounds.', '{count} sounds added to My sounds.')); }});
        $('ownSoundEdit').onclick = () => { changing = !changing; draw(); };
        host.api(at, 'GET').then(answer => { sounds = answer.sounds; draw(); }).catch(() => {});
    }

    function mount(host) {
        const $ = id => document.getElementById(id), box = $('comp_volume_line'), lane = $('soundLane');
        if ($('effectList')) { showEffects($('effectList'), EFFECTS, host); showEffects($('memeList'), MEMES, host); mountOwnSounds(host); }
        const picture = document.createElementNS('http://www.w3.org/2000/svg', 'svg'), path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
        picture.setAttribute('class', 'volumeLine'); path.setAttribute('vector-effect', 'non-scaling-stroke');
        picture.setAttribute('preserveAspectRatio', 'none'); picture.append(path);
        lane.append(picture);
        const dots = document.createElement('div');
        dots.className = 'volumeDots';
        lane.append(dots);

        // Time in the video and in the file: a sound that was cut plays from several places of its file.
        const pieces = () => host.pieces();
        const inFile = (piece, time) => Math.round((piece.second + (time - piece.start) * piece.speed) * 1000);
        const inVideo = (piece, at) => piece.start + (at / 1000 - piece.second) / piece.speed;
        const ends = piece => [piece.second * 1000, (piece.second + piece.duration * piece.speed) * 1000];

        function save(points) { box.value = points.length ? JSON.stringify(points) : ''; box.dispatchEvent(new Event('change')); }

        function draw() {
            const points = parse(box.value), total = host.duration(), editing = host.editing();
            picture.toggleAttribute('hidden', !points.length && !editing); dots.hidden = !editing;
            lane.classList.toggle('editing', editing);
            if (!total || (!points.length && !editing)) return;
            picture.setAttribute('viewBox', `0 0 ${total} ${LOUDEST}`);
            const height = at => LOUDEST - lineAt(points, at) * 100;
            path.setAttribute('d', pieces().map(piece => {
                const [first, last] = ends(piece), inside = points.map(point => point[0]).filter(at => at > first && at < last);
                return [first, ...inside, last].map((at, index) => `${index ? 'L' : 'M'}${inVideo(piece, at)} ${height(at)}`).join('');
            }).join(''));
            if (!editing) return;
            dots.replaceChildren(...pieces().flatMap(piece => points.map((point, index) => {
                const [first, last] = ends(piece);
                if (point[0] < first - 1 || point[0] > last + 1) return null;
                const dot = document.createElement('i');
                dot.style.left = `${inVideo(piece, point[0]) / total * 100}%`; dot.style.top = `${100 - point[1] / LOUDEST * 100}%`;
                dot.title = `${point[1]}%`;
                dot.onpointerdown = event => drag(event, piece, index);
                dot.ondblclick = event => { event.stopPropagation(); save(points.filter((_, number) => number !== index)); };
                return dot;
            })).filter(Boolean));
        }

        function placeOf(event) {
            const seen = lane.getBoundingClientRect();
            return { time: (event.clientX - seen.left) / seen.width * host.duration(), level: Math.round(Math.max(0, Math.min(1, 1 - (event.clientY - seen.top) / seen.height)) * LOUDEST) };
        }
        function drag(event, piece, index, before = box.value) {
            if (host.busy() || event.button) return;
            event.preventDefault(); event.stopPropagation();
            const points = parse(box.value);
            lane.setPointerCapture(event.pointerId);
            let moved = false;
            lane.onpointermove = now => {
                moved = moved || Math.hypot(now.clientX - event.clientX, now.clientY - event.clientY) > 2;
                if (!moved) return;
                const { time, level } = placeOf(now), low = index ? points[index - 1][0] + 20 : 0, high = index < points.length - 1 ? points[index + 1][0] - 20 : 7200000;
                points[index] = [Math.max(low, Math.min(high, inFile(piece, time))), Math.abs(level - 100) < 6 ? 100 : level];
                box.value = JSON.stringify(points);
                draw();
                host.say(T('Volume here: {percent}%', { percent: points[index][1] }));
            };
            lane.onpointerup = lane.onpointercancel = () => {
                lane.onpointermove = lane.onpointerup = lane.onpointercancel = null;
                const after = box.value;
                box.value = before;
                if (before !== after) save(parse(after));
            };
        }
        /** A press on the sound while its line is open puts a point there, and goes on as a drag of it. */
        function press(event) {
            if (!host.editing()) return false;
            const { time } = placeOf(event), piece = pieces().find(one => time >= one.start && time <= one.start + one.duration), points = parse(box.value);
            if (!piece || host.busy()) return true;
            if (points.length >= MOST) { host.say(T('The volume line can have up to {count} points.', { count: MOST }), true); return true; }
            const at = Math.max(0, inFile(piece, time));
            if (points.some(point => Math.abs(point[0] - at) < 20)) return true;
            const level = Math.round(lineAt(points, at) * 100), next = [...points, [at, level]].sort((one, other) => one[0] - other[0]);
            const before = box.value;
            box.value = JSON.stringify(next);
            draw();
            drag(event, piece, next.findIndex(point => point[0] === at), before);
            return true;
        }
        $('volumeLineClear').onclick = () => { if (!host.busy()) save([]); };

        // ─── Recording ───
        const button = $('recordVoice');
        let recording = null;
        async function begin() {
            if (!navigator.mediaDevices?.getUserMedia) throw Error(T('This window cannot use a microphone.'));
            let stream;
            try { stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 } }); }
            catch (error) {
                throw Error(error.name === 'NotFoundError' ? T('No microphone was found. Connect one and try again.')
                    : T('The microphone cannot be used. In Windows, open Settings, Privacy & security, Microphone, and let desktop apps use it.'));
            }
            const recorder = new MediaRecorder(stream), parts = [], from = host.time();
            recorder.ondataavailable = event => parts.push(event.data);
            recorder.onstop = host.act(async () => {
                stream.getTracks().forEach(track => track.stop());
                host.pause(); recording = null; show();
                const context = new AudioContext();
                try {
                    const heard = await context.decodeAudioData(await new Blob(parts).arrayBuffer()), samples = heard.getChannelData(0);
                    if (heard.duration < 0.3) throw Error(T('That was too short to record anything.'));
                    host.moveTo(from);
                    await host.add(new File([wav(samples, heard.sampleRate)], `${T('My voice')}.wav`, { type: 'audio/wav' }));
                } finally { context.close(); }
            });
            recording = { recorder, began: performance.now() };
            recorder.start(); host.play(); show();
        }
        function show() {
            button.classList.toggle('recording', Boolean(recording));
            button.textContent = recording ? T('Stop recording ({time})', { time: `0:${String(Math.floor((performance.now() - recording.began) / 1000)).padStart(2, '0')}`.replace(/^0:(\d{3,})$/, (_, seconds) => `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`) }) : T('Record my voice');
            if (recording) setTimeout(show, 250);
        }
        button.onclick = host.act(async () => {
            if (recording) { recording.recorder.stop(); return; }
            if (host.busy()) return;
            await begin();
        });
        /** The video came to its end, or the project is left: a recording ends with it. */
        const finish = () => { if (recording?.recorder.state === 'recording') recording.recorder.stop(); };
        return { draw, press, finish };
    }
    return { mount, parse, lineAt, wav };
})();
if (typeof module !== 'undefined' && module.exports) module.exports = CaptionSound;
