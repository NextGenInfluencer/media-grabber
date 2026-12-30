// The volume line and the recording of Captions Studio (static/captions_sound.js), without a window.
const assert = require('node:assert/strict');
require('../static/i18n.js');
const Sound = require('../static/captions_sound.js');
const line = [[1000, 100], [2000, 20], [4000, 200]];
for (const [at, level] of [[0, 1], [1000, 1], [1500, 0.6], [2000, 0.2], [3000, 1.1], [4000, 2], [9000, 2]]) assert.ok(Math.abs(Sound.lineAt(line, at) - level) < 1e-9, `${at}`);
assert.equal(Sound.lineAt([], 500), 1);
assert.deepEqual([Sound.parse(''), Sound.parse('no line'), Sound.parse('[[5,50]]')], [[], [], [[5, 50]]]);
const file = new DataView(Sound.wav(Float32Array.from([0, 1, -2]), 48000)), word = at => String.fromCharCode(...[0, 1, 2, 3].map(index => file.getUint8(at + index)));
assert.deepEqual([word(0), word(8), word(36), file.byteLength, file.getUint32(24, true), file.getInt16(46, true), file.getInt16(48, true)], ['RIFF', 'WAVE', 'data', 50, 48000, 32767, -32767]);
console.log('Sound tool checks passed.');
