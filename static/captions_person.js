/* Words behind the person in Captions Studio: which words lie there, the note that says what the app still has to do for it, and the
   hint when the person hides most of a word. The app finds the person itself (person_mask.py); captions_player.js lays them over the words. */
const CaptionPerson = (() => {
    'use strict';
    const HIDDEN = 0.6;   // so much of a line behind the person can hardly be read
    const WAIT = 700;     // milliseconds after a change before the app is asked what is left to do

    /** Which rows of a caption with this look lie behind the person. As rows_behind in person_mask.py. */
    function rowsBehind(style, rowStyle) {
        const mode = style.track_mode || 'original', rows = mode === 'both' ? ['original', 'translation'] : [mode];
        if (style.romanize && rows.includes('original')) rows.push('romanized');
        return rows.filter(kind => rowStyle(style, kind).behind);
    }

    /** Whether anything in the project lies behind the person. */
    function used(project, styleOf, rowStyle) {
        if (!project?.style) return false;
        if ((project.layers || []).some(layer => layer.behind && !layer.hidden)) return true;
        const own = [project.style, ...Object.values(project.style.rows || {}), ...(project.cues || []).flatMap(cue => cue.style_override ? [cue.style_override, ...Object.values(cue.style_override.rows || {})] : [])];
        return own.some(look => look.behind) && (project.cues || []).some(cue => rowsBehind(styleOf(project.style, cue), rowStyle).length);
    }

    /** What the player needs to know about a clip's file: the file with the picture above and the person below, or null when nobody was found there. */
    function viewOf(project, file, from) {
        const entry = project.person?.[file];
        return entry?.people === 'some' && (entry.kind === 'image' || from >= entry.begin - 0.02) ? entry : null;
    }

    function mount(host) {
        const $ = id => document.getElementById(id), boxes = ['person', 'layerPerson'].map(id => ({box: $(id + 'Box'), text: $(id + 'Text'), start: $(id + 'Start')}));
        let timer = 0, asked = '', state = null, counted = '';

        /** Something changed: soon ask the app how much of the person is still to be found. */
        function look() {
            clearTimeout(timer);
            if (!host.used()) { state = null; asked = ''; draw(); return; }
            timer = setTimeout(async () => {
                const project = host.project();
                if (!project || host.busy()) return;
                if (!project.live) { if (project.studio) await host.compose().catch(error => host.say(error.message, true)); look(); return; }
                if (host.unsaved()) { look(); return; }
                const now = [project.id, project.revision].join();
                if (now === asked) { draw(); return; }
                try {
                    const answer = await host.api(`/api/captions/${project.id}/person`, 'POST', {estimate: true});
                    if (host.project()?.id !== project.id) return;
                    asked = now; state = answer;
                } catch { state = null; }
                draw();
            }, WAIT);
        }

        function draw() {
            const on = host.used(), left = state?.seconds || 0;
            const words = !on || !state ? ''
                : !state.installed ? T('To put words behind the person, the app needs a small extra: 22 MB, once.')
                : left ? T('The app has to cut out the person first. You can go on when it is done.') + ' ' + CaptionBetter.about(left)
                : state.people === 'nobody' ? T('No person was found in this video, so the words stay in front.')
                : state.people === 'crowd' ? T('There are many people in this video. That does not look clean, so the words stay in front.')
                : counted;
            for (const {box, text, start} of boxes) {
                box.hidden = !words;
                text.textContent = words;
                start.hidden = !on || !state || state.installed && !left;
                start.textContent = state && !state.installed ? T('Get it') : T('Cut out the person');
            }
        }

        async function begin() {
            if (!state || host.busy()) return;
            if (!state.installed) { asked = ''; window.openAISetup?.('rvm-person'); return; }
            asked = '';
            await host.job('person', {});
        }
        for (const {start} of boxes) start.onclick = host.act(begin);
        window.addEventListener?.('ai-setup-changed', () => { asked = ''; look(); });

        /** Say so when the person hides most of the words at the red line. `hidden` is a share from 0 to 1, or null when it cannot be told. */
        function covered(hidden) {
            const words = hidden === null || hidden < HIDDEN ? '' : T('The person hides most of these words. Move them up or down, or make them larger.');
            if (words !== counted) { counted = words; draw(); }
        }

        let cornersOf = '';
        /** The dark corners of the vignette on the person too, who lies above it: only the person gets darker, not the words that show beside them. */
        function corners(vignette) {
            const stage = $('stage'), [wide, high] = [stage.clientWidth, stage.clientHeight], holder = $('personCorners');
            const on = !vignette.hidden && !$('stagePerson').hidden && wide > 0, now = on ? wide + 'x' + high : '';
            if (now === cornersOf) return;
            cornersOf = now;
            if (!on) { holder.style.filter = ''; return; }
            const stops = [...getComputedStyle(vignette).backgroundImage.matchAll(/rgba?\(([^)]*)\) ([\d.]+)%/g)].map(([, colour, at]) => `<stop offset="${at}%" stop-opacity="${colour.split(',')[3] ?? 1}"/>`).join('');
            const picture = `<svg xmlns="http://www.w3.org/2000/svg" width="${wide}" height="${high}"><radialGradient id="g" gradientUnits="userSpaceOnUse" cx="${wide / 2}" cy="${high / 2}" r="${Math.hypot(wide, high) / 2}">${stops}</radialGradient><rect width="100%" height="100%" fill="url(#g)"/></svg>`;
            let drawing = $('personCornersDrawing');
            if (!drawing) {
                drawing = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
                drawing.id = 'personCornersDrawing';
                for (const side of ['width', 'height']) drawing.setAttribute(side, '0');
                holder.before(drawing);
            }
            drawing.innerHTML = `<filter id="cornersOnPerson${now}" x="0" y="0" width="100%" height="100%" color-interpolation-filters="sRGB"><feImage href="data:image/svg+xml,${encodeURIComponent(picture)}" preserveAspectRatio="none" result="dark"/><feComposite in="dark" in2="SourceGraphic" operator="atop"/></filter>`;
            holder.style.filter = `url(#cornersOnPerson${now})`;
        }

        return {look, draw, covered, corners};
    }

    return {mount, rowsBehind, used, viewOf};
})();
if (typeof module !== 'undefined' && module.exports) module.exports = CaptionPerson;
