/* The rooms of Captions Studio: the side panel hides, the timeline folds, and a click outside closes a pop-up.
   Which rooms are closed is remembered on this PC. */
const CaptionLayout = (() => {
    'use strict';
    const KEPT = 'captionsLayout';

    /** Close `dialog` on a click beside it. A click on its own edge, or a drag that began inside, as when selecting text, is no click beside it. */
    function closeOutside(dialog) {
        const outside = event => {
            const box = dialog.getBoundingClientRect();
            return event.target === dialog && (event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom);
        };
        let began = false;
        dialog.addEventListener('pointerdown', event => { began = outside(event); });
        dialog.addEventListener('click', event => {
            if (began && outside(event)) dialog.close();
            began = false;
        });
    }

    function mount() {
        const $ = id => document.getElementById(id);
        let closed = {};
        try { closed = JSON.parse(localStorage.getItem(KEPT)) || {}; } catch {}

        function draw() {
            document.body.classList.toggle('panel-hidden', Boolean(closed.panel));
            document.body.classList.toggle('timeline-folded', Boolean(closed.timeline));
            const fold = $('foldTimeline');
            fold.setAttribute('aria-expanded', String(!closed.timeline));
            fold.title = closed.timeline ? T('Show the timeline') : T('Fold the timeline, for a bigger picture');
            $('foldWord').textContent = closed.timeline ? T('Show the timeline') : T('Fold');
        }
        function show(room, on) {
            if (Boolean(closed[room]) === !on) return;
            closed = { ...closed, [room]: !on };
            try { localStorage.setItem(KEPT, JSON.stringify(closed)); } catch {}
            draw();
            if (room === 'timeline' && typeof ResizeObserver !== 'undefined') fitTools();
        }

        /** The tools come first: what stands beside them gives way step by step, and only then the tools scroll. */
        function fitTools() {
            const tools = $('toolbar'), bar = tools.parentElement;
            for (const step of ['tight', 'tighter', 'scrolls']) bar.classList.remove(step);
            for (const step of ['tight', 'tighter', 'scrolls']) if (tools.scrollWidth > tools.clientWidth) bar.classList.add(step);
        }
        $('toolbar').addEventListener('wheel', event => { if (!event.shiftKey) $('toolbar').scrollLeft += event.deltaY; }, { passive: true });
        if (typeof ResizeObserver !== 'undefined') {
            new ResizeObserver(fitTools).observe($('toolbar').parentElement);
            new MutationObserver(fitTools).observe($('toolbar'), { childList: true });
        }

        for (const button of document.querySelectorAll('.hidePanel')) button.onclick = () => { show('panel', false); $('showPanel').focus(); };
        $('showPanel').onclick = () => show('panel', true);
        $('foldTimeline').onclick = () => show('timeline', Boolean(closed.timeline));
        // The Library and the exit question close themselves (library.js, app_shell.js).
        for (const dialog of document.querySelectorAll('.studio > dialog:not(.mg-dialog)')) closeOutside(dialog);
        draw();
        return { panel: on => show('panel', on), timeline: on => show('timeline', on) };
    }
    return { mount, closeOutside };
})();
if (typeof module !== 'undefined') module.exports = CaptionLayout;
