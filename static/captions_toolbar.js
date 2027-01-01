/* The toolbar of Captions Studio. It shows the tools of what is selected on the timeline, and the one panel beside the
   picture shows only what belongs to the chosen tool. Parts of the page say which tools they belong to in `data-part`. */
const CaptionToolbar = (() => {
    'use strict';
    const CELLS = 60; // frames in the picture of a clip, as in captions_live.py
    const ICONS = {
        captions: 'M3 5h18v14H3zM7 12h4M13 12h4M7 15.5h7', sound: 'M9 18V5l11-2v13M9 18a3 3 0 1 1-3-3 3 3 0 0 1 3 3M20 16a3 3 0 1 1-3-3 3 3 0 0 1 3 3',
        text: 'M5 7V4h14v3M12 4v16M9 20h6', draw: 'M4 19l1-5L15.5 3.5l4 4L9 18zM13 6l4 4M13 20h7', overlay: 'M3 7h13v13H3zM8 7V3h13v13h-5', sticker: 'M12 3a9 9 0 1 0 9 9h-6a3 3 0 0 1-3-3zM12 3l9 9',
        filters: 'M12 3.5a5 5 0 1 0 .1 0M8 11a5 5 0 1 0 .1 0M16 11a5 5 0 1 0 .1 0', colour: 'M4 7h9M17 7h3M15 5v4M4 17h3M11 17h9M9 15v4M4 12h2M10 12h10M8 10v4',
        shape: 'M8 3h8v18H8z', split: 'M12 3v18M8 7H4v10h4M16 7h4v10h-4', volume: 'M4 9v6h4l5 4V5L8 9zM16.5 9a4 4 0 0 1 0 6', speed: 'M12 13l4-4M4.5 18a9 9 0 1 1 15 0',
        move: 'M12 3v18M3 12h18M12 3l-3 3M12 3l3 3M12 21l-3-3M12 21l3-3M3 12l3-3M3 12l3 3M21 12l-3-3M21 12l-3 3', replace: 'M4 9h14l-3-3M20 15H6l3 3',
        between: 'M3 6h7v12H3zM14 6h7v12h-7M10 12h4', keep: 'M4 10v4M8 7v10M12 4v16M16 8v8M20 10v4', trash: 'M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13',
        effects: 'M12 3l2 6 6 2-6 2-2 6-2-6-6-2 6-2z', timing: 'M12 4a8 8 0 1 0 .1 0M12 8v4l3 2', join: 'M4 7h6l4 5-4 5H4M20 7h-3M20 17h-3M20 12h-6',
        translate: 'M4 6h9M8 4v2c0 5-2 8-5 9M5 10c2 3 4 4 7 5M12 20l4-10 4 10M13.5 17h5', style: 'M5 19L11 5h2l6 14M8 14h8', copy: 'M8 8h12v12H8zM4 16V4h12', back: 'M15 5l-7 7 7 7',
        follow: 'M4 8V4h4M16 4h4v4M20 16v4h-4M8 20H4v-4M12 8a4 4 0 1 0 .1 0', points: 'M3 16l5-8 5 5 8-8M8 8a1 1 0 1 0 .1 0M13 13a1 1 0 1 0 .1 0', cover: 'M4 5h16v14H4zM4 15l5-4 4 3 3-2 4 3M15.5 8.5a1 1 0 1 0 .1 0', freeze: 'M8 5v14M16 5v14', reverse: 'M11 6l-8 6 8 6zM21 6l-8 6 8 6z',
        bars: 'M5 20v-6M10 20V8M14 20V5M19 20v-9', better: 'M4 20L15 9M13 7l4 4M18 3v4M16 5h4M20 13v3M18.5 14.5h3M8 3v3M6.5 4.5h3', curve: 'M3 6c5 0 5 11 9 11s4-11 9-11M3 20h18', framing: 'M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5M12 9v6M9 12h6', motion: 'M3 17c4 0 4-10 9-10M12 7l-3-2M12 7l-2 3M16 12a4 4 0 1 0 .1 0',
    };

    /** `kind` is what is selected: '' for nothing, a caption 'line', a 'clip', the main 'sound', the added 'music' or a 'layer'. */
    function mount(host) {
        const $ = id => document.getElementById(id), press = id => () => $(id).click();
        const pane = (name, sound) => () => host.showPane(name, sound);
        // Each tool: its word, its picture, and either the panel it opens or, for a press that does something at once, what it does.
        const TOOLS = {
            captions: [T('Captions'), 'captions', pane('style')], style: [T('Style'), 'style', pane('style')], allstyle: [T('Style of all'), 'style', pane('style')],
            music: [T('Sound'), 'sound', pane('audio', 'add')], text: [T('Text'), 'text', () => { host.letGoOfLayers(); host.showPane('layer'); }],
            draw: [T('Draw'), 'draw', () => { host.letGoOfLayers(); host.showPane('layer'); }],
            overlay: [T('Picture or video'), 'overlay', () => { host.letGoOfLayers(); host.showPane('layer'); }],
            stickers: [T('Stickers'), 'sticker', () => { host.letGoOfLayers(); host.showPane('layer'); }],
            filters: [T('Filters'), 'filters', pane('video')], colour: [T('Colour'), 'colour', pane('video')], shape: [T('Shape'), 'shape', pane('video')],
            movement: [T('Movement'), 'move', pane('video')], replace: [T('Replace'), 'replace', pane('video')], between: [T('Transition'), 'between', pane('video')],
            cover: [T('Cover'), 'cover', pane('video')], freeze: [T('Freeze'), 'freeze', null, () => host.freeze()], reverse: [T('Backwards'), 'reverse', null, () => host.reverse()],
            copyclip: [T('Duplicate'), 'copy', null, () => host.copyClip()], points: [T('Volume line'), 'points', pane('audio', 'main')],
            better: [T('Improve'), 'better', pane('video')],
            behind: [T('Choose a picture'), 'overlay', pane('video')],
            addclip: [T('Add a clip'), 'overlay', pane('stock')],
            split: [T('Split'), 'split', null, press('splitHere')], remove: [T('Delete'), 'trash', null, press('deleteHere')], keep: [T('Only the sound'), 'keep', null, press('keepSound')],
            clipvolume: [T('Volume'), 'volume', pane('video')], mainvolume: [T('Volume'), 'volume', () => host.showPane('audio', 'main', 'video')], speed: [T('Speed'), 'speed', pane('video')], curve: [T('Speed curve'), 'curve', pane('video')], framing: [T('Zoom and position'), 'framing', pane('video')],
            volume: [T('Volume'), 'volume', pane('audio', 'main')], effects: [T('Effects'), 'effects', pane('audio', 'main')], trim: [T('Trim and fade'), 'timing', pane('audio', 'main')], bars: [T('Sound bars'), 'bars', pane('audio', 'main')],
            songvolume: [T('Volume'), 'volume', pane('audio', 'music')], songeffects: [T('Effects'), 'effects', pane('audio', 'music')], songtime: [T('Start and fades'), 'timing', pane('audio', 'music')], newsong: [T('Replace'), 'replace', pane('audio', 'add')],
            join: [T('Join next'), 'join', null, press('merge')], translate: [T('Translate'), 'translate', null, press('translateSelected')], timing: [T('Timing'), 'timing', pane('style')],
            words: [T('Text'), 'text', pane('layer')], place: [T('Place'), 'move', pane('layer')], look: [T('Look'), 'filters', pane('layer')], motion: [T('Motion'), 'motion', pane('layer')], follow: [T('Follow'), 'follow', pane('layer')],
            layersound: [T('Volume'), 'volume', pane('layer')], layertime: [T('Timing'), 'timing', pane('layer')], copy: [T('Duplicate'), 'copy', null, press('layerDuplicate')],
        };
        const SETS = {
            '': () => ['captions', 'style', 'music', 'text', 'overlay', 'stickers', 'draw', 'filters', 'colour', 'shape', 'cover'],
            line: () => ['captions', 'split', 'join', 'translate', 'timing', 'remove', 'allstyle'],
            clip: () => host.plainBehind?.() ? ['behind', 'mainvolume', 'filters', 'colour'] : ['split', ...({ main: ['mainvolume'], own: ['clipvolume'] }[host.clipSound()] || []), 'speed', ...(host.clipIsVideo() ? ['curve'] : []), 'framing', ...(host.clipIsVideo() ? ['better', 'freeze', 'reverse'] : []), 'copyclip', 'filters', 'colour', 'movement', ...(host.severalClips() ? ['between'] : []), 'replace', ...(host.canKeepSound() ? ['keep'] : []), 'remove'],
            sound: () => ['volume', 'points', 'effects', 'trim', 'bars'],
            music: () => ['songvolume', 'songeffects', 'songtime', 'newsong', 'remove'],
            layer: () => {
                const layer = host.layer();
                if (!layer) return ['split', 'copy', 'remove']; // several at once
                return [...(layer.kind === 'text' ? ['words'] : []), ...(layer.sound && !layer.drawn ? ['layersound'] : []), ...(layer.drawn ? ['place', 'follow', 'look', 'motion'] : []),
                    ...(layer.sound && layer.drawn ? ['layersound'] : []), 'layertime', 'split', 'copy', 'remove'];
            },
        };
        let kind = '', tool = 'captions', drawn = '';

        function button(name) {
            const [word, icon, open, act] = TOOLS[name], node = document.createElement('button');
            node.type = 'button';
            node.className = 'tool' + (act ? ' does' : '');
            node.dataset.tool = name;
            const picture = document.createElement('span'), label = document.createElement('span');
            picture.className = 'toolIcon';
            picture.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${ICONS[icon]}"/></svg>`;
            label.textContent = word;
            node.append(picture, label);
            node.onclick = act || (() => { host.openPanel?.(); open(); choose(name); });
            return node;
        }

        /** Show one tool's part of the panel. */
        function choose(name) {
            if (name === 'allstyle') name = 'style';  // the same panel; beside one caption the button says that it is about every line
            tool = name;
            const captions = name === 'captions';
            document.body.dataset.tool = name;
            document.body.classList.toggle('shows-captions', captions);
            for (const part of document.querySelectorAll('[data-part]')) {
                const fits = part.dataset.part.split(' ').includes(name);
                part.classList.toggle('offTool', !fits);
                if (part.tagName === 'DETAILS') {
                    // The section that a tool is about stands open, without a line to fold it.
                    const whole = fits && !part.dataset.part.split(' ').includes('more');
                    part.classList.toggle('whole', whole);
                    if (whole) part.open = true;
                }
            }
            $('toolHead').textContent = TOOLS[name][0];
            draw();
            host.shown(name);
        }

        /** Something was selected on the timeline or the picture, or nothing is any more. */
        function pick(what) {
            kind = what;
            const names = SETS[kind]().filter(name => TOOLS[name][2]);
            // The same tool stays open when the next selected thing has it too.
            const next = names.includes(tool) || tool === 'style' && names.includes('allstyle') ? tool : names.find(name => TOOLS[name][0] === TOOLS[tool][0]) || names[0];
            if (!next) { draw(); return; }
            TOOLS[next][2]();
            choose(next);
        }

        function draw() {
            const names = SETS[kind](), key = [kind, ...names].join();
            // The selected thing changed under the open tool, as when a clip became a picture: show a tool it has.
            if (kind && !names.includes(tool) && !(tool === 'style' && names.includes('allstyle')) && key !== drawn) { drawn = key; pick(kind); drawn = ''; }
            const bar = $('toolbar');
            if (key !== drawn) {
                drawn = key;
                const back = document.createElement('button');
                back.type = 'button';
                back.className = 'toolBack';
                back.title = T('Back to all tools');
                back.setAttribute('aria-label', back.title);
                back.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${ICONS.back}"/></svg>`;
                back.onclick = home;
                bar.replaceChildren(...(kind ? [back] : []), ...names.map(button));
                bar.scrollLeft = 0;
            }
            for (const node of bar.children) if (node.dataset.tool) node.setAttribute('aria-pressed', String(node.dataset.tool.replace('allstyle', 'style') === tool));
        }

        /** Let go of what is selected, back to all tools. */
        function home() {
            kind = '';
            host.letGoOfLayers();
            host.showPane('style');
            choose('captions');
        }

        /** Open a tool by its name, as the lines on the timeline do. */
        function open(name) {
            if (!SETS[kind]().includes(name)) kind = '';
            const [, , show, act] = TOOLS[name];
            if (act) act(); else { host.openPanel?.(); show(); choose(name); }
        }

        // ─── Small pictures on the clips ───
        const strips = new Map();
        function stripOf(pid, key, asset) {
            const id = `${pid}/${asset.view || asset.file}`;
            let strip = strips.get(id);
            if (!strip) {
                const made = strip = { url: '', length: 0, ratio: 0, still: asset.kind === 'image' };
                strips.set(id, made);
                const show = url => {
                    const picture = new Image();
                    picture.onload = () => { made.url = url; made.ratio = picture.naturalWidth / picture.naturalHeight / (made.still ? 1 : CELLS); host.redraw(); };
                    picture.src = url;
                };
                if (made.still) show(host.media(asset.file));
                // Without its pictures a clip keeps a plain block, so a failure needs no message.
                else fetch(`/api/captions/${pid}/strip/${key}`).then(async answer => {
                    made.length = Number(answer.headers.get('X-Clip-Length')) || 0;
                    if (answer.ok && made.length) show(URL.createObjectURL(await answer.blob()));
                }).catch(() => {});
            }
            return strip.ratio ? strip : null;
        }
        /** Cover a clip's block with frames of what it shows there. */
        function dress(block, pid, key, asset, clip, width) {
            const strip = stripOf(pid, key, asset);
            if (!strip) return;
            const high = 40, count = Math.max(1, Math.min(200, Math.round(width / Math.max(62, high * Math.min(strip.ratio, 1.8))))), frames = document.createElement('span');
            frames.className = 'frames';
            for (let index = 0; index < count; index += 1) {
                const frame = document.createElement('i'), second = clip.from + (index + .5) / count * clip.duration * clip.speed;
                const cell = strip.still ? 0 : Math.max(0, Math.min(CELLS - 1, Math.floor(second / strip.length * CELLS)));
                frame.style.backgroundImage = `url("${strip.url}")`;
                if (!strip.still) {
                    // Each frame fills its place: a little is cut from its sides when the place is narrower than the frame.
                    const wide = width / count, scale = Math.max(wide / (high * strip.ratio), 1), cellWide = high * strip.ratio * scale;
                    frame.style.backgroundSize = `${cellWide * CELLS}px ${high * scale}px`;
                    frame.style.backgroundPosition = `${-cell * cellWide - (cellWide - wide) / 2}px 50%`;
                }
                frames.append(frame);
            }
            const name = document.createElement('span');
            name.className = 'clipName';
            name.textContent = block.textContent;
            block.replaceChildren(name, frames);
            block.classList.add('pictured');
        }

        for (const line of document.querySelectorAll('[data-open-tool]')) line.onclick = () => open(line.dataset.openTool);
        choose('captions');
        /** The selected layer changed, or there is none any more. */
        let layerShown = '';
        function layerPicked(opened = false) {
            const count = host.layers(), now = count ? `${count} ${host.layer()?.id || ''}` : '';
            if (now && (kind !== 'layer' || now !== layerShown)) { layerShown = now; pick('layer'); }
            else if (!now && (kind === 'layer' || opened)) { layerShown = ''; kind = ''; choose(['stickers', 'text', 'draw'].includes(tool) ? tool : 'overlay'); }
        }

        return { pick, open, draw, home, layerPicked, dress, tool: () => tool, kind: () => kind };
    }
    return { mount };
})();
