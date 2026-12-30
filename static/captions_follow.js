/* Layers that follow a face or a point in Captions Studio: picking what to follow on the preview, the moments the app was unsure
   about, and putting them right. The app does the following itself (face_track.py); captions_layers.js knows where a layer is then. */
const CaptionFollow = (() => {
    'use strict';
    const COVERS = 1.35;  // how large a cover is, in heights of the face, so that a round one holds all of it

    /** Where a layer has to lie beside the thing it follows, to be at `place` while the thing is at `thing` (x, y and size). */
    function besides(place, thing, shape) {
        return {across: (place.x - thing.x) / thing.size, down: (place.y - thing.y) / (thing.size * shape), size: place.width / thing.size};
    }

    /** Where the thing must be, when a layer that lies like `follow` beside it is at `place`. */
    function under(place, follow, shape) {
        const size = place.width / follow.size;
        return {x: place.x - follow.across * size, y: place.y - follow.down * size * shape, size};
    }

    function mount(host) {
        const $ = id => document.getElementById(id), {Layers, video} = host;
        const spots = $('followSpots');
        const drawnAt = () => Layers.drawnSecond(video.currentTime, host.project()?.duration);
        let picking = null;  // the id of the layer for which something is picked on the preview
        let adding = false;  // whether that is one more place of what the layer follows already
        let awaited = null;  // what was picked, while the app follows it
        const asked = new Set();

        /** Get the tracks that the project's layers follow, once each. */
        function load() {
            const project = host.project();
            for (const {follow} of project?.layers || []) {
                if (!follow || Layers.tracks.has(follow.track) || asked.has(follow.track)) continue;
                asked.add(follow.track);
                fetch(host.media(follow.track)).then(answer => answer.ok ? answer.json() : Promise.reject()).then(track => {
                    Layers.tracks.set(follow.track, track);
                    host.redraw();
                }).catch(() => asked.delete(follow.track));
            }
        }

        /** The moments that nobody has looked at yet: [layer, from, to] in seconds of the video. */
        function unsure(only = null) {
            return (host.project()?.layers || []).filter(layer => layer.follow && !layer.hidden && (!only || layer === only))
                .flatMap(layer => Layers.unsureAt(layer).map(([from, to]) => [layer, from, to])).sort((one, other) => one[1] - other[1]);
        }

        // Picking

        /** With `also` the click says where the thing is in this shot too, and everything else stays as it was picked. */
        async function pick(layer = host.selected(), also = false) {
            if (!layer || host.busy() || layer.locked) return;
            if (picking) { letGo(); return; }
            video.pause();
            if (!Layers.layerVisible({...layer, hidden: false, follow: undefined}, drawnAt())) video.currentTime = layer.start + 0.01;
            picking = layer.id;
            adding = also && Boolean(layer.follow);
            spots.hidden = false;
            spots.replaceChildren();
            host.redraw();
            const time = drawnAt(), {faces} = await host.ask('faces', {time});
            if (picking !== layer.id) return;
            for (const face of faces) {
                const spot = document.createElement('button');
                spot.type = 'button';
                spot.title = T('Follow this face');
                spot.setAttribute('aria-label', spot.title);
                Object.assign(spot.style, {left: face.x + '%', top: face.y + '%', width: face.size * 1.2 + '%'});
                spot.onclick = event => { event.stopPropagation(); follow(face.x, face.y); };
                spots.append(spot);
            }
        }

        function letGo() {
            picking = null;
            spots.hidden = true;
            host.redraw();
        }

        spots.onclick = event => {
            const box = spots.getBoundingClientRect();
            follow((event.clientX - box.left) / box.width * 100, (event.clientY - box.top) / box.height * 100);
        };

        function follow(x, y) {
            const layer = host.find(picking), more = adding;
            letGo();
            if (!layer || host.busy()) return;
            const picks = [...(more ? layer.follow.picks || [] : []), [drawnAt(), x, y]];
            awaited = {token: Math.random().toString(36).slice(2), id: layer.id, project: host.project().id, cover: $('followHow').value === 'cover', time: drawnAt(), picks, lies: more ? layer.follow : null};
            host.run(() => host.job('layers/follow', {picks, start: layer.start, duration: layer.duration, token: awaited.token}));
        }

        /** A job of the project has ended. When it followed something for a layer here, the layer lies on it from now on. */
        async function finished() {
            const made = host.project()?.followed, wanted = awaited;
            awaited = null;
            if (!wanted || !made || made.token !== wanted.token || host.project().id !== wanted.project) return;
            const track = await fetch(host.media(made.track)).then(answer => answer.json()), layer = host.find(wanted.id);
            Layers.tracks.set(made.track, track);
            if (!layer || host.busy()) return;
            if (wanted.lies) {
                host.change(() => { layer.follow = {...wanted.lies, track: made.track, since: made.since, picks: wanted.picks}; });
                said(layer);
                return;
            }
            const lies = {track: made.track, since: made.since, across: 0, down: 0, size: 1, turns: false, picks: wanted.picks};
            const thing = Layers.loneAt({...layer, rotation: 0, follow: lies}, wanted.time), face = made.kind === 'face';
            const now = layer.points.length || layer.follow ? Layers.loneAt(layer, wanted.time) : layer;
            const beside = face && wanted.cover ? {across: 0, down: 0, size: COVERS} : besides(now, {x: thing.x, y: thing.y, size: thing.width}, track.shape);
            host.change(() => {
                layer.follow = {...lies, ...beside, turns: face && layer.kind !== 'blur'};
                layer.points = [];
                // A blur box over a face is a little taller than it is wide, and round.
                if (layer.kind === 'blur' && face && wanted.cover) Object.assign(layer, {height: Math.min(400, layer.width * track.shape * 1.1), radius: 100});
            });
            said(layer);
        }

        function said(layer) {
            const left = unsure(layer).length;
            host.say(left ? Tn(left, 'It is followed. {count} moment should be checked.', 'It is followed. {count} moments should be checked.') : T('It is followed all the way.'));
        }

        // Checking

        /** Take the red line to the next moment that should be checked. */
        function next(only = host.selected()) {
            const all = unsure(only?.follow ? only : null);
            if (!all.length) { host.say(T('Every moment is checked.')); return; }
            const [layer, from, to] = all.find(([, begin]) => begin > drawnAt() + 0.05) || all[0];
            video.pause();
            video.currentTime = Math.min(from + 0.1, (from + to) / 2);  // past the cut that it may begin with
            host.select(layer.id);
        }

        const stretchHere = layer => layer?.follow && Layers.unsureAt(layer).find(([from, to]) => from - 0.1 <= drawnAt() && drawnAt() <= to + 0.1);

        /** Somebody looked at the place at the red line. With `thing` they put it right. */
        async function check(layer, thing = null) {
            const {track, since} = layer.follow, {id} = layer, second = drawnAt() - since;
            const made = await host.ask('follow-check', {track, second: Math.max(0, second), ...(thing ? {place: {x: thing.x, y: thing.y, size: thing.size}} : {})});
            Layers.tracks.set(made.track, await fetch(host.media(made.track)).then(answer => answer.json()));
            const now = host.find(id);
            if (!now?.follow || now.follow.track !== track || host.busy()) return;
            host.change(() => { now.follow = {...now.follow, track: made.track}; });
            const left = unsure(now).length;
            host.say(left ? Tn(left, '{count} moment left to check.', '{count} moments left to check.') : T('Every moment is checked.'));
        }

        /** After a drag at an unsure moment only that stretch is put right; the rest of the way stays. Returns whether it did so. */
        function settled(before) {
            const layer = host.selected(), old = before.find(other => other.id === layer?.id), track = layer && Layers.trackOf(layer);
            if (!track || !old?.follow || old.follow.track !== layer.follow?.track || !stretchHere(layer)) return false;
            const place = Layers.loneAt(layer, drawnAt()), thing = under(place, old.follow, track.shape);
            layer.follow = old.follow;
            host.run(() => check(layer, thing));
            return true;
        }

        function fill(layer, busy) {
            const drawn = layer && layer.kind !== 'audio', track = drawn && Layers.trackOf(layer), fixed = busy || layer?.locked;
            if (picking && picking !== layer?.id) letGo();
            if (!drawn) return;
            const left = layer.follow ? unsure(layer).length : 0, project = host.project();
            $('followPick').textContent = picking ? T('Cancel') : layer.follow ? T('Follow something else') : T('Pick a face or a point');
            $('followPick').disabled = fixed;
            $('followHow').disabled = fixed;
            $('followMore').hidden = !layer.follow;
            $('followTurns').checked = Boolean(layer.follow?.turns);
            $('followTurns').disabled = $('followStop').disabled = fixed;
            $('followNext').hidden = !left;
            const gone = track && !Layers.layerVisible({...layer, hidden: false}, drawnAt());
            $('followRight').hidden = !stretchHere(layer);
            $('followRight').textContent = gone ? T('It is not in this picture') : T('It is right here');
            $('followHere').hidden = !gone;
            $('followHere').disabled = fixed;
            $('followNote').textContent = picking ? T('Now click a face in the picture, or anything else that should be followed.')
                : !layer.follow ? T('The layer stays on a face or on anything you click, and grows and shrinks with it. That takes about as long as the layer is.')
                : track && Math.abs(track.shape - project.width / project.height) > 0.01 ? T('The shape of the video has changed since. Pick the face again.')
                : gone && layer.start <= drawnAt() ? T('The app did not find it in this part of the video. If it is there, press Show where it is.')
                : stretchHere(layer) ? T('The app is not sure here. Is it on the right place? If not, drag it there: only this stretch changes.')
                : left ? Tn(left, '{count} moment should be checked. It is marked on the timeline.', '{count} moments should be checked. They are marked on the timeline.')
                : T('It is followed all the way. Drag it to place it differently beside the face or the point.');
        }

        $('followPick').onclick = () => host.run(() => pick());
        $('followHere').onclick = () => host.run(() => pick(host.selected(), true));
        $('followNext').onclick = () => next();
        $('followRight').onclick = () => { const layer = host.selected(); if (layer?.follow && !host.busy()) host.run(() => check(layer)); };
        $('followTurns').onchange = () => { const layer = host.selected(); if (layer?.follow) host.change(() => { layer.follow = {...layer.follow, turns: $('followTurns').checked}; }); };
        $('followStop').onclick = () => {
            const layer = host.selected();
            if (!layer?.follow || host.busy() || layer.locked) return;
            host.change(() => {
                const now = Layers.seatedLayer(layer, drawnAt());
                for (const key of ['x', 'y', 'width', 'rotation', 'height']) layer[key] = Math.round(Math.max(Layers.LAYER_LIMITS[key][0], Math.min(Layers.LAYER_LIMITS[key][1], now[key])) * 1000) / 1000;
                delete layer.follow;
            });
        };
        return {load, unsure, pick, letGo, finished, next, settled, fill, picking: () => picking !== null};
    }

    return {mount, besides, under};
})();
if (typeof module !== 'undefined' && module.exports) module.exports = CaptionFollow;
