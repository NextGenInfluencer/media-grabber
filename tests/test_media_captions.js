// Captions of Media Tools: the page shows the same words at once as the exported video (static/media_captions.js), in the looks of Captions Studio.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { short, shrink, corrected, taken, longer } = require('../static/media_captions.js');
const read = file => fs.readFileSync(path.join(__dirname, '..', file), 'utf8');

for (const { lines, shown } of JSON.parse(read('tests/fixtures/caption_chunks.json'))) {
  const made = short(lines);
  assert.deepEqual(made.map(cue => cue.text), shown);
  made.slice(1).forEach((cue, number) => assert.ok(cue.start >= made[number].end - 1e-6));
}
const line = { start: 1, end: 3, text: 'to the show', words: [{ start: 1, end: 1.5, text: 'to' }, { start: 1.5, end: 2, text: 'the' }, { start: 2.2, end: 3, text: 'show' }] };
assert.deepEqual(corrected(line, ' to  the snow ').words.map(word => [word.start, word.text]), [[1, 'to'], [1.5, 'the'], [2.2, 'snow']]);
const more = corrected(line, 'to the very big show');
assert.deepEqual([more.words.length, more.words[0].start, Math.round(more.words[4].end * 1000)], [5, 1, 3000]);
assert.equal(corrected(line, '').text, '');

// A long word gets as much smaller as in the exported video.
const looks = JSON.parse(read('static/caption_looks.json')), animation = JSON.parse(read('static/anim_constants.json'));
const parts = JSON.parse(read('tests/fixtures/caption_fit.json')).map(({ rows, em, look, width, height }) => shrink(rows, em, looks[look], width, height, animation));
assert.deepEqual(parts.map(part => Math.round(part * 1000) / 1000), JSON.parse(read('tests/fixtures/caption_fit_parts.json')));
assert.deepEqual([parts[0] < 0.85, parts[3]], [true, 1]);

// Listening again for a longer clip, with a translation right away: going back to what was said shows all of it.
const again = taken({ lines: ['old', 'new'], translated: ['παλιό', 'νέο'], language: 'Greek' });
assert.deepEqual([again.original, again.lines, again.language], [['old', 'new'], ['παλιό', 'νέο'], 'Greek']);
assert.deepEqual(taken({ lines: ['old'], translated: null, language: 'none' }).lines, ['old']);
for (const [heard, now, wanted] of [[[0, 2], [0, 4], true], [[0, 2], [0, null], true], [[1, 2], [null, 2], true], [[0, 2], [0.5, 2], false], [[null, null], [0, 4], false]]) {
  assert.equal(longer(heard, now), wanted, `${heard} and ${now}`);
}

// The looks are those of the editor, with heavier letters and larger.
const script = read('static/captions.js'), start = script.indexOf('const presets={') + 'const presets='.length;
const presets = new Function(`return ${script.slice(start, script.indexOf('};', start) + 1)}`)();
for (const [name, look] of Object.entries(JSON.parse(read('static/caption_looks.json')))) assert.deepEqual({ ...look, font: '', size: 0 }, { ...presets[name], font: '', size: 0 }, name);
console.log('Caption checks passed.');
