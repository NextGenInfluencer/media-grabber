'use strict';
/* Following a face with the main video: where the crop goes on the page. The export does the same sums (crop_follow.py, tests/test_crop_follow.py). */
const assert = require('node:assert/strict');
const Crop = globalThis.CaptionCrop = require('../static/captions_crop.js');
const Player = require('../static/captions_player.js');
const near = (one, other, by = 1e-3) => assert.ok(Math.abs(one - other) <= by, `${one} is not ${other}`);

assert.equal(Crop.parse(''), null);
assert.equal(Crop.parse('{'), null);
assert.deepEqual(Crop.parse('{"who":"left"}'), {who: 'left', points: {}});
assert.equal(Crop.active({fit: 'blur', follow: '{"who":"left"}'}), null, 'A picture that is shown whole follows nobody');

// The middle on each picture, and the crop round it
const crop = {rate: 30, first: 30, width: 1920, height: 1080, found: true, tracks: [[[0.1, 0.5, 0.6], [0.5, 0.5, 0.5]], [[0.7, 0.7, 0.7], [0.5, 0.5, 0.5]]]};
assert.deepEqual([0, 1, 31 / 30, 1.05, 32 / 30, 9].map(second => Crop.middle(crop, second)[0]), [0.1, 0.1, 0.5, 0.5, 0.6, 0.6]);
assert.equal(Crop.middle(crop, 1, 1)[0], 0.7);
Crop.part([0.5, 0.5], [1920, 1080], [1080, 1920]).forEach((value, at) => near(value, [656.25, 0, 607.5, 1080][at]));
near(Crop.part([0.05, 0.5], [1920, 1080], [1080, 1920])[0], 0);       // never past the edge of the picture
near(Crop.part([0.99, 0.5], [1920, 1080], [1080, 1920])[0], 1312.5);
near(Crop.part([0.5, 0.8], [1080, 1920], [1080, 1080])[1], 840);       // a tall clip goes up and down
assert.equal(Crop.position([0.5, 0.2], [1920, 1080], [1080, 1920]), '50% 50%');
assert.equal(Crop.position([0.05, 0.5], [1920, 1080], [1080, 1920]), '0% 50%');
assert.equal(Crop.position([0.65, 0.5], [1920, 1080], [1080, 1920]), '71.94% 50%');
assert.deepEqual([1920, 1080, 480].map(Crop.halves), [[960, 960, 8], [540, 540, 4], [240, 240, 4]]);

// What was clicked, when the picture is shown whole
const middle = {x: 50, y: 50};
Crop.spotOf([0.5, 0.5], [1920, 1080], [270, 480], middle).forEach(value => near(value, 0.5));
Crop.spotOf([0.25, 0.5 + 0.25 * 151.875 / 480], [1920, 1080], [270, 480], middle).forEach((value, at) => near(value, [0.25, 0.75][at]));
assert.equal(Crop.spotOf([0.5, 0.1], [1920, 1080], [270, 480], middle), null, 'Beside the picture nothing can be clicked');
const assets = {a: {file: 'turned.mp4', made_of: {kind: 'reverse', file: 'mine.mp4', begin: 2, length: 4}}, b: {file: 'still.png', made_of: {kind: 'freeze', file: 'turned.mp4', begin: 1}}, c: {file: 'mine.mp4'}};
assert.deepEqual(Crop.origin(assets, 'mine.mp4', 3), ['mine.mp4', 3]);
assert.deepEqual(Crop.origin(assets, 'turned.mp4', 1), ['mine.mp4', 5]);
assert.deepEqual(Crop.origin(assets, 'still.png', 0), ['mine.mp4', 5]);

// Two people are drawn from their own parts of the picture, with a line between them
{
    const drawn = [], canvas = {width: 270, height: 480, getContext: () => ({drawImage: (source, ...numbers) => drawn.push(numbers.map(Math.round)), fillRect: (...numbers) => drawn.push(numbers), clearRect() {}})};
    Crop.stack(canvas, {}, [1920, 1080], crop, 31 / 30, [1080, 1920], '#23232a');
    assert.deepEqual(drawn, [[353, 0, 1215, 1080, 0, 0, 270, 240], [705, 0, 1215, 1080, 0, 240, 270, 240], [0, 239, 270, 2]]);
    drawn.length = 0;
    Crop.stack(canvas, {}, [1920, 1080], null, 0, [1080, 1920], '');  // nobody known yet: a third from each side
    assert.deepEqual(drawn, [[33, 0, 1215, 1080, 0, 0, 270, 240], [673, 0, 1215, 1080, 0, 240, 270, 240]]);
}

// The player knows whose pictures a clip shows, also when it plays a better copy
{
    const better = {file: 'better_a.mp4', begin: 1.5, length: 4}, clip = {asset: 'background', start: 0, duration: 2, source_offset: 2, speed: 1, better};
    const studio = {assets: {background: {file: 'a.mov', view: 'a.mp4', kind: 'video', length: 9}}, settings: {}, tracks: [{kind: 'background', clips: [clip, {...clip, start: 2, source_offset: 6}]}]};
    assert.deepEqual(Player.arrange({studio, duration: 4}).clips.map(({film, second}) => [film.file, film.begin + second]), [['a.mov', 2], ['a.mov', 6]]);
}
console.log('Following a face with the crop: checks passed.');
