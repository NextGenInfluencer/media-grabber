/* "Improve" for a clip in Captions Studio: steadier, less noise, no flicker, smooth slow motion. The app makes a better copy of the
   part that is used (clip_fixes.py), and the clip shows that copy. Taking it off again brings the clip's own pictures back. */
const CaptionBetter = (() => {
    'use strict';
    const WISHES = ['steady', 'noise', 'flicker', 'smooth'];

    /** How long something takes, in words that do not promise more than an estimate can. */
    function about(seconds) {
        if (seconds < 8) return T('This takes a few seconds.');
        if (seconds < 90) return T('This takes about {count} seconds.', {count: Math.round(seconds / 5) * 5});
        return Tn(Math.round(seconds / 60), 'This takes about {count} minute.', 'This takes about {count} minutes.');
    }

    function mount(host) {
        const $ = id => document.getElementById(id);
        let asked = 0, awaited = null, shownFor = '';

        const wishes = () => ({steady: $('better_steady').value, noise: $('better_noise').value, flicker: $('better_flicker').checked, smooth: $('better_smooth').checked});
        const some = wanted => WISHES.some(key => wanted[key]);
        const same = (one, better) => WISHES.every(key => key === 'smooth' ? Boolean(one.smooth) === Boolean(better?.smooth) : (one[key] || false) === (better?.[key] || false));
        const stretch = clip => ({asset: clip.asset, second: clip.second, length: clip.length, speed: clip.speed});

        /** Fill the panel from the selected clip. The boxes keep what was chosen until another clip is selected. */
        function show() {
            const clip = host.clip();
            if (!clip) return;
            const now = `${clip.id} ${JSON.stringify(clip.better || null)}`;
            if (now !== shownFor) {
                shownFor = now;
                $('better_steady').value = clip.better?.steady || '';
                $('better_noise').value = clip.better?.noise || '';
                $('better_flicker').checked = Boolean(clip.better?.flicker);
                $('better_smooth').checked = Boolean(clip.better?.smooth);
            }
            refresh();
        }

        function refresh() {
            const clip = host.clip(), wanted = wishes(), busy = host.busy();
            if (!clip) return;
            const slow = clip.speed < 0.99, done = clip.better && clip.fits && same(wanted, clip.better);
            for (const key of WISHES) $('better_' + key).disabled = busy || key === 'smooth' && !slow && !wanted.smooth;
            $('betterSlowHint').hidden = slow;
            $('betterMake').disabled = busy || !some(wanted) || done;
            $('betterOff').hidden = !clip.better;
            $('betterOff').disabled = busy;
            const number = ++asked;
            $('betterNote').textContent = done ? T('This clip shows its better copy.') : clip.better && !clip.fits ? T('The clip is longer now than its better copy. Press Make it better again.') : '';
            if (!some(wanted) || done || busy) return;
            const {smooth, ...rest} = wanted;
            host.api('better-clip', {...stretch(clip), wanted: rest, smooth, estimate: true}).then(answer => {
                if (number !== asked) return;
                const enough = smooth && answer.needed < 2;
                $('betterNote').textContent = [clip.better && !clip.fits ? T('The clip is longer now than its better copy. Press Make it better again.') : '', about(answer.seconds),
                    enough ? T('For slow motion this clip has enough pictures already.') : ''].filter(Boolean).join(' ');
                if (enough && !some(rest)) $('betterMake').disabled = true;
            }).catch(() => {});
        }

        async function make() {
            const clip = host.clip(), {smooth, ...wanted} = wishes();
            if (!clip || host.busy()) return;
            awaited = {token: Math.random().toString(36).slice(2), project: host.project().id, index: clip.index};
            await host.job('better-clip', {...stretch(clip), wanted, smooth: smooth && clip.speed < 0.99, token: awaited.token});
        }

        /** A job of the project has ended. When it was a better copy that was asked for here, the clip shows it from now on. */
        function finished() {
            const made = host.project()?.better_clip, wanted = awaited;
            awaited = null;
            if (!wanted || !made || made.token !== wanted.token || host.project().id !== wanted.project) return;
            const {token, ...better} = made;
            host.change(wanted.index, better);
        }

        for (const key of WISHES) $('better_' + key).onchange = refresh;
        $('betterMake').onclick = host.act(make);
        $('betterOff').onclick = () => { const clip = host.clip(); if (clip && !host.busy()) host.change(clip.index, null); };
        return {show, finished};
    }

    return {mount, about};
})();
if (typeof module !== 'undefined' && module.exports) module.exports = CaptionBetter;
