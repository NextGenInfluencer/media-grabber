// Hiding the side panel, folding the timeline, and closing a pop-up with a click beside it (static/captions_layout.js).
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');

const html = fs.readFileSync(path.join(__dirname, '../templates/captions.html'), 'utf8');
class Node {
    constructor() { this.heard = {}; this.attributes = {}; this.names = new Set(); this.classList = { toggle: (name, on) => { if (on) this.names.add(name); else this.names.delete(name); } }; }
    addEventListener(name, act) { this.heard[name] = act; }
    setAttribute(name, value) { this.attributes[name] = value; }
    focus() {}
}
const saved = new Map();
function start() {
    const nodes = new Map(), body = new Node(), hide = new Node(), dialog = Object.assign(new Node(), { open: true, close() { this.open = false; }, getBoundingClientRect: () => ({ left: 100, right: 500, top: 50, bottom: 300 }) });
    const $ = id => { assert.ok(html.includes(`id="${id}"`), `the page has no element ${id}`); if (!nodes.has(id)) nodes.set(id, new Node()); return nodes.get(id); };
    const context = { T: text => text, localStorage: { getItem: key => saved.get(key) ?? null, setItem: (key, value) => saved.set(key, value) },
        document: { body, getElementById: $, querySelectorAll: selector => (selector === '.hidePanel' ? [hide] : [dialog]) } };
    vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../static/captions_layout.js'), 'utf8') + ';globalThis.made = CaptionLayout.mount();', context);
    return { $, body, hide, dialog, layout: context.made };
}

// What was closed stays closed the next time, and always has a way back.
let page = start();
assert.deepEqual([...page.body.names], []);
page.hide.onclick(); page.$('foldTimeline').onclick();
page = start();
assert.deepEqual([...page.body.names].sort(), ['panel-hidden', 'timeline-folded']);
assert.equal(page.$('foldWord').textContent, 'Show the timeline');
page.$('showPanel').onclick(); page.layout.timeline(true);
assert.deepEqual([...page.body.names], []);
assert.equal(page.$('foldTimeline').attributes['aria-expanded'], 'true');

// Only a press and a release beside the window close it.
const { dialog } = page, inside = { target: dialog, clientX: 110, clientY: 60 }, beside = { target: dialog, clientX: 20, clientY: 60 }, inBox = { ...inside, target: {} };
const press = (down, up) => { dialog.open = true; dialog.heard.pointerdown(down); dialog.heard.click(up); return dialog.open; };
assert.equal(press(inside, inside), true, 'the edge of the window belongs to it');
assert.equal(press(inBox, beside), true, 'text selected with a drag that ends outside');
assert.equal(press(beside, inside), true);
assert.equal(press(beside, beside), false);

// Every pop-up keeps its buttons in view: they stand after the part that scrolls.
const dialogs = [...html.matchAll(/<dialog id="(\w+)"[^]*?<\/dialog>/g)];
assert.equal(dialogs.length, 9);
for (const [whole, id] of dialogs) assert.ok(whole.indexOf('class="dialogBody"') > 0 && whole.indexOf('dialogFoot') > whole.indexOf('class="dialogBody"'), id);
console.log('Layout checks passed.');
