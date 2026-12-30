// Drawing on the preview (static/captions_drawing.js) and the ready titles (static/captions_titles.js), without a window.
'use strict';
const assert = require('node:assert/strict');
require('../static/i18n.js');

class Node {
    constructor(tag = 'div') { Object.assign(this, {tag, children: [], style: {}, dataset: {}, hidden: false, disabled: false, value: '', attributes: {}, className: '', textContent: '', classList: {toggle() {}}}); }
    append(...items) { this.children.push(...items); }
    replaceChildren(...items) { this.children = items; }
    setAttribute(name, value) { this.attributes[name] = value; }
    getBoundingClientRect() { return {left: 100, top: 50, width: 200, height: 400}; }
    setPointerCapture() {}
    getContext() { return this.ink ??= new Ink(); }
    toBlob(done) { done({strokes: this.ink.strokes}); }
}
class Ink {
    constructor() { this.calls = []; this.strokes = 0; }
    clearRect() { this.strokes = 0; this.calls = []; }
    stroke() { this.strokes += 1; this.calls.push(['stroke', this.globalCompositeOperation, this.globalAlpha, this.lineWidth]); }
}
for (const name of ['save', 'restore', 'beginPath', 'drawImage']) Ink.prototype[name] = function () {};
for (const name of ['moveTo', 'lineTo', 'quadraticCurveTo']) Ink.prototype[name] = function (...at) { this.calls.push([name, ...at]); };

const known = new Map(), pens = ['pen', 'marker', 'arrow', 'eraser'].map(pen => Object.assign(new Node('button'), {dataset: {pen}})), made = [];
globalThis.document = {
    getElementById: id => { if (!known.has(id)) known.set(id, new Node()); return known.get(id); },
    querySelectorAll: selector => (selector === '[data-pen]' ? pens : []),
    createElement: tag => { const node = new Node(tag); if (tag === 'canvas') made.push(node); return node; }, activeElement: null,
};
globalThis.requestAnimationFrame = work => work();
let resized;
globalThis.ResizeObserver = class { constructor(told) { resized = told; } observe() {} };
const $ = document.getElementById, {mount, boardSize, paint} = require('../static/captions_drawing.js');

(async () => {
    assert.deepEqual([boardSize(1080, 1920), boardSize(640, 360), boardSize(4320, 7680)], [{width: 1080, height: 1920}, {width: 1920, height: 1080}, {width: 2160, height: 3840}]);

    $('drawBoard').hidden = true;
    Object.assign($('drawColour'), {value: '#ff3b30'});
    Object.assign($('drawSize'), {value: '10'});
    const state = {project: {id: 'p1', width: 1080, height: 1920, duration: 10}, busy: false, kept: [], answer: true}, waits = [];
    const drawing = mount({project: () => state.project, busy: () => state.busy, pause() {}, keep: async (file, quiet) => { state.kept.push([file.strokes, quiet]); return state.answer; }, run: work => waits.push(work())});
    const board = $('drawBoard'), done = () => made[0].ink.strokes;
    const at = (x, y) => ({clientX: 100 + x * 200, clientY: 50 + y * 400, button: 0, pointerId: 1, preventDefault() {}, stopPropagation() {}});
    const draw = (...points) => { board.onpointerdown(at(...points[0])); for (const point of points.slice(1)) board.onpointermove(at(...point)); board.onpointerup(); };

    drawing.open();
    assert.deepEqual([board.hidden, board.width, board.height], [false, 1080, 1920], 'The board is as large as the exported frame');
    draw([.25, .25], [.5, .5], [.75, .25]);
    draw([.5, .75]);
    assert.equal(done(), 2, 'A line and a dot');
    const calls = made[0].ink.calls;
    assert.deepEqual(calls[0], ['moveTo', 270, 480], 'A stroke starts where the pointer was pressed');
    assert.deepEqual(calls.find(call => call[0] === 'stroke'), ['stroke', 'source-over', 1, 10.8]);

    // An arrow needs a length, and the eraser takes away instead of painting.
    pens[2].onclick();
    draw([.5, .5]);
    assert.equal(done(), 2, 'A press alone makes no arrow');
    draw([.1, .1], [.2, .3], [.9, .9]);
    pens[3].onclick();
    draw([.5, .5], [.6, .5]);
    assert.equal(made[0].ink.calls.at(-1)[1], 'destination-out');
    assert.equal(done(), 4);

    assert.equal(drawing.undo(), true);
    assert.equal(done(), 3);
    assert.equal(drawing.undo(true), true);
    assert.equal(done(), 4, 'Redo brings the stroke back');
    $('drawClear').onclick();
    assert.equal(done(), 0);
    assert.equal(done(), 0);
    assert.equal(drawing.undo(), false, 'With an empty board, undo belongs to the editor');

    // The eraser has nothing to do on an empty board.
    draw([.1, .1], [.2, .2]);
    assert.equal(done(), 0);
    pens[0].onclick();

    // Leaving the tool keeps the drawing and lets the selection be; a drawing that could not be kept stays on the board.
    draw([.1, .1], [.2, .2]);
    drawing.close();
    await Promise.all(waits);
    assert.deepEqual([state.kept, board.hidden], [[[1, true]], true]);
    drawing.open();
    assert.equal(done(), 0, 'The next drawing starts empty');
    state.answer = false;
    draw([.1, .1], [.2, .2]);
    await drawing.finish();
    assert.deepEqual([state.kept.at(-1), done()], [[1, false], 1]);

    // Another project gets an empty board of its own size.
    state.project = {id: 'p2', width: 1920, height: 1080, duration: 5};
    drawing.projectChanged();
    assert.deepEqual([board.hidden, board.width, done()], [false, 1920, 0]);
    state.busy = true;
    draw([.1, .1], [.2, .2]);
    assert.equal(done(), 0, 'Nobody draws while the app works on the project');

    const marker = new Ink();
    paint(marker, {pen: 'marker', colour: '#ffe100', size: 10, points: [[0, 0], [1, 1]]}, 1000, 2000);
    assert.deepEqual(marker.calls.at(-1), ['stroke', 'source-over', .45, 26]);

    // Ready titles
    const {TITLES, show} = require('../static/captions_titles.js'), Layers = require('../static/captions_layers.js'), pressed = [];
    show($('titles'), title => pressed.push(title.id));
    assert.equal($('titles').children.length, TITLES.length);
    $('titles').children[2].onclick();
    assert.deepEqual(pressed, [TITLES[2].id]);
    assert.equal(new Set(TITLES.map(title => title.id)).size, TITLES.length);
    for (const {id, layer, words} of TITLES) {
        assert.ok(words.trim(), id);
        for (const [key, value] of Object.entries(layer)) {
            const [low, high] = Layers.LAYER_LIMITS[key] || [];
            assert.ok(low === undefined ? ['enter', 'leave', 'behind'].includes(key) : value >= low && value <= high, `${id}: ${key}`);
        }
    }
    // A sample that is wider than its button is made smaller, and one that fits is left alone.
    for (const [offsetWidth, scale] of [[160, '0.5'], [60, '1']]) {
        const text = {style: {}, offsetWidth}, picture = {clientWidth: 88, firstElementChild: text, closest: () => picture};
        resized([{target: picture}]);
        assert.equal(text.style.scale, scale);
    }
    console.log('Drawing and title checks passed.');
})().catch(error => { console.error(error); process.exit(1); });
