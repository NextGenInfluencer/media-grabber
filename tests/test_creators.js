// Which creators the Creators screen shows, and in which order (static/creators.js).
const assert = require('node:assert/strict');
Object.assign(globalThis, require('../static/i18n.js'));
const { matching, sorted } = require('../static/creators.js');

const creator = (site, handle, more = {}) => ({ site, handle, name: handle, note: '', files: 0, new: null, ...more });
const all = [creator('tiktok', 'zoe', { files: 4 }), creator('instagram', 'ana', { note: 'Dances in Athens', files: 9 }),
  creator('youtube', '@beats', { name: 'Lofi Beats', new: { urls: ['a'] }, files: 1 })];
const names = list => list.map(row => row.handle);

assert.deepEqual(names(matching(all)), ['zoe', 'ana', '@beats']);
assert.deepEqual(names(matching(all, ' athens  DANCES ')), ['ana'], 'notes are searched too');
assert.deepEqual(names(matching(all, 'lofi')), ['@beats']);
assert.deepEqual(names(matching(all, '@ana')), ['ana']);
assert.deepEqual(names(matching(all, '', 'tiktok')), ['zoe']);
assert.deepEqual(names(matching(all, 'ana', 'tiktok')), []);
assert.deepEqual(names(sorted(all, 'new')), ['@beats', 'zoe', 'ana']);
assert.deepEqual(names(sorted(all, 'added')), ['zoe', 'ana', '@beats']);
assert.deepEqual(names(sorted(all, 'name')), ['ana', '@beats', 'zoe']);
assert.deepEqual(names(sorted(all, 'files')), ['ana', 'zoe', '@beats']);
assert.deepEqual(names(all), ['zoe', 'ana', '@beats'], 'the list itself keeps its order');
console.log('Creator list checks passed.');
