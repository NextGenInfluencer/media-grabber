// The toolbar of Captions Studio (static/captions_toolbar.js): which tools show for what is selected, and which part of the panel.
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');

class Node {
    constructor(tag = 'div') {
        Object.assign(this, {tagName: tag.toUpperCase(), children: [], dataset: {}, style: {}, attributes: {}, textContent: '', open: false, names: new Set()});
        this.classList = {toggle: (name, on) => { if (on) this.names.add(name); else this.names.delete(name); }, add: name => this.names.add(name)};
    }
    append(...nodes) { this.children.push(...nodes); }
    replaceChildren(...nodes) { this.children = nodes; }
    prepend(...nodes) { this.children.unshift(...nodes); }
    setAttribute(name, value) { this.attributes[name] = value; }
}
const html = fs.readFileSync(path.join(__dirname, '../templates/captions.html'), 'utf8');
const nodes = new Map(), pressed = [];
const $ = id => {
    if (!nodes.has(id)) {
        assert.ok(html.includes(`id="${id}"`), `the page has no element ${id}`);
        const node = new Node();
        node.click = () => pressed.push(id);
        nodes.set(id, node);
    }
    return nodes.get(id);
};
// The parts of the real page, each with the tools it belongs to.
const parts = [...html.matchAll(/<(\w+)[^>]*data-part="([^"]+)"/g)].map(([, tag, tools]) => Object.assign(new Node(tag), {dataset: {part: tools}}));
const body = new Node('body');
const context = {document: {body, getElementById: $, createElement: tag => new Node(tag), querySelectorAll: selector => (selector === '[data-part]' ? parts : [])}, T: text => text, Image: class {}, console};
vm.createContext(context);
vm.runInContext(fs.readFileSync(path.join(__dirname, '../static/captions_toolbar.js'), 'utf8') + ';globalThis.Toolbar = CaptionToolbar;', context);

let layer = null, count = 0, sound = 'main', several = false, keep = true;
const panes = [];
const bar = context.Toolbar.mount({
    media: name => name, showPane: (...pane) => panes.push(pane.filter(Boolean).join('/')), layer: () => layer, layers: () => count, letGoOfLayers: () => { layer = null; count = 0; },
    canKeepSound: () => keep, clipSound: () => sound, clipIsVideo: () => sound !== '', freeze: () => pressed.push('freeze'), severalClips: () => several, redraw() {}, shown() {},
});
const words = () => $('toolbar').children.filter(node => node.dataset.tool).map(node => node.dataset.tool);
const press = name => $('toolbar').children.find(node => node.dataset.tool === name).onclick();
const shown = () => parts.filter(part => !part.names.has('offTool'));

assert.deepEqual(words(), ['captions', 'style', 'music', 'text', 'overlay', 'stickers', 'draw', 'filters', 'colour', 'shape', 'cover']);
assert.equal(bar.tool(), 'captions');
assert.ok(body.names.has('shows-captions'));

// A clip brings its own tools and a way back. The main sound's volume shows without letting go of the clip.
bar.pick('clip');
assert.deepEqual(words(), ['split', 'mainvolume', 'speed', 'curve', 'framing', 'better', 'freeze', 'reverse', 'copyclip', 'filters', 'colour', 'movement', 'replace', 'keep', 'remove']);
assert.deepEqual([bar.tool(), panes.at(-1), $('toolbar').children[0].className], ['mainvolume', 'audio/main/video', 'toolBack']);
press('filters');
assert.deepEqual([bar.tool(), panes.at(-1)], ['filters', 'video']);
// The tool stays open for the next clip, also when its volume is somewhere else.
bar.pick('clip');
assert.equal(bar.tool(), 'filters');
press('mainvolume'); sound = 'own'; several = true; keep = false;
bar.pick('clip');
assert.deepEqual([bar.tool(), words().includes('between'), words().includes('keep')], ['clipvolume', true, false]);
sound = '';
bar.pick('clip');
assert.ok(!words().some(name => name.endsWith('volume') || name === 'reverse'), 'a picture has no volume and no way back');
// Split and Delete act at once and leave the panel as it is.
const before = bar.tool();
press('split'); press('remove');
assert.deepEqual([pressed.slice(-2), bar.tool()], [['splitHere', 'deleteHere'], before]);

// Layers: the tools follow what the layer is.
layer = {id: 'a', kind: 'text', drawn: true, sound: false}; count = 1;
bar.layerPicked();
assert.deepEqual([bar.kind(), bar.tool()], ['layer', 'words']);
layer = {id: 'b', kind: 'audio', drawn: false, sound: true};
bar.layerPicked();
assert.deepEqual(words(), ['layersound', 'layertime', 'split', 'copy', 'remove']);
layer = null; count = 3;
bar.layerPicked();
assert.deepEqual(words(), ['split', 'copy', 'remove']);
count = 0;
bar.layerPicked();
assert.deepEqual([bar.kind(), bar.tool()], ['', 'overlay']);

// Every tool that opens a panel has something in it, and a section it is about stands open.
// Beside one caption the Style button says that it is about every line, and opens the same panel.
bar.pick('line');
assert.deepEqual(words(), ['captions', 'split', 'join', 'translate', 'timing', 'remove', 'allstyle']);
press('allstyle');
assert.equal(bar.tool(), 'style');

for (const set of [[''], ['line'], ['clip'], ['sound'], ['music'], ['layer']]) {
    if (set[0] === 'layer') { layer = {id: 'c', kind: 'text', drawn: true, sound: true}; count = 1; }
    sound = 'own'; several = true;
    bar.pick(set[0]);
    for (const node of $('toolbar').children.filter(child => child.dataset.tool && !child.className.includes('does'))) {
        node.onclick();
        const name = node.dataset.tool;
        if (node.dataset.tool === 'allstyle') continue;
        assert.equal($('toolHead').textContent, node.children[1].textContent);
        if (name !== 'captions') assert.ok(shown().length, `${name} shows nothing`);
        assert.ok(shown().every(part => part.dataset.part.split(' ').includes(name) && (part.tagName !== 'DETAILS' || part.open || part.dataset.part.includes('more'))), name);
    }
}
$('toolbar').children[0].onclick();
assert.deepEqual([bar.kind(), bar.tool(), panes.at(-1)], ['', 'captions', 'style']);
console.log('Toolbar checks passed.');
