// Which choices a Media Tools setup holds, and what happens to ones that no longer exist (static/media_setups.js).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
Object.assign(globalThis, require('../static/i18n.js'));
const { FIELDS, complete, same } = require('../static/media_setups.js');
const defaults = Object.fromEntries(FIELDS.map(id => [id, 'usual']));
const exists = (id, value) => value !== 'gone';

assert.deepEqual(complete(undefined, defaults, exists), defaults);
const loaded = complete({ convFormat: 'gif', convResize: 'gone', somethingOld: 'x' }, defaults, exists);
assert.equal(loaded.convFormat, 'gif');
assert.equal(loaded.convResize, 'usual', 'a choice that no longer exists is as in Default');
assert.deepEqual(Object.keys(loaded), FIELDS);
assert.ok(same({ ...defaults, convVignette: false }, { ...defaults, convVignette: 'false' }));
assert.ok(!same(loaded, defaults));

// Every choice in the panel belongs to a setup, except the ones that are about the file that is open.
const page = fs.readFileSync(path.join(__dirname, '../templates/index.html'), 'utf8');
const form = page.slice(page.indexOf('<form id="converterForm"'), page.indexOf('<!-- Metadata Cleaner -->'));
const controls = [...form.matchAll(/<(?:select|input)[^>]*\bid="(conv\w+)"/g)].map(match => match[1]);
const notKept = ['convTurn', 'convMirror', 'convBox', 'convResizeFit', 'convTargetX', 'convUpscale', 'convUpscaleMethod'];
assert.deepEqual(controls.filter(id => !notKept.includes(id)).sort(), [...FIELDS].sort());
console.log('Setup checks passed.');
