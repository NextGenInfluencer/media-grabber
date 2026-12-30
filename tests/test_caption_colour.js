// The colour sums of the Captions Studio preview (static/captions_colour.js), against the export's own (colour_table.py).
const assert = require('node:assert/strict');
const Colour = require('../static/captions_colour.js');
const {colours, examples} = require('./fixtures/colour_examples.json');
const near = (one, other, far, words) => one.forEach((value, part) => assert.ok(Math.abs(value - other[part]) <= far, `${words}: ${one} is not ${other}`));

for (const {grade, out} of examples) {
    const settings = Colour.parse(grade), change = Colour.apply(settings);
    assert.equal(Colour.textOf(settings), grade, 'the page and the app write the settings alike');
    colours.forEach((colour, index) => near(change(colour), out[index], 2e-5, `${grade} on ${colour}`));
}
assert.equal(Colour.textOf({shadows: 0, hsl: Colour.BANDS.map(() => [0, 0, 0]), curves: {all: [[0, 0], [255, 255]]}, wheels: {low: [0, 0, 0]}}), '', 'nothing moved, nothing kept');
assert.deepEqual(Colour.parse('no settings'), {});

// A table without any change gives back every colour, also between its steps.
const plain = Colour.table({});
for (const colour of colours) near(Colour.read(plain, colour), colour, 0.003, 'plain table');
// A filter comes last: here one that swaps red and blue. A match comes first.
const swapped = Uint8Array.from(plain, (_, at) => plain[at - at % 3 + 2 - at % 3]);
near(Colour.read(Colour.table({filter: swapped}), [1, 0.5, 0]), [0, 0.5, 1], 0.004, 'filter');
near(Colour.read(Colour.table({match: [500, 1000, 1000, 100, 0, 0], filter: swapped}), [0.5, 0.5, 0.5]), [0.5, 0.5, 0.35], 0.01, 'match, then filter');

// Automatic makes a dull, blue picture brighter and warmer, and leaves a good one nearly alone.
const picture = (count, make) => Uint8ClampedArray.from({length: count * 4}, (_, at) => (at % 4 === 3 ? 255 : make(Math.floor(at / 4) / count)[at % 4] * 255));
const dull = Colour.automatic(Colour.measure(picture(4000, share => [0.15 + share * 0.4, 0.17 + share * 0.42, 0.24 + share * 0.45])));
assert.ok(dull.whites > 30 && dull.blacks < -30 && dull.temperature > 10, JSON.stringify(dull));
const good = Colour.automatic(Colour.measure(picture(4000, share => [share, share, share])));
assert.ok(Object.values(good).every(value => Math.abs(value) < 15), JSON.stringify(good));
// Matching gives the other picture's average.
const own = Colour.measure(picture(1000, share => [share * 0.5, share * 0.5, share * 0.5])), wanted = Colour.measure(picture(1000, share => [0.3 + share * 0.6, 0.2 + share * 0.5, 0.1 + share * 0.4]));
const match = Colour.matching(own, wanted);
own.means.forEach((mean, part) => assert.ok(Math.abs(mean * match[part] / 1000 + match[part + 3] / 1000 - wanted.means[part]) < 0.01));
console.log('Colour checks passed.');
