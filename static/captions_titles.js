/* Ready titles in Captions Studio. Each is a text layer with its words, its look, its place and its movement filled in:
   everything about it can be changed afterwards like any other text. The fonts all hold Greek, or have a partner that does. */
const CaptionTitles = (() => {
    'use strict';
    // `look` is a text's own look (captions_text_layer.py), `size` the height of its letters in % of the frame's height,
    // `layer` where it stands and how it comes and goes. A title with `side` keeps that distance from the left edge, in %.
    const PLAIN = {align: 'center', color: '#ffffff', outline: 0, outline_color: '#000000', plate: 0, plate_color: '#0a0c14', rest: 100, glow: 0, glow_color: '#ff2fa0', greek_match: true};
    const TITLES = [
        {id: 'big', name: T('Big title'), words: T('Your title'), size: 7, look: {font: 'TikTok Sans', outline: 9}, layer: {y: 22, enter: 'pop', enter_time: 0.35, fade_out: 0.3}},
        {id: 'box', name: T('Yellow box'), words: T('Look at this'), size: 4.6, look: {font: 'Geologica', color: '#111111', plate: 100, plate_color: '#ffe100'}, layer: {y: 24, enter: 'pop', enter_time: 0.3, leave: 'pop', leave_time: 0.25}},
        {id: 'name', name: T('Name'), words: T('Your name\nWhat you do'), size: 4, side: 7, look: {font: 'Commissioner', align: 'left', plate: 80, rest: 55}, layer: {y: 76, enter: 'left', enter_time: 0.45, leave: 'left', leave_time: 0.35}},
        {id: 'chapter', name: T('Chapter'), words: T('Part 1\nThe beginning'), size: 9, look: {font: 'Sofia Sans Extra Condensed', rest: 45}, layer: {y: 45, shadow: 50, enter: 'zoom', enter_time: 0.5, fade_out: 0.4}},
        {id: 'neon', name: T('Neon'), words: T('Tonight'), size: 7, look: {font: 'Geom', glow: 90, glow_color: '#ff2fa0'}, layer: {y: 30, fade_in: 0.4, fade_out: 0.4}},
        {id: 'ice', name: T('Blue light'), words: T('Dream on'), size: 6, look: {font: 'Moderustic', color: '#e8fbff', glow: 80, glow_color: '#25b7ff'}, layer: {y: 30, enter: 'zoom', enter_time: 0.4, fade_out: 0.4}},
        {id: 'hand', name: T('By hand'), words: T('My favourite'), size: 5.5, look: {font: 'Playpen Sans'}, layer: {y: 26, rotation: -5, shadow: 60, enter: 'pop', enter_time: 0.35, fade_out: 0.3}},
        {id: 'comic', name: T('Comic'), words: T('Wow!'), size: 9, look: {font: 'Comic Relief', color: '#ffe100', outline: 12}, layer: {y: 28, rotation: 7, enter: 'pop', enter_time: 0.3, leave: 'pop', leave_time: 0.2}},
        {id: 'quote', name: T('Quote'), words: T('“Your favourite line”\nWho said it'), size: 4.4, look: {font: 'Lobster', rest: 60}, layer: {y: 45, shadow: 60, fade_in: 0.6, fade_out: 0.6}},
        {id: 'place', name: T('Place and date'), words: T('Athens, Greece\nSummer 2026'), size: 3.4, side: 7, look: {font: 'Montserrat', align: 'left', rest: 65}, layer: {y: 86, shadow: 60, fade_in: 0.5, fade_out: 0.5}},
        {id: 'ask', name: T('Question'), words: T('Ask me something\nWrite it in the comments'), size: 3.6, look: {font: 'Geologica', color: '#15161a', plate: 100, plate_color: '#ffffff', rest: 65}, layer: {y: 30, shadow: 40, enter: 'pop', enter_time: 0.35, fade_out: 0.3}},
        {id: 'behind', name: T('Behind me'), words: T('LOVE'), size: 44, look: {font: 'TikTok Sans', color: '#e11d2e'}, layer: {y: 42, behind: true}},
        {id: 'follow', name: T('Follow'), words: T('Follow for more'), size: 3.6, look: {font: 'TikTok Sans', plate: 100, plate_color: '#fe2c55'}, layer: {y: 72, enter: 'bottom', enter_time: 0.4, leave: 'bottom', leave_time: 0.3}},
    ].map(title => ({...title, look: {...PLAIN, ...title.look}}));

    /** A small picture of a title for its button: the same font, colours, outline, box and light. */
    function sample(title) {
        const {look} = title, [first, ...rest] = title.words.split('\n'), text = document.createElement('span'), narrow = /Condensed/.test(look.font) ? 0.6 : 1;
        const wide = words => words.length + (words.match(/[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]/g)?.length || 0) * 0.8;  // Chinese, Japanese and Korean letters
        const widest = Math.max(wide(first), ...rest.map(words => wide(words) * look.rest / 100)), size = Math.max(5.5, Math.min(20, (look.plate ? 118 : 130) / widest / narrow));
        const line = (words, high) => { const node = document.createElement('span'); node.textContent = words; Object.assign(node.style, {display: 'block', fontSize: high + 'px'}); return node; };
        text.append(line(first, size), ...rest.map(words => line(words, Math.max(5, size * look.rest / 100))));
        Object.assign(text.style, {fontFamily: `"${look.font}","Roboto",sans-serif`, color: look.color, textAlign: look.align, lineHeight: '1.15', whiteSpace: 'nowrap',
            webkitTextStroke: look.outline ? `${size * look.outline / 50}px ${look.outline_color}` : '', paintOrder: 'stroke fill',
            textShadow: look.glow ? `0 0 4px ${look.glow_color}, 0 0 11px ${look.glow_color}` : title.layer.shadow ? '0 1px 3px #000a' : 'none',
            background: look.plate ? look.plate_color : 'none', opacity: '1', padding: look.plate ? '3px 7px' : '0', borderRadius: '5px', transform: title.layer.rotation ? `rotate(${title.layer.rotation}deg)` : ''});
        return text;
    }

    /** Make a sample smaller when it is wider than its button, also after the panel is opened, made narrower or its font arrives. */
    const fitting = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(entries => {
        for (const picture of new Set(entries.map(entry => entry.target.closest('.presetSample')))) {
            const text = picture?.firstElementChild;
            if (text && picture.clientWidth && text.offsetWidth) text.style.scale = String(Math.min(1, (picture.clientWidth - 8) / text.offsetWidth));
        }
    });
    function fit(picture) {
        for (const node of [picture, picture.firstElementChild]) if (node) fitting?.observe(node);
    }

    /** Fill `box` with one button per title. */
    function show(box, press) {
        box.replaceChildren(...TITLES.map(title => {
            const button = document.createElement('button'), picture = document.createElement('span'), name = document.createElement('span');
            button.type = 'button';
            button.dataset.title = title.id;
            picture.className = 'presetSample';
            picture.append(sample(title));
            fit(picture);
            name.className = 'presetName';
            name.textContent = title.name;
            button.append(picture, name);
            button.onclick = () => press(title);
            return button;
        }));
    }

    return {TITLES, show, fit};
})();
if (typeof module !== 'undefined' && module.exports) module.exports = CaptionTitles;
