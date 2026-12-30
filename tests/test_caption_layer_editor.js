'use strict';
/* The layer editor of Captions Studio, run without a window: a stand-in page and a stand-in editor
   (`host`) take the place of the real ones, and every check goes through what a person would do:
   press, drag, type, click. */
const assert = require('node:assert/strict');
globalThis.window = {}; // Gets the Library's chooser in the tests that add a file.

// --- A stand-in page ---

class Element {
    constructor(tag = 'div') {
        Object.assign(this, {tagName: tag.toUpperCase(), children: [], style: {setProperty(name, value) { this[name] = value; }}, dataset: {}, attributes: {}, className: '', textContent: '',
                             hidden: false, disabled: false, value: '', checked: false, type: '', files: [], parent: null,
                             clientWidth: 0, clientHeight: 0, scrollTop: 0, currentTime: 0, paused: true, playbackRate: 1, seeking: false,
                             duration: NaN, listeners: {}, gone: false});
    }
    get classList() {
        const names = () => this.className.split(' ').filter(Boolean);
        return {
            contains: name => names().includes(name),
            toggle: (name, on) => { this.className = [...names().filter(other => other !== name), ...(on ? [name] : [])].join(' '); },
        };
    }
    append(...items) { for (const item of items) { item.parent = this; this.children.push(item); } }
    insertBefore(item, there) {
        item.remove();
        this.children.splice(there ? this.children.indexOf(there) : this.children.length, 0, item);
        item.parent = this;
    }
    replaceChildren(...items) { this.children.forEach(child => { child.parent = null; }); this.children = []; this.append(...items); }
    remove() { if (this.parent) this.parent.children = this.parent.children.filter(child => child !== this); this.parent = null; }
    setAttribute(name, value) { this.attributes[name] = value; }
    addEventListener(kind, heard) { this.listeners[kind] = heard; }
    contains(other) { return other === this || this.children.some(child => child.contains(other)); }
    getBoundingClientRect() { return {left: 0, top: 0, width: this.clientWidth, height: this.clientHeight}; }
    setPointerCapture() { if (this.gone) throw Error('This pointer has let go'); }
    scrollIntoView() {}
    pause() { this.paused = true; }
    play() { this.paused = false; return Promise.resolve(); }
    blur() { this.blurred = true; }
}

function makePage() {
    const known = new Map(), page = {activeElement: null};
    page.getElementById = id => {
        if (!known.has(id)) known.set(id, Object.assign(new Element(), {id}));
        return known.get(id);
    };
    page.createElement = tag => new Element(tag);
    page.createElementNS = (_, tag) => new Element(tag);
    const $ = page.getElementById;
    Object.assign($('stage'), {clientWidth: 200, clientHeight: 400});  // 1% is 2 pixels across and 4 pixels down
    Object.assign($('timeline'), {clientWidth: 1000});                 // with a 10-second video: 100 pixels a second
    for (const id of ['layer_width', 'layer_opacity', 'layer_x', 'layer_y', 'layer_volume', 'layer_radius', 'layer_border', 'layer_shadow', 'layer_brightness', 'layer_contrast', 'layer_saturation', 'layer_blur', 'layer_key_strength', 'layer_key_soft', 'layer_speed', 'layer_outline', 'layer_plate', 'layer_rest', 'layer_glow']) {
        Object.assign($(id), {type: 'range', nextElementSibling: Object.assign(new Element('span'), {className: 'rangeVal'})});
    }
    for (const id of ['layer_start', 'layer_duration', 'layer_fade_in', 'layer_fade_out']) $(id).type = 'number';
    $('layer_rotation').type = 'number';
    page.stickers = [Object.assign(new Element('button'), {dataset: {emoji: '\u{1F525}'}})];
    page.querySelectorAll = () => page.stickers;
    $('layer_font').options = [];
    const handles = [...['nw', 'ne', 'sw', 'se'].map(corner => ({corner})), ...['left', 'right', 'top', 'bottom'].map(side => ({side})), {}];
    $('layerFrame').append(...handles.map(dataset => Object.assign(new Element('span'), {dataset})));
    return page;
}

globalThis.Option = function Option(text, value) { return Object.assign(new Element('option'), {textContent: text, value}); };
require('../static/i18n.js');
globalThis.CaptionLayers = require('../static/captions_layers.js');
globalThis.CaptionBetter = require('../static/captions_better.js');
globalThis.CaptionTitles = require('../static/captions_titles.js');
globalThis.CaptionFollow = require('../static/captions_follow.js');
const Layers = globalThis.CaptionLayers;
// The real one needs a graphics card. This one notes what it was asked to do.
const keyed = [];
globalThis.CaptionLayerKey = {
    keyer: () => ({canvas: new Element('canvas'), draw: (source, key) => keyed.push([source.tagName, key.colour.join(), key.near])}),
    guess: () => '#14dc28', colourAt: (source, across, down) => `#0000${Math.round(across * 100).toString().padStart(2, '0')}`,
};
const {mount, restingPlace, shortestTurn, clipSecond} = require('../static/captions_layer_editor.js');

// --- A stand-in editor ---

const PICTURE = {file: 'layer_a.png', kind: 'image', name: 'logo.png', width: 400, height: 200};
const CLIP = {file: 'layer_b.mp4', kind: 'video', name: 'clip.mp4', width: 640, height: 360, duration: 6, has_audio: true, preview: 'layerview_b.mp4'};
const SONG = {file: 'layer_c.mp3', kind: 'audio', name: 'song.mp3', duration: 20, has_audio: true, preview: 'layerview_c.m4a'};
const KIND = {m_clip: 'video', m_song: 'audio', m_logo: 'image'};
const layer = (id, media, extra = {}) => Layers.fullLayer({id, kind: KIND[media], media, name: id, duration: 4, ...extra});

/** An editor page with a 10-second, 960 x 1920 project (the shape of the stage) that holds these layers, back to front. */
function open(layers, extra = {}) {
    const page = globalThis.document = makePage(), $ = page.getElementById, video = $('video');
    const seen = {said: [], undo: [], saves: 0, steps: [], dragging: [], requests: []};
    const state = {busy: false, pane: 'layer', answer: null, snaps: false,
                   project: {id: 'p1', revision: 7, state: 'ready', duration: 10, width: 960, height: 1920,
                             layers, layer_media: {m_logo: {...PICTURE}, m_clip: {...CLIP}, m_song: {...SONG}}, ...extra}};
    const redrawTimeline = () => editor.drawRows();
    const host = {
        video, media: name => '/media/' + name, snapTime: (value, low, high) => Math.max(low, Math.min(high, value)),
        say: (words, wrong = false) => seen.said.push([words, wrong]),
        save: async () => { seen.saves++; seen.steps.push('save'); state.project.revision++; },
        api: async (address, method, body) => {
            seen.steps.push('send');
            seen.requests.push({address, method, body});
            if (state.answer instanceof Error) throw state.answer;
            return state.answer;
        },
        project: () => state.project, busy: () => state.busy, snaps: () => state.snaps, withEffects: layer => layer.audio_effect === 'echo' ? 'soundfx_echo.m4a' : null, imitated: name => `imitated-${name}()`, fonts: () => [['Montserrat', 'Montserrat'], ['Roboto', 'Roboto']],
        captionStyle: () => ({font: 'Roboto', color: '#ffee00', outline: 2, outline_color: '#000000', size: 5, background: false, background_opacity: 78, background_color: '#0a0c14', greek_match: true}), pane: () => state.pane, openPane: name => { state.pane = name; },
        placingCaption: () => false, dragging: value => seen.dragging.push(value), redrawTimeline,
        remember: before => seen.undo.push(before),
        changed: () => { seen.steps.push('changed'); redrawTimeline(); editor.drawPanel(); },
        working: words => { state.busy = true; seen.said.push([words, false]); },
        idle: () => { state.busy = false; },
        adopt: next => { state.project = next; state.busy = next.state === 'busy'; editor.projectChanged(); redrawTimeline(); },
    };
    const editor = mount(host);
    editor.projectChanged();
    editor.drawRows();
    editor.tick();
    const rows = () => $('layerLanes').children.map(lane => lane.children[0]);
    const row = id => rows().find(block => block.textContent === id);
    const boxes = () => $('stageLayers').children;
    const at = (x, y, more = {}) => ({clientX: x, clientY: y, button: 0, pointerId: 1, preventDefault() {}, stopPropagation() {}, ...more});
    /** Press on `target`, move through each place, and let go (or lose the pointer with `end: 'pointercancel'`). */
    const dragOn = (target, from, moves, {on = target, end = 'pointerup'} = {}) => {
        target.onpointerdown({...at(...from), currentTarget: target, target: on});
        for (const move of moves) target.onpointermove?.(at(...move));
        target['on' + end]?.();
        editor.tick();
    };
    const type = (id, value, kinds = ['change']) => {
        $(id).value = String(value);
        for (const kind of kinds) $(id)['on' + kind]();
    };
    const pick = id => { row(id).onclick(); editor.tick(); };
    return {page, $, video, state, seen, editor, rows, row, boxes, dragOn, type, pick, all: () => state.project.layers};
}
const names = layers => layers.map(one => one.id).join(' ');
const near = (actual, expected, words) => assert.ok(Math.abs(actual - expected) < 1e-6, `${words}: ${actual} is not ${expected}`);

// --- Finding a screen's colour ---
{
    const {edgeColour} = require('../static/captions_layer_key.js');
    const image = colour => {
        const data = [];
        for (let y = 0; y < 8; y++) for (let x = 0; x < 8; x++) data.push(...colour(x, y), 255);
        return {width: 8, height: 8, data};
    };
    // Someone in dark clothes stands in front of an uneven green screen and reaches the bottom edge.
    assert.equal(edgeColour(image((x, y) => x > 1 && x < 6 && y > 2 ? [30, 30, 40] : [20, 200 + (x % 2) * 10, 40])), '#14d228');
    // One that is lit in the middle and dark in the corners: the colour of its brighter half.
    assert.equal(edgeColour(image((x, y) => y > 1 && y < 6 ? [30, 180, 60] : [15, 90, 30])), '#1a9b34');
    // A white wall or a dark room is no screen.
    assert.equal(edgeColour(image(() => [250, 250, 250])), null);
    assert.equal(edgeColour(image(() => [40, 30, 35])), null);
}

// --- The sums of a drag ---

// A dragged centre rests on the middle of the frame, or where the layer's edge meets the frame's edge.
assert.deepEqual(restingPlace(50.9, 20), {value: 50, guide: 50});
assert.deepEqual(restingPlace(21, 20), {value: 20, guide: 0});
assert.deepEqual(restingPlace(79.2, 20), {value: 80, guide: 100});
assert.deepEqual(restingPlace(60, 20), {value: 60, guide: null});
// ... or on a line of another layer, with its middle or with one of its edges; the nearest line wins.
assert.deepEqual(restingPlace(31, 10, [30]), {value: 30, guide: 30});
assert.deepEqual(restingPlace(39.5, 10, [30]), {value: 40, guide: 30});
assert.deepEqual(restingPlace(20.4, 10, [30]), {value: 20, guide: 30});
assert.deepEqual(restingPlace(49.2, 10, [49]), {value: 49, guide: 49});
assert.deepEqual([190, -190, 540, -180, 0, 45].map(shortestTurn), [-170, 170, 180, 180, 0, 45]);
// A clip that repeats wraps round when its start is dragged; another clip stops at its first second.
near(clipSecond(7.5, 6, true), 1.5, 'a repeating clip, later');
near(clipSecond(-1, 6, true), 5, 'a repeating clip, sooner');
assert.equal(clipSecond(-1, 6, false), 0);
assert.equal(clipSecond(2.5, 6, false), 2.5);

// --- The preview ---
{
    const {$, video, editor, boxes, state} = open([layer('logo', 'm_logo', {start: 1}), layer('clip', 'm_clip', {start: 2, source_start: 1.5, opacity: 0.5})]);
    // At the start nothing is on screen yet, but each layer already has its element, hidden.
    assert.deepEqual(boxes().map(box => [box.children[0].tagName, box.hidden]), [['IMG', true], ['VIDEO', true]]);
    assert.equal(boxes()[1].children[0].src, '/media/layerview_b.mp4', 'a video layer plays its small preview copy');
    assert.equal(boxes()[1].children[0].muted, true);
    video.currentTime = 3;
    editor.tick();
    // 40% of a 200-pixel stage is 80 pixels wide; a 400 x 200 picture is half as tall; its middle is the middle of the stage.
    const [logo, clip] = boxes();
    assert.deepEqual([logo.hidden, logo.style.left, logo.style.top, logo.style.width, logo.style.height],
                     [false, '60px', '180px', '80px', '40px']);
    assert.equal(clip.style.opacity, '0.5');
    assert.equal(clip.children[0].currentTime, 2.5, 'one second after its start a clip that starts from 1.5 shows 2.5');
    // While the main video plays, the clip plays too; a clip that is a little behind catches up by its speed, without a jump.
    video.paused = false;
    video.currentTime = 3.1;
    editor.tick();
    assert.deepEqual([clip.children[0].paused, clip.children[0].currentTime, clip.children[0].playbackRate], [false, 2.5, 1.1]);
    clip.children[0].currentTime = 2.61;
    editor.tick();
    assert.equal(clip.children[0].playbackRate, 1, 'in step again: its own speed');
    video.currentTime = 4.5;  // the person jumped ahead
    editor.tick();
    assert.equal(clip.children[0].currentTime, 4, 'far off: it jumps');
    video.paused = true;
    // A crop shows part of the file: the box is the seen part, the picture inside is moved so the cut part falls outside.
    state.project.layers[0].crop_left = 50;
    editor.tick();
    assert.deepEqual([logo.style.width, logo.style.height, logo.children[0].style.width, logo.children[0].style.left], ['80px', '80px', '160px', '-80px']);
    // A hidden layer is not drawn; a deleted one loses its element.
    state.project.layers[1].hidden = true;
    state.project.layers.shift();
    editor.tick();
    assert.deepEqual(boxes().map(box => box.hidden), [true]);
    // The elements lie in the order of the layers, so the later layer covers the earlier one.
    state.project.layers.unshift(layer('third', 'm_logo'), layer('fourth', 'm_logo'));
    editor.tick();
    const [third, fourth, last] = boxes();
    state.project.layers.reverse();
    editor.tick();
    assert.deepEqual(boxes().map(box => [last, fourth, third].indexOf(box)), [0, 1, 2]);
    state.project.layers = state.project.layers.slice(0, 1);
    editor.tick();
    // The frame round the selected layer shows only while the layer is on screen.
    assert.equal($('layerFrame').hidden, true);
}

// --- Moving and resizing on the preview ---
{
    const {$, state, seen, boxes, dragOn, all, page, video} = open([layer('logo', 'm_logo', {x: 30, y: 30})]);
    video.currentTime = 1;
    const box = boxes()[0], typing = page.activeElement = new Element('textarea');
    // A press without a move selects the layer and is no undo step.
    dragOn(box, [60, 120], [[61, 121]]);
    assert.deepEqual([all()[0].x, seen.undo.length, $('layerSettings').hidden, $('layerFrame').hidden], [30, 0, false, false]);
    assert.equal(typing.blurred, true, 'a press on a layer takes the keyboard from a text box');
    // 20 pixels right on a 200-pixel stage is 10%; 40 pixels down on 400 is 10%.
    dragOn(box, [60, 120], [[70, 130], [80, 160]]);
    assert.deepEqual([all()[0].x, all()[0].y], [40, 40]);
    assert.deepEqual([seen.undo.length, seen.undo[0][0].x, seen.steps.at(-1)], [1, 30, 'changed'], 'one undo step, holding the place before');
    // Near the middle it rests on the middle, and the guide lines show while it is held there.
    box.onpointerdown({clientX: 80, clientY: 160, button: 0, pointerId: 1, currentTarget: box, target: box, preventDefault() {}, stopPropagation() {}});
    box.onpointermove({clientX: 98, clientY: 198});
    assert.deepEqual([all()[0].x, all()[0].y, $('snapGuideX').hidden, $('snapGuideX').style.left, $('dragCoordHud').textContent],
                     [50, 50, false, '50%', 'X 50% · Y 50%']);
    // With Alt it goes exactly where it is put.
    box.onpointermove({clientX: 98, clientY: 198, altKey: true});
    assert.deepEqual([all()[0].x, all()[0].y, $('snapGuideX').hidden], [49, 49.5, true]);
    // A pointer that is lost in the middle of a drag puts the layer back, with no undo step.
    box.onlostpointercapture();
    assert.deepEqual([state.project.layers[0].x, seen.undo.length, $('dragCoordHud').hidden], [40, 1, true]);
    // A corner makes it bigger round its middle: twice as far from the middle is twice as wide.
    const grip = $('layerFrame').children[3];  // the middle is at 80, 160
    dragOn(grip, [120, 180], [[160, 200]]);
    near(state.project.layers[0].width, 80, 'width after the corner drag');
    assert.deepEqual([state.project.layers[0].x, seen.undo.length], [40, 2]);
    // It stops where it is exactly as wide as the frame.
    dragOn(grip, [160, 200], [[181, 210]]);
    assert.equal(state.project.layers[0].width, 100);
    // A locked layer does not move, and a press that is already over starts nothing.
    state.project.layers[0].locked = true;
    dragOn(box, [80, 160], [[120, 200]]);
    state.project.layers[0].locked = false;
    box.gone = true;
    dragOn(box, [80, 160], [[120, 200]]);
    assert.deepEqual([state.project.layers[0].x, seen.undo.length], [40, 3]);
    // A press on the bare picture lets go of the layer.
    $('stage').listeners.pointerdown({target: video});
    assert.deepEqual([$('layerSettings').hidden, $('layerPick').hidden], [true, false]);
}

// --- The timeline ---
{
    const {$, state, seen, rows, row, dragOn, all, video} = open([layer('logo', 'm_logo', {start: 1}), layer('clip', 'm_clip', {start: 2, source_start: 1})]);
    // The row at the top is the layer in front; each block sits at its time.
    assert.deepEqual(rows().map(block => [block.textContent, block.style.left, block.style.width]), [['clip', '20%', '40%'], ['logo', '10%', '40%']]);
    assert.deepEqual($('layerLabels').children.map(label => label.children.map(button => button.title)), [['Hide', 'Turn its sound on', 'Lock'], ['Hide', 'Lock']]);
    // 100 pixels are one second. A drag along the row moves the layer and leaves the red line alone.
    dragOn(row('logo'), [300, 5], [[450, 5]]);
    assert.deepEqual([all()[0].start, all()[0].duration, video.currentTime, seen.undo.length], [2.5, 4, 0, 1]);
    assert.deepEqual(seen.dragging, [true, false], 'the editor is told while a drag lasts');
    // It cannot leave the video: a 4-second layer in a 10-second video starts at 6 at the latest.
    dragOn(row('logo'), [300, 5], [[2000, 5]]);
    assert.equal(all()[0].start, 6);
    // The right end makes it shorter or longer, and the red line follows so the last picture can be seen.
    let block = row('logo');
    dragOn(block, [999, 5], [[799, 5]], {on: block.children[1]});
    assert.deepEqual([all()[0].start, all()[0].duration], [6, 2]);
    near(video.currentTime, 7.97, 'the red line at the new end');
    // The left end of a clip: it starts later and shows the seconds it showed before.
    block = row('clip');
    dragOn(block, [200, 5], [[350, 5]], {on: block.children[0]});
    assert.deepEqual([all()[1].start, all()[1].duration, all()[1].source_start], [3.5, 2.5, 2.5]);
    // ... and it cannot start before its own first second.
    block = row('clip');
    dragOn(block, [350, 5], [[0, 5]], {on: block.children[0]});
    assert.deepEqual([all()[1].start, all()[1].source_start, all()[1].duration], [1, 0, 5]);
    // A clip that does not repeat cannot stay longer than it is.
    block = row('clip');
    dragOn(block, [600, 5], [[990, 5]], {on: block.children[1]});
    assert.equal(all()[1].duration, 6);
    // A click on a layer that is not on screen moves the red line to it; nothing is changed.
    const steps = seen.undo.length;
    video.currentTime = 9;
    dragOn(row('clip'), [300, 5], []);
    assert.deepEqual([video.currentTime, seen.undo.length], [1.01, steps]);
    // The buttons beside a row hide and lock it, each as one undo step.
    $('layerLabels').children[0].children[0].onclick({stopPropagation() {}});
    $('layerLabels').children[0].children[2].onclick({stopPropagation() {}});
    assert.deepEqual([all()[1].hidden, all()[1].locked, seen.undo.length, row('clip').className], [true, true, steps + 2, 'trackBlock layer video off locked selected']);
    assert.equal(row('clip').children.length, 0, 'a locked layer has no ends to drag');
    dragOn(row('clip'), [300, 5], [[500, 5]]);
    assert.equal(all()[1].start, 1, 'and it stays where it is');
    assert.equal(state.project.layers.length, 2);
}

// --- No more than four videos at one moment ---
{
    const clips = [0, 0, 0, 0, 5].map((start, number) => layer('clip' + number, 'm_clip', {start, duration: 3}));
    const {seen, row, dragOn, all, type, pick, $} = open(clips);
    dragOn(row('clip4'), [600, 5], [[200, 5]]);
    assert.deepEqual([all()[4].start, seen.undo.length], [5, 0], 'a fifth video at the same moment goes back');
    assert.deepEqual(seen.said.at(-1), ['Up to 4 videos can play at the same moment. Move or shorten one of them.', true]);
    // The same through the panel's box.
    pick('clip4');
    type('layer_start', 1);
    assert.deepEqual([all()[4].start, $('layer_start').value, seen.undo.length], [5, 5, 0]);
    // Right behind the others it is welcome: an end and a start at the same moment do not count twice.
    type('layer_start', 3);
    assert.deepEqual([all()[4].start, seen.undo.length], [3, 1]);
}

// --- Turn, mirror and crop ---
{
    // The layer is 80 x 40 pixels round 100, 200; its frame has four corners, four sides and the handle that turns it.
    const {$, seen, boxes, dragOn, all, pick, type, editor, state} = open([layer('logo', 'm_logo')]);
    pick('logo');
    const frame = $('layerFrame'), [, , , corner, left, right, top, , turn] = frame.children;
    assert.deepEqual([corner.style.left, corner.style.top, left.style.left, left.style.top, turn.style.left, turn.style.top],
                     ['80px', '40px', '0px', '20px', '40px', '-26px']);
    // From straight above the middle to straight right of it is a quarter turn.
    dragOn(turn, [100, 150], [[150, 200]]);
    assert.deepEqual([all()[0].rotation, seen.undo.length, frame.style.transform, boxes()[0].style.transform], [90, 1, 'rotate(90deg)', 'rotate(90deg)']);
    // Near an eighth of a turn it stops there; with Alt it does not.
    const at = degrees => [100 + 100 * Math.cos(degrees * Math.PI / 180), 200 + 100 * Math.sin(degrees * Math.PI / 180)];
    dragOn(turn, at(0), [at(43)]);
    assert.equal(all()[0].rotation, 135);
    dragOn(turn, at(0), [[...at(-88), {altKey: true}]]);
    assert.equal(all()[0].rotation, 47);
    // A double-click sets it upright again, and the panel's box turns it too.
    turn.ondblclick();
    assert.equal(all()[0].rotation, 0);
    type('layer_rotation', -30);
    assert.equal(all()[0].rotation, -30);
    type('layer_rotation', 400);
    assert.deepEqual([all()[0].rotation, $('layer_rotation').value], [180, 180]);
    // The frame of a layer that is turned upside down has its handles in reach on the picture, placed along its own sides.
    editor.tick();
    assert.deepEqual([turn.style.left, turn.style.top], ['40px', '-26px']);
    type('layer_rotation', 0);
    $('layerMirror').onclick();
    editor.tick();
    assert.deepEqual([all()[0].mirror, boxes()[0].style.transform, frame.style.transform], [true, 'rotate(0deg) scaleX(-1)', 'rotate(0deg)']);
    $('layerMirror').onclick();
    // Crop: a double-click on the layer shows its cut parts; the left side dragged 20 of 80 pixels inward cuts a quarter.
    boxes()[0].ondblclick();
    editor.tick();
    assert.deepEqual([frame.classList.contains('cropping'), boxes()[0].classList.contains('cropping'), $('layerCrop').textContent], [true, true, 'Done cropping']);
    const steps = seen.undo.length;
    dragOn(left, [60, 200], [[80, 230]]);
    let one = all()[0];
    assert.deepEqual([one.crop_left, one.crop_right, one.width, one.x, one.y, seen.undo.length], [25, 0, 30, 55, 50, steps + 1]);
    dragOn(right, [140, 200], [[120, 200]]);
    dragOn(top, [100, 180], [[100, 190]]);
    one = all()[0];
    assert.deepEqual([one.crop_right, one.width, one.x, one.crop_top, one.y], [25, 20, 50, 25, 51.25], 'what is left stays where it was');
    // A side can never pass the opposite one.
    dragOn(left, [80, 200], [[400, 200]]);
    assert.ok(all()[0].crop_left + all()[0].crop_right <= Layers.MOST_CROPPED);
    // "Undo the crop" brings all of it back, where it was.
    assert.equal($('layerCropReset').hidden, false);
    $('layerCropReset').onclick();
    one = all()[0];
    assert.deepEqual([one.crop_left, one.crop_right, one.crop_top, $('layerCropReset').hidden], [0, 0, 0, true]);
    for (const [key, value, off] of [['x', 50, 0.05], ['y', 50, 0.05], ['width', 40, 0.05]]) assert.ok(Math.abs(one[key] - value) < off, `${key} after undoing the crop: ${one[key]}`);
    // Escape leaves cropping first, and lets go of the layer the next time.
    assert.equal(editor.leave(), true);
    assert.deepEqual([$('layerCrop').textContent, $('layerSettings').hidden], ['Crop', false]);
    assert.equal(editor.leave(), true);
    assert.deepEqual([$('layerSettings').hidden, editor.leave()], [true, false]);
    // A locked layer cannot be cropped.
    all()[0].locked = true;
    boxes()[0].ondblclick();
    assert.deepEqual(seen.said.at(-1), ['This layer is locked. Unlock it first.', true]);
    state.project.layers[0].locked = false;
}
{
    // On a mirrored layer the side that is seen on the left holds the right of the file.
    const {$, all, pick, dragOn} = open([layer('logo', 'm_logo', {mirror: true})]);
    pick('logo');
    $('layerCrop').onclick();
    dragOn($('layerFrame').children[4], [60, 200], [[80, 200]]);
    assert.deepEqual([all()[0].crop_left, all()[0].crop_right, all()[0].x], [0, 25, 55]);
}
{
    // On a layer turned by a quarter its left side points up, so a drag down cuts it, and the middle moves down.
    const {$, all, pick, dragOn} = open([layer('logo', 'm_logo', {rotation: 90})]);
    pick('logo');
    $('layerCrop').onclick();
    dragOn($('layerFrame').children[4], [100, 160], [[100, 180]]);
    assert.equal(all()[0].crop_left, 25);
    near(all()[0].x, 50, 'across');
    near(all()[0].y, 52.5, 'down');
}

// --- Looks ---
{
    const {$, state, seen, boxes, all, pick, type, editor} = open([layer('logo', 'm_logo')]);
    pick('logo');
    const box = () => boxes()[0], picture = () => box().children[0];
    type('layer_radius', 50, ['input', 'change']);
    type('layer_border', 2, ['input', 'change']);
    type('layer_border_color', '#ff0000');
    type('layer_shadow', 100, ['input', 'change']);
    editor.tick();
    // The box is 80 x 40 pixels: half way to a full round is a radius of 10; 2% of the 200-pixel stage is 4 pixels.
    assert.deepEqual([box().style.borderRadius, box().style['--edge'], box().style['--edgeColour'], box().style.filter],
                     ['10px', '4px', '#ff0000', 'drop-shadow(0px 1.6px 2.4px rgba(0,0,0,0.8))']);
    // On a mirrored layer that is turned, the shadow still falls down.
    type('layer_rotation', 90);
    $('layerMirror').onclick();
    editor.tick();
    assert.match(box().style.filter, /^drop-shadow\(-1\.6px [\d.e-]+px 2\.4px/);
    // Brightness, contrast and colour strength show at once, and can be put back together.
    type('layer_brightness', 120, ['input', 'change']);
    type('layer_saturation', 0, ['input', 'change']);
    editor.tick();
    assert.equal(picture().style.filter, 'brightness(1.2) contrast(1) saturate(0)');
    assert.equal($('layerColourReset').hidden, false);
    $('layerColourReset').onclick();
    assert.deepEqual([all()[0].brightness, all()[0].saturation, $('layerColourReset').hidden], [1, 1, true]);
    type('layer_blend', 'screen');
    editor.tick();
    assert.equal(box().style.mixBlendMode, 'screen');
    // Choosing what is chosen already is no undo step.
    const steps = seen.undo.length;
    type('layer_blend', 'screen');
    assert.equal(seen.undo.length, steps);
}

// --- Marks, and coming and going ---
{
    const {$, boxes, all, pick, type, editor, seen, video, dragOn, row, page} = open([layer('logo', 'm_logo', {start: 1, duration: 6, x: 30, y: 30})]);
    const mark = () => { $('layerMark').onclick(); editor.tick(); };
    video.currentTime = 2;
    pick('logo');
    assert.deepEqual([$('layerMark').textContent, $('layerMarksClear').hidden], ['Mark this place', true]);
    mark();
    assert.deepEqual(all()[0].points, [{t: 1, x: 30, y: 30, width: 40, rotation: 0}]);
    assert.equal($('layerMark').textContent, 'Remove this mark');
    // Moved at another moment, the layer gets a mark there by itself, in one undo step, however far the drag goes.
    video.currentTime = 4;
    editor.tick();
    dragOn(boxes()[0], [60, 120], [[80, 160], [100, 200], [120, 240]]);
    assert.deepEqual([all()[0].points.map(point => [point.t, point.x, point.y]), seen.undo.length], [[[1, 30, 30], [3, 60, 60]], 2]);
    // Half way between them it is half way there; its frame and the panel's numbers follow.
    video.currentTime = 3;
    editor.tick();
    assert.deepEqual([boxes()[0].style.left, boxes()[0].style.top, $('layerFrame').style.left, $('layer_x').value], ['50px', '160px', '50px', 45]);
    // Two diamonds on its block; a press on one takes the red line there.
    const diamonds = row('logo').children.filter(child => child.className === 'mark');
    assert.deepEqual(diamonds.map(one => one.style.left), [1 / 6 * 100 + '%', '50%']);
    diamonds[1].onpointerdown({stopPropagation() {}});
    assert.equal(video.currentTime, 4);
    // Bigger and turned at the second mark: the picture is drawn larger there, by a scale that carries its border along.
    type('layer_width', 80);
    type('layer_rotation', 90);
    editor.tick();
    assert.deepEqual([all()[0].width, all()[0].points[1].width, boxes()[0].style.transform], [40, 80, 'rotate(90deg) scale(2)']);
    // Trimming its start leaves the marks on their moments.
    video.currentTime = 1.5;
    editor.trim('start');
    assert.deepEqual([all()[0].start, all()[0].points.map(point => point.t)], [1.5, [0.5, 2.5]]);
    // A crop keeps the picture where it is at every mark.
    video.currentTime = 2;
    editor.tick();
    $('layerCrop').onclick();
    dragOn($('layerFrame').children[4], [20, 120], [[40, 120]]);
    assert.deepEqual([all()[0].crop_left, all()[0].width, all()[0].points.map(point => [point.x, point.y, point.width])], [25, 30, [[35, 30, 30], [60, 65, 60]]]);
    editor.leave();
    // On a mark the button takes it away; without marks the layer stays where it is at the red line.
    video.currentTime = 4;
    editor.drawPanel();
    mark();
    assert.equal(all()[0].points.length, 1);
    mark();
    assert.equal(all()[0].points.length, 2);
    $('layerMarksClear').onclick();
    assert.deepEqual([all()[0].points, all()[0].x, all()[0].width], [[], 35, 30]);
    // Coming and going.
    assert.deepEqual([$('layerEnterRow').hidden, $('layerLeaveRow').hidden], [true, true]);
    type('layer_enter', 'left');
    type('layer_enter_time', 1);
    video.currentTime = 1.5;
    editor.tick();
    assert.deepEqual([$('layerEnterRow').hidden, boxes()[0].style.left], [false, '40px'], 'while it is picked and the video rests, it shows where it will be');
    video.paused = false;
    editor.tick();
    assert.equal(boxes()[0].style.left, '-60px', 'when the video plays it is outside at its first moment');
    assert.equal(page.activeElement, null);
}
{
    // A layer that has just been added at the red line is still coming in there. It can be seen and worked on all the same.
    for (const [name, coming] of [['pop', {enter: 'pop'}], ['zoom', {enter: 'zoom'}], ['slide', {enter: 'top'}], ['fade', {fade_in: 1}]]) {
        const {boxes, pick, state, editor, video} = open([layer('new', 'm_logo', {start: 2, enter_time: 1, ...coming}), layer('other', 'm_logo', {start: 2})]);
        const look = () => { const {transform, opacity, top} = boxes()[0].style; return [transform, opacity, top].join(); };
        video.currentTime = 2;
        pick('other');
        const away = look(), whole = [boxes()[1].style.transform, '1', boxes()[1].style.top].join();
        assert.notEqual(away, whole, name);
        pick('new');
        assert.equal(look(), whole, `${name}: picked, it shows whole`);
        video.paused = false;
        editor.tick();
        assert.equal(look(), away, `${name}: it comes in when the video plays`);
        video.paused = true;
        state.pane = 'style';
        editor.tick();
        assert.equal(look(), away, `${name}: and when something else is worked on`);
    }
}
{
    // Speed: the same part of a clip in half the time; its marks stay on what they were set on, and the preview plays it as fast.
    const {all, boxes, pick, type, editor, video, seen} = open([layer('clip', 'm_clip', {duration: 6, points: [{t: 2, x: 50, y: 50, width: 40, rotation: 0}]})]);
    pick('clip');
    type('layer_speed', 150, ['input']);
    type('layer_speed', 200, ['input']);
    type('layer_speed', 200);
    assert.deepEqual([all()[0].speed, all()[0].duration, all()[0].points[0].t, seen.undo.length], [2, 3, 1, 1]);
    video.currentTime = 1.5;
    video.paused = false;
    editor.tick();
    editor.tick();
    assert.deepEqual([boxes()[0].children[0].currentTime, boxes()[0].children[0].playbackRate], [3, 2]);
}

// --- Green screen ---
{
    const {$, boxes, all, pick, type, editor, seen, video} = open([layer('clip', 'm_clip', {duration: 6})]);
    video.currentTime = 1;
    pick('clip');
    // Turning it on finds the screen's colour by itself; a canvas takes the clip's place.
    $('layer_key').checked = true;
    $('layer_key').onchange();
    editor.tick();
    const [clip, canvas] = boxes()[0].children;
    assert.deepEqual([all()[0].key, all()[0].key_color, seen.undo.length, $('layerKeyRow').hidden], [true, '#14dc28', 1, false]);
    assert.deepEqual([canvas.tagName, canvas.hidden, clip.style.visibility, keyed.at(-1)], ['CANVAS', false, 'hidden', ['VIDEO', '20,220,40', 0.16]]);
    assert.deepEqual([canvas.style.width, canvas.style.left], [clip.style.width, clip.style.left], 'the canvas lies where the clip lies');
    type('layer_key_strength', 80, ['input']);
    editor.tick();
    assert.equal(keyed.at(-1)[2], 0.32, 'a slider shows its change while it moves');
    type('layer_key_strength', 80);
    // Picking the colour on the layer: the screen shows again, and a press takes the colour that is there. (The box is 80 pixels wide.)
    $('layerKeyPick').onclick();
    editor.tick();
    assert.deepEqual([canvas.hidden, clip.style.visibility, $('layerKeyPick').textContent], [true, '', 'Cancel']);
    boxes()[0].onpointerdown({button: 0, offsetX: 20, offsetY: 10, preventDefault() {}, stopPropagation() {}});
    editor.tick();
    assert.deepEqual([all()[0].key_color, canvas.hidden, $('layerKeyPick').textContent], ['#000025', false, 'Pick it on the layer']);
    // Escape leaves picking without a change.
    $('layerKeyPick').onclick();
    assert.equal(editor.leave(), true);
    assert.equal(all()[0].key_color, '#000025');
    $('layer_key').checked = false;
    $('layer_key').onchange();
    editor.tick();
    assert.deepEqual([canvas.hidden, clip.style.visibility], [true, '']);
}

// --- A blur box ---
{
    const {$, all, boxes, editor, video, seen, dragOn, pick} = open([layer('logo', 'm_logo')]);
    video.currentTime = 3;
    $('layerBlurAdd').onclick();
    editor.tick();
    const box = all()[1], frame = $('layerFrame');
    assert.deepEqual([box.kind, box.media, box.start, box.duration, box.width, box.height, seen.undo.length], ['blur', null, 3, 4, 40, 20, 1]);
    // 40% of 200 pixels wide, 20% of 400 pixels high; at 40 the blur is 40% of a twentieth of the width.
    assert.deepEqual([boxes()[1].style.width, boxes()[1].style.height, boxes()[1].style.backdropFilter, boxes()[1].children.length], ['80px', '80px', 'blur(4px)', 0]);
    assert.deepEqual([frame.classList.contains('stretches'), $('layerBlurRow').hidden, $('layerPictureLook').hidden, $('layerCropRow').hidden, $('layerSound').hidden], [true, false, true, true, true]);
    // Its sides stretch it, and the opposite side stays where it is. (Its middle is at 100, 200.)
    dragOn(frame.children[5], [140, 200], [[160, 200]]);
    assert.deepEqual([all()[1].width, all()[1].height, all()[1].x], [50, 20, 55]);
    dragOn(frame.children[6], [110, 160], [[110, 200]]);
    assert.deepEqual([all()[1].height, all()[1].y], [10, 55]);
    // A corner makes both bigger.
    dragOn(frame.children[3], [160, 240], [[210, 260]]);
    near(all()[1].width / all()[1].height, 5, 'its shape stays');
    $('layerFill').onclick();
    assert.deepEqual([all()[1].x, all()[1].y, all()[1].width, all()[1].height], [50, 50, 100, 100]);
    pick('logo');
    assert.deepEqual([$('layerBlurRow').hidden, $('layerPictureLook').hidden], [true, false]);
}

// --- One-click places ---
{
    const {$, all, pick, seen} = open([layer('logo', 'm_logo', {rotation: 20})], {width: 1080});
    pick('logo');
    const holds = () => Layers.layerBox(all()[0], PICTURE, 1080, 1920);
    for (const [id, top, height] of [['layerFill', 0, 1920], ['layerTop', 0, 960], ['layerBottom', 960, 960]]) {
        $(id).onclick();
        const box = holds();
        for (const [side, value] of Object.entries({left: 0, top, width: 1080, height})) assert.ok(Math.abs(box[side] - value) < 0.5, `${id} ${side}: ${box[side]}`);
        assert.equal(all()[0].rotation, 0);
        assert.equal(all()[0].crop_left, all()[0].crop_right, 'the same is cut from both sides');
    }
    // Corners: small, a little in from the edges; pressing again goes round.
    const places = [];
    for (let press = 0; press < 5; press++) { $('layerCorner').onclick(); places.push([all()[0].x > 50, all()[0].y > 50].join()); }
    assert.deepEqual(places, ['true,false', 'true,true', 'false,true', 'false,false', 'true,false']);
    assert.deepEqual([all()[0].width, seen.undo.length], [30, 8]);
}

// --- Several layers at once ---
{
    const {$, state, seen, boxes, dragOn, all, editor, row, rows, video} = open([
        layer('one', 'm_logo', {x: 20, y: 30, start: 1}), layer('two', 'm_logo', {x: 70, y: 60, start: 3}), layer('three', 'm_logo', {start: 0, locked: true})]);
    video.currentTime = 3.5;
    editor.tick();
    const press = (target, more) => target.onpointerdown({clientX: 0, clientY: 0, button: 0, pointerId: 1, currentTarget: target, target, preventDefault() {}, stopPropagation() {}, ...more});
    press(boxes()[0]);
    boxes()[0].onpointerup();
    press(boxes()[1], {ctrlKey: true});
    editor.tick();
    assert.deepEqual([$('layerMany').hidden, $('layerMany').textContent, $('layerSettings').hidden, $('layerActions').hidden, $('layerFrame').hidden],
                     [false, '2 layers selected. Drag one of them to move them all.', true, false, true]);
    assert.deepEqual(boxes().map(box => box.classList.contains('picked')), [true, true, false]);
    // A drag of one moves both; the group stops when one of them has gone as far as it can.
    dragOn(boxes()[0], [40, 120], [[60, 160]]);
    assert.deepEqual(all().map(one => [one.x, one.y]), [[30, 40], [80, 70], [50, 50]]);
    dragOn(boxes()[0], [60, 160], [[600, 160]]);
    assert.deepEqual(all().map(one => one.x), [100, 150, 50]);
    // Along the timeline they keep their distance too: "two" ends with the video, so neither goes further.
    dragOn(row('one'), [200, 5], [[900, 5]]);
    assert.deepEqual(all().map(one => one.start), [4, 6, 0]);
    assert.equal(seen.undo.length, 3);
    // Hide and lock mean all of them.
    $('layerHide').onclick();
    assert.deepEqual([all().map(one => one.hidden), $('layerHide').textContent], [[true, true, false], 'Show']);
    $('layerHide').onclick();
    // Duplicates lie just in front of what they were made from, a little aside, and are selected.
    $('layerDuplicate').onclick();
    assert.deepEqual(all().map(one => one.name), ['one', 'one', 'two', 'two', 'three']);
    assert.deepEqual([all()[1].x, all()[1].y, all()[1].start], [103, 43, 4]);
    assert.ok(all().every(one => /^ly_[a-z0-9]{6,16}$/.test(one.id) || ['one', 'two', 'three'].includes(one.id)));
    assert.equal(new Set(all().map(one => one.id)).size, 5);
    // Delete takes the selected ones that are not locked.
    assert.equal(editor.selectAll(), true);
    assert.deepEqual(rows().map(block => block.classList.contains('selected')), [true, true, true, true, true]);
    editor.remove();
    assert.equal(names(all()), 'three');
    editor.selectAll();
    editor.remove();
    assert.deepEqual([names(all()), seen.said.at(-1)], ['three', ['This layer is locked. Unlock it first.', true]]);
    state.pane = 'style';
    assert.equal(editor.selectAll(), false, 'on another panel Ctrl+A is not for layers');
}
{
    // A click on one of several selected layers, without a drag, leaves only that one selected.
    const {$, dragOn, row, editor} = open([layer('one', 'm_logo'), layer('two', 'm_logo')]);
    editor.selectAll();
    dragOn(row('one'), [10, 5], []);
    assert.deepEqual([$('layerSettings').hidden, $('layerName').value], [false, 'one']);
    row('two').onpointerdown({clientX: 0, clientY: 0, button: 0, shiftKey: true, target: row('two'), preventDefault() {}});
    assert.equal($('layerMany').hidden, false);
}

// --- Snapping to other layers ---
{
    const {state, dragOn, row, all, boxes, editor, video} = open([layer('one', 'm_logo', {x: 25, y: 20, start: 1, duration: 2}), layer('two', 'm_logo', {x: 60, y: 60, start: 5, duration: 2})]);
    state.snaps = true;
    video.currentTime = 9;
    // Its start comes to rest on the end of the other one, and its end on the other one's start.
    dragOn(row('two'), [500, 5], [[305, 5]]);
    near(all()[1].start, 3, 'start on an end');
    all()[1].start = 6.03;
    dragOn(row('one'), [100, 5], [[405, 5]]);
    near(all()[0].start, 4.03, 'end on a start');
    // On the preview its left edge comes to rest on the other one's left edge.
    Object.assign(all()[0], {start: 0, duration: 10});
    Object.assign(all()[1], {start: 0, duration: 10, width: 30});
    video.currentTime = 1;
    editor.tick();
    dragOn(boxes()[1], [120, 240], [[42, 240]]);  // to 21%, and 20% puts both left edges on 5%
    assert.equal(all()[1].x, 20);
}

// --- Split and trim at the red line ---
{
    const {$, all, pick, editor, video, seen} = open([layer('clip', 'm_clip', {start: 1, source_start: 1, duration: 4, fade_in: 0.5, fade_out: 0.5}), layer('logo', 'm_logo')]);
    editor.split();
    assert.deepEqual(seen.said.at(-1), ['Pick a layer to split first.', true]);
    pick('clip');
    video.currentTime = 9;
    editor.split();
    assert.deepEqual([all().length, seen.said.at(-1)[1]], [2, true], 'the red line is outside');
    video.currentTime = 2.5;
    $('layerSplit').onclick();
    assert.deepEqual(all().map(one => [one.name, one.start, one.duration, one.source_start, one.fade_in, one.fade_out]),
                     [['clip', 1, 1.5, 1, 0.5, 0], ['clip', 2.5, 2.5, 2.5, 0, 0.5], ['logo', 0, 4, 0, 0, 0]]);
    assert.equal(seen.undo.length, 1);
    // The second part is selected. "[" lets it start at the red line; a clip cannot start before its first second.
    video.currentTime = 3;
    editor.trim('start');
    assert.deepEqual([all()[1].start, all()[1].duration, all()[1].source_start], [3, 2, 3]);
    video.currentTime = 4;
    editor.trim('end');
    assert.deepEqual([all()[1].start, all()[1].duration], [3, 1]);
    // A picture can also be made longer that way.
    pick('logo');
    video.currentTime = 7;
    editor.trim('end');
    assert.equal(all()[2].duration, 7);
    // With the red line at the very end of the video it lasts to that end, not a hair less.
    video.currentTime = 10;
    editor.trim('end');
    assert.equal(all()[2].duration, 10);
    video.currentTime = 7;
    editor.trim('end');
    const steps = seen.undo.length;
    video.currentTime = 7.5;
    editor.trim('start');
    assert.deepEqual([all()[2].start, seen.undo.length, seen.said.at(-1)[1]], [0, steps, true]);
}

// --- Sound ---
{
    const {$, state, seen, boxes, all, pick, type, editor, video, dragOn} = open([
        layer('clip', 'm_clip', {duration: 6, fade_in: 2}), layer('song', 'm_song', {start: 1, duration: 8, volume: 0.5, muted: false}), layer('logo', 'm_logo')]);
    const soundRows = () => $('soundLanes').children.map(lane => lane.children[0].textContent);
    assert.deepEqual([soundRows(), $('layerLanes').children.length], [['song'], 2], 'a sound has its row under the main sound');
    assert.deepEqual($('soundLabels').children[0].children.map(button => button.title), ['Mute', 'Lock']);
    // On the preview the clip is silent and the song is only heard.
    video.currentTime = 1.5;
    editor.tick();
    const [clip, song] = boxes();
    assert.deepEqual([clip.children[0].muted, clip.hidden, song.children[0].tagName, song.children[0].muted, song.children[0].volume, song.hidden],
                     [true, false, 'AUDIO', false, 0.5, true]);
    assert.equal(song.children[0].src, '/media/layerview_c.m4a');
    // The speaker turns the clip's sound on; it comes in with the clip's fade.
    pick('clip');
    assert.deepEqual([$('layerSound').hidden, $('layerLook').hidden, $('layerMute').textContent], [false, false, 'Turn sound on']);
    $('layerMute').onclick();
    editor.tick();
    assert.deepEqual([all()[0].muted, clip.children[0].muted, clip.children[0].volume, $('layerMute').textContent], [false, false, 0.75, 'Mute']);
    // Setting a volume means it should be heard.
    $('layerMute').onclick();
    type('layer_volume', 40, ['input', 'change']);
    assert.deepEqual([all()[0].volume, all()[0].muted, $('layer_volume').nextElementSibling.textContent], [0.4, false, '40%']);
    // "Separate sound": the sound gets a block of its own at the same time, and the video falls silent.
    const steps = seen.undo.length;
    $('layerSeparate').onclick();
    editor.tick();
    assert.deepEqual([all().length, all()[0].muted, seen.undo.length, seen.undo.at(-1)[0].muted], [4, true, steps + 1, false]);
    const own = all()[3];
    assert.deepEqual([own.kind, own.media, own.name, own.start, own.duration, own.volume, own.muted, own.fade_in], ['audio', 'm_clip', 'Sound of clip', 0, 6, 0.4, false, 2]);
    assert.deepEqual([$('layerLook').hidden, $('layerOrder').hidden, $('layerSeparate').hidden, $('layerHide').hidden, $('layerFacts').textContent],
                     [true, true, true, true, 'Sound, 6 seconds long']);
    assert.equal($('layerFrame').hidden, true, 'a sound has no frame on the preview');
    // It can be moved and cut without the picture, and the video can be deleted while the sound stays.
    dragOn($('soundLanes').children[1].children[0], [100, 5], [[300, 5]]);
    assert.deepEqual([all()[3].start, all()[0].start], [2, 0]);
    pick('clip');
    editor.remove();
    assert.deepEqual([names(all()).split(' ').length, soundRows()], [3, ['song', 'Sound of clip']]);
    // A picture has no sound to set.
    pick('logo');
    assert.equal($('layerSound').hidden, true);
    // Arrow keys and the preview leave sounds alone.
    editor.selectAll();
    dragOn(boxes()[2], [100, 200], []);
    assert.equal(state.project.layers.length, 3);
}

// --- The arrow keys ---
{
    const {all, boxes, dragOn, row, editor, video, seen} = open([layer('logo', 'm_logo', {x: 30, y: 30})]);
    video.currentTime = 1;
    assert.equal(editor.nudge(0.5, 0), false, 'with nothing selected they step the red line');
    dragOn(boxes()[0], [60, 120], []);
    assert.equal(editor.nudge(0.5, 0), true);
    editor.nudge(0, -5);
    assert.deepEqual([all()[0].x, all()[0].y, seen.undo.length], [30.5, 25, 1], 'quick presses are one undo step');
    dragOn(row('logo'), [10, 5], []);
    assert.equal(editor.nudge(0.5, 0), false, 'after a press on the timeline they step the red line');
}

// --- The panel ---
{
    const {$, state, seen, type, pick, all, editor} = open([]);
    assert.deepEqual([$('layerEmpty').hidden, $('layerPick').hidden, $('layerSettings').hidden], [false, true, true], 'with no layers: the card that says what to do');
    state.project.layers = [layer('logo', 'm_logo'), layer('clip', 'm_clip', {start: 2})];
    editor.drawRows();
    editor.drawPanel();
    assert.deepEqual([$('layerEmpty').hidden, $('layerPick').hidden, $('layerSettings').hidden], [true, false, true], 'with layers, none picked: a hint');
    pick('clip');
    assert.deepEqual([$('layerName').value, $('layerFacts').textContent, $('layer_width').value, $('layer_opacity').value, $('layerLoopRow').hidden],
                     ['clip', 'Video, 6 seconds long', 40, 100, false]);
    assert.deepEqual([$('layerForward').disabled, $('layerBack').disabled], [true, false], 'the layer in front cannot come further forward');
    // A slider shows its change while it moves and is one undo step when it is let go.
    type('layer_width', 55, ['input']);
    type('layer_width', 70, ['input']);
    assert.deepEqual([all()[1].width, $('layer_width').nextElementSibling.textContent, seen.undo.length], [70, '70%', 0]);
    type('layer_width', 70);
    assert.deepEqual([seen.undo.length, seen.undo[0][1].width], [1, 40]);
    type('layer_opacity', 25, ['input', 'change']);
    assert.equal(all()[1].opacity, 0.25);
    // Numbers that cannot be are brought to the nearest that can; an empty box changes nothing.
    type('layer_duration', 99);
    assert.deepEqual([all()[1].duration, $('layer_duration').value], [6, 6], 'a clip stays as long as it is');
    type('layer_start', 9);
    assert.equal(all()[1].start, 4, 'a new start moves the layer as it is: six seconds end with the video');
    type('layer_fade_in', 4);
    type('layer_fade_out', 4);
    assert.deepEqual([all()[1].fade_in, all()[1].fade_out], [4, 2], 'the two fades share the layer\'s time');
    const steps = seen.undo.length;
    type('layer_duration', '');
    assert.deepEqual([all()[1].duration, $('layer_duration').value, seen.undo.length], [6, 6, steps]);
    // A clip that repeats can stay longer than it is.
    $('layer_loop').checked = true;
    $('layer_loop').onchange();
    type('layer_start', 0);
    type('layer_duration', 10);
    assert.deepEqual([all()[1].loop, all()[1].duration], [true, 10]);
    // A name is tidied; an empty one is not taken.
    type('layerName', '  My   clip ');
    assert.equal(all()[1].name, 'My clip');
    type('layerName', '   ');
    assert.deepEqual([all()[1].name, $('layerName').value], ['My clip', 'My clip']);
    // Back and forward change the order, which is the order on screen.
    $('layerBack').onclick();
    assert.equal(names(all()), 'clip logo');
    assert.deepEqual([$('layerForward').disabled, $('layerBack').disabled], [false, true]);
    $('layerForward').onclick();
    assert.equal(names(all()), 'logo clip');
    // A locked layer keeps its numbers and cannot be deleted; hide and lock still work.
    $('layerLock').onclick();
    assert.deepEqual([all()[1].locked, $('layer_width').disabled, $('layerDelete').disabled, $('layerLock').textContent, $('layerLockedNote').hidden],
                     [true, true, true, 'Unlock', false]);
    type('layer_width', 10);
    editor.remove();
    assert.deepEqual([all()[1].width, all().length], [70, 2]);
    assert.deepEqual(seen.said.at(-1), ['This layer is locked. Unlock it first.', true]);
    $('layerHide').onclick();
    assert.deepEqual([all()[1].hidden, $('layerHide').textContent], [true, 'Show']);
    $('layerLock').onclick();
    // Delete takes the layer away as one undo step that holds it, so undo brings it back.
    const before = seen.undo.length;
    $('layerDelete').onclick();
    assert.deepEqual([names(all()), seen.undo.length, names(seen.undo.at(-1)), $('layerSettings').hidden], ['logo', before + 1, 'logo clip', true]);
    // While the app is working nothing can be changed.
    pick('logo');
    state.busy = true;
    editor.drawPanel();
    type('layer_width', 10);
    editor.remove();
    assert.deepEqual([all()[0].width, all().length, $('layerFile').disabled, $('layer_width').disabled], [40, 1, true, true]);
    // The Layers panel is one of several: on another panel no layer counts as picked.
    state.busy = false;
    state.pane = 'style';
    editor.remove();
    assert.equal(all().length, 1);
}

// --- Adding ---
(async () => {
    const tick = () => new Promise(resolve => setImmediate(resolve));
    /** Choose a saved file in the Library dialog that the Layers panel opens. */
    function fromLibrary($, path) {
        window.chooseSavedFile = options => options.done({full_path: path});
        $('layerFromLibrary').onclick();
    }
    {
        const {$, state, seen, video, all, editor} = open([layer('logo', 'm_logo')]);
        let chooser;
        window.chooseSavedFile = options => { chooser = options; };
        $('layerFromLibrary').onclick();
        assert.deepEqual(chooser.types, ['image', 'video', 'audio'], 'only pictures, videos and sounds are offered');
        // A picture from the downloads: the page saves first, then sends where the red line is, and takes the answer.
        video.currentTime = 2.5;
        video.paused = false;
        const added = layer('new', 'm_logo', {start: 2.5});
        state.answer = {...state.project, revision: 9, layers: [...all(), added]};
        chooser.done({name: 'b.PNG', full_path: 'C:/d/b.PNG'});
        await tick();
        const sent = seen.requests[0];
        assert.deepEqual(seen.steps, ['save', 'send']);
        assert.deepEqual([sent.address, sent.method, sent.body.get('revision'), sent.body.get('time'), sent.body.get('path')],
                         ['/api/captions/p1/layers', 'POST', '8', '2.500', 'C:/d/b.PNG']);
        assert.deepEqual([video.paused, seen.said[0][0]], [true, 'Adding your layer…']);
        // The new layer is picked, and one undo step holds the layers before it.
        assert.deepEqual([$('layerName').value, names(seen.undo[0]), state.busy], ['new', 'logo', false]);
        // A video is made ready in the background: nothing is picked until it is there.
        state.answer = {...state.project, state: 'busy'};
        $('layerFile').files = [new File(['a clip'], 'clip.mp4')];
        $('layerFile').onchange();
        await tick();
        assert.deepEqual([seen.requests[1].body.get('file').name, $('layerFile').value, state.busy, seen.undo.length], ['clip.mp4', '', true, 1]);
        const clip = layer('clip', 'm_clip', {start: 2.5});
        state.project = {...state.project, state: 'ready', layers: [...state.project.layers, clip]};
        state.busy = false;
        editor.projectChanged();
        assert.deepEqual([$('layerName').value, seen.undo.length, names(seen.undo[1])], ['clip', 2, 'logo new']);
        // When the app refuses the file, the page is free again and says why.
        state.answer = Error('A layer can be a picture or a video.');
        fromLibrary($, 'C:/d/a.mp4');
        await tick();
        assert.deepEqual([state.busy, seen.said.at(-1), seen.undo.length], [false, ['A layer can be a picture or a video.', true], 2]);
        // A job that fails adds nothing: no layer is picked and no undo step is made.
        state.answer = {...state.project, state: 'busy'};
        fromLibrary($, 'C:/d/a.mp4');
        await tick();
        state.project = {...state.project, state: 'error'};
        state.busy = false;
        editor.projectChanged();
        assert.deepEqual([$('layerName').value, seen.undo.length], ['clip', 2]);
    }
    {
        // Four videos at the red line: a fifth is refused before anything is sent; a picture is still welcome.
        const {$, state, seen} = open([0, 1, 2, 3].map(number => layer('clip' + number, 'm_clip')));
        fromLibrary($, 'C:/d/a.mp4');
        await tick();
        assert.deepEqual([seen.requests.length, seen.saves], [0, 0]);
        assert.deepEqual(seen.said.at(-1), ['4 videos already play at this moment. Move the red line to another moment, or move or shorten one of them.', true]);
        state.answer = state.project;
        fromLibrary($, 'C:/d/b.png');
        await tick();
        assert.equal(seen.requests.length, 1);
    }
    {
        // Twenty layers are the most.
        const {$, seen} = open(Array.from({length: 40}, (_, number) => layer('logo' + number, 'm_logo')));
        $('layerFile').files = [new File(['a picture'], 'one-more.png')];
        $('layerFile').onchange();
        await tick();
        assert.deepEqual([seen.requests.length, seen.said.at(-1)], [0, ['A project can hold up to 40 layers. Delete one to add another.', true]]);
    }
    {
        // A clip from before layers existed has no small copy for the preview: it is asked for once, after a save.
        const old = {...CLIP, preview: undefined};
        const {state, seen, editor, boxes} = open([layer('clip', 'm_clip')], {layer_media: {m_clip: old}});
        assert.equal(boxes()[0].children[0].src, '/media/layer_b.mp4', 'until then the preview plays the file itself');
        state.answer = {...state.project, state: 'busy'};
        await tick();
        assert.deepEqual(seen.steps, ['save', 'send']);
        assert.deepEqual([seen.requests[0].address, seen.requests[0].body], ['/api/captions/p1/layers/previews', {revision: 8}]);
        state.project = {...state.project, state: 'ready'};
        editor.projectChanged();
        await tick();
        assert.equal(seen.requests.length, 1);
    }
    {
        // A filter is imitated until the app has made the preview copy that has it; then that copy is shown.
        const {$, state, seen, boxes, editor, pick, type} = open([layer('logo', 'm_logo')]);
        pick('logo');
        type('layer_filter', 'sepia');
        editor.tick();
        assert.equal(boxes()[0].children[0].style.filter, 'imitated-sepia() brightness(1) contrast(1) saturate(1)');
        const looked = {...state.project.layer_media, m_logo: {...PICTURE, looks: {sepia: 'layerview_s.png'}}};
        state.answer = {...state.project, layer_media: looked};
        await tick();
        assert.deepEqual([seen.requests.length, seen.requests[0].address], [1, '/api/captions/p1/layers/previews']);
        editor.tick();
        assert.deepEqual([boxes()[0].children[0].src, boxes()[0].children[0].style.filter], ['/media/layerview_s.png', 'brightness(1) contrast(1) saturate(1)']);
        // It is asked for once, and "None" needs no copy.
        type('layer_filter', 'none');
        type('layer_filter', 'sepia');
        await tick();
        assert.equal(seen.requests.length, 1);
        editor.tick();
        assert.equal(boxes()[0].children[0].src, '/media/layerview_s.png');
    }
    {
        // A new text has the captions' look and letters a little larger than theirs; typing draws it anew without changing its letters.
        const {page, $, state, seen, all, boxes, video, editor, pick, type} = open([layer('logo', 'm_logo')]);
        const answer = (media, text, width) => ({media, entry: {file: media + '.png', kind: 'image', name: text, width, height: 160, em: 160, text: {text, font: 'Roboto', align: 'center', color: '#ffee00', outline: 6, plate: 0, outline_color: '#000000', plate_color: '#0a0c14', greek_match: true}}});
        video.currentTime = 2;
        state.answer = answer('m_text1', 'Your text', 800);
        $('layerTextAdd').onclick();
        await tick();
        const asked = seen.requests[0];
        assert.deepEqual([asked.address, asked.body.text, asked.body.font, asked.body.color, asked.body.outline, asked.body.plate], ['/api/captions/p1/layers/text', 'Your text', 'Roboto', '#ffee00', 11.1, 0]);
        const text = () => all()[1];
        // Letters of 1920 x 5% x 1.3 = 124.8 pixels, a text five letters wide, on a frame of 960: 65%.
        assert.deepEqual([text().kind, text().media, text().start, text().width, text().y, seen.undo.length], ['text', 'm_text1', 2, 65, 30, 1]);
        assert.deepEqual([$('layerTextLook').hidden, $('layer_text').value, $('layer_font').value, $('layerFacts').textContent], [false, 'Your text', 'Roboto', '']);
        editor.tick();
        assert.equal(boxes()[1].children[0].src, '/media/m_text1.png');
        // Typed fast, it is drawn once, when the typing pauses; a wider text gets a wider layer. The whole burst is one undo step.
        const pause = () => new Promise(resolve => setTimeout(resolve, 340));
        state.answer = answer('m_text2', 'Hello', 400);
        for (const value of ['H', 'He', 'Hello']) { $('layer_text').value = value; $('layer_text').oninput(); }
        await pause();
        assert.deepEqual([seen.requests.length, seen.requests[1].body.text, text().media, text().width, text().name], [2, 'Hello', 'm_text2', 32.5, 'Hello']);
        state.answer = answer('m_text3', 'Hello you', 800);
        $('layer_text').value = 'Hello you';
        $('layer_text').oninput();
        await pause();
        assert.deepEqual([text().media, text().width, seen.undo.length, seen.undo[1][1].media], ['m_text3', 65, 2, 'm_text1']);
        $('layer_text').onchange();
        await tick();
        // A change of its look is a step of its own. An answer that comes after a newer question is let go.
        state.answer = answer('m_text4', 'Hello you', 800);
        type('layer_text_color', '#ff0000');
        await tick();
        assert.deepEqual([seen.requests.at(-1).body.color, text().media, seen.undo.length], ['#ff0000', 'm_text4', 3]);
        // An empty text is not drawn.
        const asks = seen.requests.length;
        $('layer_text').value = '  ';
        $('layer_text').onchange();
        await tick();
        assert.deepEqual([seen.requests.length, $('layer_text').value], [asks, 'Hello you']);
        // A sticker pops in; on a face, a layer goes where the app found it.
        state.answer = {media: 'm_fire', entry: {file: 'fire.png', kind: 'image', name: 'Sticker', width: 200, height: 200}};
        page.stickers[0].onclick();
        await tick();
        assert.deepEqual([seen.requests.at(-1).body.emoji, all()[2].kind, all()[2].width, all()[2].enter, $('layerTextLook').hidden], ['\u{1F525}', 'image', 25, 'pop', true]);
        state.answer = {found: true, x: 40, y: 20, scale: 33};
        $('layerFace').onclick();
        await tick();
        assert.deepEqual([seen.requests.at(-1).address, all()[2].x, all()[2].y, all()[2].width], ['/api/captions/p1/track-face', 40, 20, 33]);
        state.answer = {found: false, message: 'No face here.'};
        $('layerFace').onclick();
        await tick();
        assert.deepEqual([all()[2].x, seen.said.at(-1)], [40, ['No face here.', true]]);
        pick('Hello you');
    }
    {
        // A cover that is dragged while two clips change into each other keeps the size it has over one face.
        const many = value => Array(20).fill(value), track = 'track_0123456789ab.json';
        Layers.tracks.set(track, {kind: 'face', rate: 10, shape: 0.5, x: many(30), y: many(40), size: many(10), turn: many(0), cuts: [], unsure: [],
                                  also: Object.fromEntries(many(0).map((_, number) => [number, [70, 40, 12]]))});
        const {all, boxes, dragOn, video, editor} = open([layer('logo', 'm_logo', {follow: {track, since: 0, across: 0, down: 0, size: 1.35, turns: false, picks: []}})]);
        video.currentTime = 1;
        editor.tick();
        dragOn(boxes()[0], [100, 160], Array.from({length: 10}, (_, step) => [101 + step, 160]));
        const {across, down, size} = all()[0].follow;
        near(size, 1.35, 'size after the drag');
        assert.ok(across > 0.3 && across < 0.6 && Math.abs(down) < 0.05, `${across} ${down}`);
        Layers.tracks.delete(track);
    }
    {
        // Another project: what was picked in the first one is let go.
        const {$, state, editor, pick} = open([layer('logo', 'm_logo')]);
        pick('logo');
        assert.equal($('layerSettings').hidden, false);
        state.project = {...state.project, id: 'p2', layers: [layer('logo', 'm_logo')]};
        editor.projectChanged();
        assert.deepEqual([$('layerSettings').hidden, $('layerPick').hidden], [true, false]);
    }
    console.log('Layer editor checks passed.');
})().catch(error => { console.error(error); process.exit(1); });
