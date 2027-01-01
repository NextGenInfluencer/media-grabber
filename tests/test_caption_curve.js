'use strict';
/* Speed curves: the sums, which the app does as well (speed_curve.py), and how a curve is changed. */
const assert = require('node:assert/strict');
globalThis.CaptionCurve = require('../static/captions_curve.js');
const Curve = globalThis.CaptionCurve, Crop = require('../static/captions_crop.js');
const near = (one, other, by = 1e-3, what = '') => assert.ok(Math.abs(one - other) <= by, `${what} ${one} is not ${other}`);

for (const {points, long, takes, plays} of require('./fixtures/curve_examples.json').examples) {
    near(Curve.takes(points, long), takes);
    for (const [time, second] of plays) near(Curve.plays(points, long, time), second, 2e-3, `at ${time}`);
}
for (const [name, points] of Object.entries(Curve.PRESETS)) {
    assert.ok(points.length >= 2 && points.length <= 5 && points[0][0] === 0 && points.at(-1)[0] === 1 && points.every(([, speed]) => speed >= 0.1 && speed <= 8), name);
    near(Curve.plays(points, 7, Curve.takes(points, 7)), 7, 1e-6, name);
}

// A piece of a curve runs as that piece did.
const points = Curve.PRESETS.middle_slow, long = 6, from = 0.2, to = 0.9, piece = Curve.cut(points, from, to);
assert.deepEqual([piece[0][0], piece.at(-1)[0], piece.length], [0, 1, 4]);
for (const place of [0, 0.3, 0.6, 1]) near(Curve.speedAt(piece, place), Curve.speedAt(points, from + place * (to - from)), 2e-3);
near(Curve.takes(piece, long * (to - from)), Curve.takes(points, long) - Curve.takes(Curve.cut(points, 0, from), long * from) - Curve.takes(Curve.cut(points, to, 1), long * (1 - to)), 5e-3);

// Points stay in their order and on the graph.
assert.deepEqual(Curve.moved(points, 1, 0.9, 99)[1], [0.58, 8]);
assert.deepEqual(Curve.moved(points, 0, 0.5, 0.01)[0], [0, 0.1]);
assert.deepEqual(Curve.moved(points, 3, 0.5, 2)[3], [1, 2]);
assert.deepEqual(points, Curve.PRESETS.middle_slow, 'the ready-made curve itself stays');
for (const speed of [0.1, 0.5, 1, 8]) near(Curve.speedOf(Curve.heightOf(speed)), speed, 1e-9);

// What is seen in a clip with a curve is found in the film it was made from, also when the clip was turned round first.
const made = {kind: 'curve', file: 'film.mp4', begin: 2, length: long, points};
near(Crop.origin([{file: 'bent.mp4', made_of: made}], 'bent.mp4', 1)[1], 2 + Curve.plays(points, long, 1), 1e-9);
assert.equal(Crop.origin([{file: 'bent.mp4', made_of: made}], 'bent.mp4', 1)[0], 'film.mp4');
console.log('Speed curve checks passed.');
