'use strict';
/* A clip's own zoom and position: the sums, and how the player shows them. */
const assert = require('node:assert/strict');
globalThis.CaptionFraming = require('../static/captions_framing.js');
const Framing = globalThis.CaptionFraming, Player = require('../static/captions_player.js'), {splitSequence} = require('../static/captions.js');
const near = (one, other, by = 1e-6, what = '') => assert.ok(Math.abs(one - other) <= by, `${what} ${one} is not ${other}`);
const same = (one, other, by = 1e-3) => { for (const key of ['size', 'x', 'y']) near(one[key], other[key], by, key); };

for (const [frame, share, size, x, y] of require('./fixtures/frame_examples.json').examples) same(Framing.at(frame, share), {size, x, y}, 1e-9);
assert.equal(Framing.at(null, 0.5), null);

// Both halves of a split clip look as the whole one did, also when a half is split again.
const glide = {size: 1, x: 50, y: 50, to: {size: 2, x: 0, y: 100}, ease: 'soft'}, [first, second] = Framing.split(glide, 0.4), [inner] = Framing.split(second, 0.5);
for (const share of [0, 0.3, 1]) {
    same(Framing.at(first, share), Framing.at(glide, share * 0.4));
    same(Framing.at(second, share), Framing.at(glide, 0.4 + share * 0.6));
    same(Framing.at(inner, share), Framing.at(glide, 0.4 + share * 0.3));
}
const still = {size: 1.5, x: 20, y: 30};
assert.deepEqual(Framing.split(still, 0.4), [still, still]);
const cut = splitSequence([{asset: 'a', duration: 4, frame: glide}, {asset: 'b', duration: 2}], 6, 1, false);
assert.deepEqual(cut.map(clip => [clip.duration, clip.frame?.span]), [[1, [0, 0.25]], [3, [0.25, 1]], [2, undefined]]);
assert.ok(!('frame' in splitSequence([{asset: 'b', duration: 2}], 2, 1, false)[0]), 'a clip without a framing gets none');

// Before one end is changed, a half of a glide gets the framings that it really begins and ends with.
const whole = Framing.settled(second);
assert.equal(whole.span, undefined);
same(whole, Framing.at(second, 0)); same(whole.to, Framing.at(second, 1));
assert.equal(Framing.settled(still), still);

// The picture goes along with the pointer, and not beyond its edges.
const own = [1600, 900], box = [900, 900], from = {size: 2, x: 50, y: 50}, to = Framing.dragged(from, [115, -90], own, box), left = (frame, side) => (box[side] - own[side] * frame.size) * [frame.x, frame.y][side] / 100;
near(left(to, 0) - left(from, 0), 115, 0.5); near(left(to, 1) - left(from, 1), -90, 0.5);
assert.deepEqual([Framing.dragged(from, [9999, 9999], own, box)].map(one => [one.x, one.y])[0], [0, 0]);
assert.equal(Framing.dragged({size: 1, x: 50, y: 50}, [0, 100], own, box).y, 50, 'nothing to move on a side that just fits');

// Ready-made moves are framings that the app takes.
for (const [name, move] of Object.entries(Framing.MOVES)) {
    const made = move({x: 40, y: 60});
    if (name === 'none') { assert.equal(made, null); continue; }
    for (const one of [made, made.to].filter(Boolean)) assert.ok(one.size >= 1 && one.size <= 4 && one.x >= 0 && one.x <= 100 && one.y >= 0 && one.y <= 100, name);
}
const wide = 1300, seen = share => { const at = Framing.at(Framing.MOVES.left({x: 50, y: 50}), share); return (1000 - wide * at.size) * at.x / 100; };
assert.ok(seen(1) < seen(0), 'the picture slides to the left');

// How the page shows it: made larger round the place that stays, and cut off where the change is in the frame, not on the larger clip.
assert.deepEqual(Player.enlarged({opacity: 1, transform: 'translateX(-25%)'}, {size: 1.5, x: 20, y: 30}), {opacity: 1, frame: {size: 1.5, x: 20, y: 30}, transform: 'translateX(-25%) scale(1.5)', origin: '20% 30%'});
assert.equal(Player.enlarged({}, {size: 1, x: 20, y: 30}).transform, '');
const inset = text => text.match(/inset\((\S+) (\S+) (\S+) (\S+)\)/).slice(1).map(parseFloat), onFrame = (place, frame) => frame.x + (place - frame.x) * frame.size;
near(onFrame(inset(Player.change('wipeleft', 0.25, 300, 400, null, still).come.clip)[3], still), 75, 0.02);
near(onFrame(100 - inset(Player.change('wiperight', 0.25, 300, 400, null, still).come.clip)[1], still), 25, 0.02);
const circle = Player.change('circlecrop', 0.25, 300, 400, still, null).gone.clip.match(/circle\(([\d.]+)px at ([\d.]+)% ([\d.]+)%\)/).slice(1).map(Number);
near(circle[0] * 1.5, 31.3, 0.1); near(onFrame(circle[1], still), 50, 0.02); near(still.y + (circle[2] - still.y) * 1.5, 50, 0.02);
console.log('Zoom and position of a clip: checks passed.');
