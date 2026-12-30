// What a row under "Your downloads" says and offers (static/download_list.js).
const assert = require('node:assert/strict');
Object.assign(globalThis, require('../static/i18n.js'));
const { copyMessage, statusOf, actionsOf, percentIn } = require('../static/download_list.js');
globalThis.canHaveCaptions = path => path.endsWith('.mp4');
const entry = (state, result = {}, message = '') => ({ state, result, message });

assert.equal(statusOf(entry('waiting')), 'Waiting to start');
assert.equal(statusOf(entry('running', {}, 'Downloading: 40.2% at 3MiB/s')), 'Downloading: 40.2% at 3MiB/s');
assert.equal(percentIn('Downloading: 40.2% at 3MiB/s'), '40');
assert.equal(percentIn('Merging files...'), undefined);
assert.equal(statusOf(entry('done', { file_path: 'C:/a.mp4', saved_count: 1 })), 'Saved to C:/a.mp4');
assert.equal(statusOf(entry('done', { file_path: 'C:/a/b.mp4', saved_count: 3, folder: 'C:/a', already_saved: 1 })),
  'Saved 3 files to C:/a. 1 post was already in your library');
assert.equal(statusOf(entry('done', { already_path: 'C:/a.mp4', already_saved: 1 })), 'You already have this post: C:/a.mp4');

assert.deepEqual(actionsOf(entry('waiting')), ['stop']);
assert.deepEqual(actionsOf(entry('running')), ['stop']);
assert.deepEqual(actionsOf(entry('done', { file_path: 'a.mp4', saved_count: 1 })), ['play', 'show', 'captions', 'copy']);
const newer = copy => actionsOf(entry('done', { file_path: 'a.mp4', saved_count: 1, other_format: true, copy }))[3];
assert.deepEqual([newer(), newer({ state: 'running' }), newer({ state: 'done' }), newer({ state: 'failed' })], ['everywhere', 'stopCopy', 'showCopy', 'everywhere']);
assert.equal(copyMessage(), '');
assert.equal(copyMessage({ state: 'running', message: 'Encoding... 40%' }), 'Making a copy that works everywhere. Encoding... 40%');
assert.equal(copyMessage({ state: 'done', file_path: 'C:/b.mp4' }), 'The copy is saved: C:/b.mp4');
assert.deepEqual(actionsOf(entry('done', { file_path: 'a.jpg', saved_count: 1 })), ['play', 'show', 'copy']);
assert.deepEqual(actionsOf(entry('done', { file_path: 'a.mp4', saved_count: 4 })), ['folder']);
assert.deepEqual(actionsOf(entry('done', { already_path: 'a.mp4' })), ['play', 'show', 'again']);
assert.deepEqual(actionsOf(entry('done')), []);
assert.deepEqual(actionsOf(entry('stopped')), ['retry']);
assert.deepEqual(actionsOf(entry('failed', { tools_may_help: true })), ['retry', 'update']);
assert.deepEqual(actionsOf(entry('failed', { login_required: true, tools_may_help: false })), ['retry', 'login']);
console.log('Download list checks passed.');
