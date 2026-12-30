'use strict';
const assert = require('node:assert/strict');
// Layers: the same list of examples that tests/test_caption_layers.py checks the export against.
const examples = require('./fixtures/layer_examples.json');
const Layers = require('../static/captions_layers.js');
const close = (actual, expected, message) => assert.ok(Math.abs(actual - expected) < 1e-6, `${message}: ${actual} is not ${expected}`);

assert.deepEqual(Layers.LAYER_LIMITS, examples.limits);
assert.deepEqual(Layers.LAYER_SWITCHES, examples.switches);
assert.deepEqual(Layers.LAYER_CHOICES, examples.choices);
assert.deepEqual(Layers.LAYER_COLOURS, examples.colours);
assert.deepEqual({soft: Layers.SHADOW_SOFT, fall: Layers.SHADOW_FALL, darkest: Layers.SHADOW_DARKEST}, examples.shadow);
assert.equal(Layers.BLUR_STRONGEST, examples.blur_strongest);
for (const example of examples.keys) assert.deepEqual(Layers.layerKey(Layers.fullLayer(example.layer)), example.key, example.name);
for (const example of examples.corners) close(Layers.layerCorner(Layers.fullLayer(example.layer), example.box), example.corner, example.name);
for (const example of examples.falls) {
    const shadow = Layers.layerShadow(Layers.fullLayer(example.layer), example.width);
    close(shadow.x, example.x, `${example.name}, across`);
    close(shadow.y, example.y, `${example.name}, down`);
}
assert.equal(Layers.MOST_LAYERS, examples.most_layers);
assert.equal(Layers.MOST_VIDEOS_AT_ONCE, examples.most_videos_at_once);
assert.equal(Layers.SHORTEST, examples.shortest);

for (const example of examples.boxes) {
    const layer = Layers.fullLayer({media: 'file', ...example.layer});
    const box = Layers.layerBox(layer, Layers.layerFile(layer, {file: example.media}, ...example.frame), ...example.frame);
    const turned = Layers.turnedBox(box, Layers.fullLayer(example.layer).rotation);
    for (const side of ['left', 'top', 'width', 'height']) {
        close(box[side], example.box[side], `${example.name}, ${side}`);
        close(turned[side], (example.turned || example.box)[side], `${example.name}, turned, ${side}`);
    }
}
// The player stops at the very end. There every layer is over, but its last picture is still seen, so a hidden face stays hidden.
{
    const cover = Layers.fullLayer({kind: 'blur', start: 0, duration: 7.3});
    assert.equal(Layers.layerVisible(cover, 7.3), false);
    for (const duration of [7.3, 7.3004, 7.2996]) assert.equal(Layers.layerVisible(cover, Layers.drawnSecond(duration, duration)), true, `the end of ${duration}`);
    assert.equal(Layers.drawnSecond(3, 7.3), 3);
    assert.equal(Layers.drawnSecond(3, 0), 3);
}
for (const example of examples.moments) {
    const layer = Layers.fullLayer(example.layer);
    assert.equal(Layers.layerVisible(layer, example.time), example.visible, example.name);
    if (example.opacity !== undefined) close(Layers.layerOpacity(layer, example.time), example.opacity, `${example.name}, opacity`);
    if (example.media_time !== undefined) close(Layers.layerMediaTime(layer, example.media, example.time), example.media_time, `${example.name}, clip time`);
}
assert.equal(Layers.MOST_POINTS, examples.most_points);
for (const example of examples.poses) {
    const pose = Layers.layerPose(Layers.fullLayer(example.layer), {kind: 'image', width: 200, height: 100}, 1000, 2000, example.time);
    for (const [key, value] of Object.entries(example.pose)) assert.ok(Math.abs(pose[key] - value) < 1e-5, `${example.name}, ${key}: ${pose[key]} is not ${value}`);
}
// A split layer goes on along the same path, and a clip at its own speed.
{
    const layer = Layers.fullLayer({id: 'ly_first01', start: 2, duration: 4, speed: 2, source_start: 1, points: [{t: 0, x: 0, y: 0, width: 20, rotation: 0}, {t: 4, x: 100, y: 50, width: 60, rotation: 90}]});
    const [first, second] = Layers.layerSplit(layer, {kind: 'video', duration: 20}, 3, 'ly_second1');
    assert.equal(second.source_start, 3);
    for (const time of [3, 4.2, 5.5]) assert.deepEqual(Layers.placeAt(second, time), Layers.placeAt(layer, time));
    assert.deepEqual(Layers.placeAt(first, 2.5), Layers.placeAt(layer, 2.5));
}
for (const example of examples.sounds) {
    close(Layers.layerLoudness(Layers.fullLayer(example.layer), example.media, example.time), example.loud, example.name);
}
for (const example of examples.fitted) {
    const layer = Layers.fitLayerTime(Layers.fullLayer(example.layer), example.media, example.duration);
    for (const [key, value] of Object.entries(example.fits)) assert.equal(layer[key], value, `${example.name}, ${key}`);
}
for (const example of examples.at_once) {
    assert.equal(Layers.mostVideosAtOnce(example.layers.map(Layers.fullLayer)), example.most, example.name);
}
// A layer keeps the values it has; only what it left out is filled in.
assert.deepEqual(Layers.fullLayer({id: 'ly_abc123', x: 10, hidden: true}).x, 10);
assert.equal(Layers.fullLayer({hidden: true}).hidden, true);
assert.equal(Layers.fullLayer({}).width, 40);

// Layers that follow something: the export has the same examples (tests/test_face_track.py).
for (const {why, layer, track, at} of require('./fixtures/follow_examples.json')) {
    Layers.tracks.set(layer.follow.track, track);
    for (const [time, place] of at) {
        const full = Layers.fullLayer({id: 'a', kind: 'blur', ...layer});
        assert.equal(Layers.layerVisible(full, time), place !== null && time < 9, `${why} ${time}`);
        if (place) {
            const found = Layers.placeAt(full, time);
            assert.deepEqual(['x', 'y', 'width', 'rotation'].map(key => Math.round(found[key] * 1000) / 1000), place, `${why} ${time}`);
        }
    }
}
{
    const follow = {track: 'track_0123456789ab.json', since: 2, across: 0, down: 0, size: 1.35}, layer = Layers.fullLayer({id: 'a', kind: 'blur', start: 1, duration: 9, follow});
    Layers.tracks.set(follow.track, {kind: 'face', rate: 10, shape: 1, x: Array(50).fill(50), y: Array(50).fill(50), size: Array(50).fill(40), turn: Array(50).fill(0), cuts: [], unsure: [[1, 2]]});
    assert.deepEqual(Layers.unsureAt(layer), [[1, 2], [3, 4], [7, 10]], 'Before the track begins and after it ends the place is only held');
    assert.ok(Math.abs(Layers.layerBlur(layer, 1000) - layer.blur / 100 * 1000 * Math.max(.05, .4 * 1.35 * .22)) < 1e-6, 'A large face gets a stronger blur');
}
console.log('Layer examples passed.');
