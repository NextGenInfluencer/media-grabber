'use strict';
/* The sums of the player that shows the clips of the main video, and the player itself on a stand-in page. */
const assert = require('node:assert/strict');
const Player = require('../static/captions_player.js');
const near = (one, other, by = 1e-3) => assert.ok(Math.abs(one - other) <= by, `${one} is not ${other}`);

const studio = {
    assets: {audio: {file: 'original.mp4', kind: 'video', has_audio: true, view: 'preview.mp4'}, background: {file: 'original.mp4', kind: 'video', has_audio: true, view: 'preview.mp4', length: 60},
             clip_a: {file: 'a.mp4', kind: 'video', has_audio: true, length: 8}, clip_p: {file: 'p.png', kind: 'image'}},
    settings: {loop: false, rest: 'color', volume: 1, background_volume: 1, x: 50, y: 50, fit: 'fill', shape: 'portrait', color: '#141526', sequence_transition: 'none'},
    tracks: [{kind: 'background', clips: [{asset: 'background', start: 0, duration: 10, source_offset: 0, linked: true}, {asset: 'clip_a', start: 10, duration: 4, source_offset: 2, speed: 2, volume: 0.5},
                                          {asset: 'clip_p', start: 14, duration: 2}, {asset: 'background', start: 16, duration: 5, source_offset: 30, linked: true}]},
             {kind: 'audio', clips: [{asset: 'audio', start: 0, duration: 10, source_offset: 0}, {asset: 'audio', start: 16, duration: 5, source_offset: 30}, {asset: 'music', start: 0, duration: 21}]}],
};
const project = {studio, duration: 21, live: true};

// What plays when
const plan = Player.arrange(project);
assert.deepEqual(plan.clips.map(clip => [clip.file, clip.start, clip.second, clip.speed]), [['preview.mp4', 0, 0, 1], ['a.mp4', 10, 2, 2], ['p.png', 14, 0, 1], ['preview.mp4', 16, 30, 1]]);
assert.equal(plan.sound.length, 2, 'Music is not part of the main sound');
assert.equal(plan.repeats, false, 'Clips that carry their sound do not start again');
assert.equal(Player.arrange({...project, studio: {...studio, assets: {...studio.assets, audio: {...studio.assets.audio, has_audio: false}}}}).sound.length, 0);
assert.deepEqual([0, 9.99, 10, 20.9, 21, 30].map(time => Player.indexAt(plan.clips, time)), [0, 0, 1, 3, -1, -1]);
assert.equal(Player.indexAt(plan.sound, 12), -1, 'It is silent under a clip in between');
assert.equal(Player.secondAt(plan.clips[1], 11), 4);
near(Player.secondAt({...plan.clips[1], speed: 4}, 13), 7.95);              // it stands still on its last picture
near(Player.secondAt({...plan.clips[1], speed: 4}, 13, true), 6);            // or it starts again
near(Player.roundabout(7.9, 8), -0.1); near(Player.roundabout(-7.9, 8), 0.1); near(Player.roundabout(0.2, 8), 0.2);

// Changes from clip to clip
assert.equal(Player.overlap(plan.clips, {sequence_transition: 'none'}), 0);
near(Player.overlap(plan.clips, {sequence_transition: 'fade', sequence_transition_duration: 2}), 0.8);  // at most 40% of the shortest clip
assert.equal(Player.change('fade', 0.25).come.opacity, 0.25);
assert.equal(Player.change('wipeleft', 0.25).come.clip, 'inset(0 0 0 75%)');
assert.equal(Player.change('wiperight', 0.25).come.clip, 'inset(0 75% 0 0)');
assert.deepEqual([Player.change('slideleft', 0.25).gone.transform, Player.change('slideleft', 0.25).come.transform], ['translateX(-25%)', 'translateX(75%)']);
assert.deepEqual([Player.change('slideright', 0.25).gone.transform, Player.change('slideright', 0.25).come.transform], ['translateX(25%)', 'translateX(-75%)']);
const circle = Player.change('circlecrop', 0.25, 300, 400);
assert.deepEqual([circle.gone.clip, circle.come.opacity, circle.cover], ['circle(31.3px at center)', 0, '#000']);
assert.equal(Player.change('circlecrop', 0.75, 300, 400).gone.opacity, 0);
assert.deepEqual([Player.dip(0.5, 0.25, 3), Player.dip(0.5, 2, 2), Player.dip(0.5, 3, 0.1), Player.dip(0, 0, 0)], [0.5, 1, 0.2, 1]);

// Colours: what a matrix makes of a colour
const through = (matrix, colour) => { const m = matrix.split(' ').map(Number); return [0, 1, 2].map(row => m[row * 5] * colour[0] + m[row * 5 + 1] * colour[1] + m[row * 5 + 2] * colour[2] + m[row * 5 + 4]); };
assert.equal(Player.tone({}), '');
assert.equal(Player.shading({}), '');
through(Player.tone({saturation: 0}), [1, 0, 0]).forEach(part => near(part, 0.2126));
through(Player.tone({contrast: 2}), [0.5, 0.5, 0.5]).forEach(part => near(part, 1 - 111.5 / 219));
through(Player.shading({dim: 0.5}), [1, 1, 1]).forEach(part => near(part, 0.5));
near(through(Player.shading({dim: 0.5}), [1, 0, 0])[0], 0.5 * 0.2126 + 0.5 ** 4 * (1 - 0.2126));   // the colour goes faster than the light
through(Player.shading({opacity: 1, overlay: '#3366cc'}), [0.9, 0.1, 0.4]).forEach((part, index) => near(part, [0.2, 0.4, 0.8][index]));

// Loudness
const loud = {volume: 0.8, fade_in: 2, fade_out: 4};
[[1, 0.4], [5, 0.8], [19, 0.4], [21, 0]].forEach(([time, value]) => near(Player.mainLoudness(loud, time, 0, 21), value));
assert.equal(Player.clipLoudness(plan.clips[0], studio.settings, 1), 0, 'Your own video sounds once, as the main sound');
assert.equal(Player.clipLoudness(plan.clips[1], studio.settings, 11), 0.5);
near(Player.clipLoudness(plan.clips[1], {...studio.settings, ducking: true}, 11), 0.15);
assert.equal(Player.clipLoudness({...plan.clips[1], muted: true}, studio.settings, 11), 0);
assert.equal(Player.musicUnder(0.05), 1);
assert.ok(Player.musicUnder(0.5) < 0.2 && Player.musicUnder(1) >= 0.1);

// The player on a stand-in page. Media elements here play as fast as the test's clock says.
let clock = 0;
class Node {
    constructor(tag) { Object.assign(this, {tagName: tag.toUpperCase(), children: [], style: {}, attrs: {}, listeners: {}, hidden: false, clientWidth: 270, clientHeight: 480, complete: true}); this.resetMedia(); }
    resetMedia() { Object.assign(this, {paused: true, at: 0, since: 0, speed: 1, seeking: false, readyState: 4, duration: 60, volume: 1, muted: false, ended: false}); }
    get currentTime() { return this.paused ? this.at : this.at + (clock - this.since) / 1000 * this.speed; }
    set currentTime(value) { this.at = value; this.since = clock; }
    get playbackRate() { return this.speed; }
    set playbackRate(value) { this.at = this.currentTime; this.since = clock; this.speed = value; }
    play() { if (this.paused) { this.since = clock; this.paused = false; } return Promise.resolve(); }
    pause() { this.at = this.currentTime; this.paused = true; }
    load() {}
    prepend(...nodes) { this.append(...nodes); this.children.unshift(...this.children.splice(-nodes.length)); }
    getContext() { return {drawImage: picture => { this.shows = picture; }}; }
    append(...nodes) { this.children.push(...nodes); for (const node of nodes) node.parent = this; }
    remove() { if (this.parent) this.parent.children = this.parent.children.filter(node => node !== this); }
    get firstChild() { return this.children[0]; }
    set innerHTML(value) { this.children = [...value.matchAll(/id="(\w+)"/g)].map(([, id]) => Object.assign(new Node('filter'), {id, children: [new Node('feColorMatrix')]})); }
    setAttribute(name, value) { this.attrs[name] = value; }
    getAttribute(name) { return this.attrs[name] ?? null; }
    removeAttribute(name) { delete this.attrs[name]; }
    set src(value) { this.attrs.src = value; this.resetMedia(); }
    get src() { return this.attrs.src; }
    addEventListener(type, listener) { this.listeners[type] = listener; }
}
const made = [];
globalThis.document = {hidden: false, createElement: tag => { const node = new Node(tag); made.push(node); return node; }, createElementNS: (space, tag) => new Node(tag)};
globalThis.window = {};
Object.defineProperty(globalThis, 'performance', {value: {now: () => clock}, configurable: true});
globalThis.setInterval = () => 0;
const element = new Node('video'), holder = new Node('div'), heard = [];
let settings = {...studio.settings};
const player = Player.mount(element, {holder, url: name => '/media/' + name, settings: () => settings});
for (const type of ['play', 'pause', 'ended', 'seeking', 'seeked']) player.addEventListener(type, event => heard.push(event.type));
player.onplay = () => heard.push('onplay');
const run = seconds => { for (let step = 0; step < seconds * 60; step++) { clock += 1000 / 60; player.tick(); } };
const seen = () => made.filter(node => ['VIDEO', 'IMG'].includes(node.tagName) && !node.hidden && node.style.zIndex !== '-1');
const sounding = () => made.filter(node => node.tagName === 'AUDIO' && !node.paused && !node.muted);

// A project that was not changed is one file, and the page's own element plays it.
player.show({live: undefined}, '/media/preview.mp4');
player.currentTime = 7;
assert.deepEqual([element.src, element.currentTime, player.live, player.paused], ['/media/preview.mp4', 7, false, true]);
player.play();
assert.equal(element.paused, false);
element.listeners.play();
assert.deepEqual(heard.splice(0), ['onplay', 'play']);
player.pause();

// What was playing goes on when the first change turns the file into clips.
player.play();
player.show(project, null);
assert.equal(player.paused, false);
player.pause();
player.show({live: undefined}, '/media/preview.mp4');
player.currentTime = 7;

// After a change the clips play themselves, from where the red line is.
player.show(project, null);
player.tick();
assert.deepEqual([player.live, player.currentTime, player.duration, element.hidden, element.src, holder.hidden], [true, 7, 21, true, undefined, false]);
assert.deepEqual(seen().map(node => [node.src, node.currentTime]), [['/media/preview.mp4', 7]]);
player.play();
run(2.9);
near(player.currentTime, 9.9, 0.05);
assert.deepEqual(sounding().map(node => node.src), ['/media/preview.mp4']);
run(0.5);
assert.deepEqual(seen().map(node => node.src), ['/media/a.mp4']);
near(seen()[0].currentTime, 2 + (player.currentTime - 10) * 2, 0.06);
assert.equal(seen()[0].volume, 0.5, 'A clip that is not your own video sounds itself');
assert.equal(sounding().length, 0, 'The main sound rests under it');
run(4);
assert.deepEqual(seen().map(node => node.tagName), ['IMG']);
// The next piece of your own video runs up unheard, and is in step at the cut.
run(2);
near(player.currentTime, 16.4, 0.1);
assert.equal(sounding().length, 1);
near(sounding()[0].currentTime, 30 + player.currentTime - 16, 0.02);
near(seen()[0].currentTime, 30 + player.currentTime - 16, 0.06);
run(6);
assert.deepEqual([player.paused, player.currentTime], [true, 21]);
assert.ok(heard.includes('ended'));
assert.equal(made.filter(node => ['VIDEO', 'AUDIO'].includes(node.tagName) && !node.paused).length, 0, 'Nothing goes on after the end');

// Playing again starts from the beginning; the time never runs backwards, whatever an element says.
player.play();
player.tick();
let before = player.currentTime;
assert.ok(before < 0.1);
for (let step = 0; step < 30; step++) { clock += 16; sounding().forEach(node => { node.currentTime -= 0.012; }); player.tick(); assert.ok(player.currentTime >= before); before = player.currentTime; }
player.pause();

// While a sound is still loading the time waits for it, but not for ever.
player.currentTime = 2;
player.tick();
made.filter(node => node.tagName === 'AUDIO').forEach(node => { node.readyState = 1; });
player.play(); run(1);
assert.equal(player.currentTime, 2);
run(3);
assert.ok(player.currentTime > 3);
made.forEach(node => { node.readyState = 4; });
player.pause();

// The main sound can come from another file, the one with its effects, at the same second.
player.soundFile = 'soundfx.m4a';
player.currentTime = 3; player.play(); run(0.5);
assert.deepEqual(sounding().map(node => node.src), ['/media/soundfx.m4a']);
near(sounding()[0].currentTime, player.currentTime, 0.02);
player.soundFile = null; run(0.2);
assert.deepEqual(sounding().map(node => node.src), ['/media/preview.mp4']);
player.pause();

// While an end is dragged, the picture at that end shows.
player.look({kind: 'video', file: 'a.mp4', second: 6.5});
player.tick();
assert.deepEqual(seen().map(node => [node.src, node.currentTime]), [['/media/a.mp4', 6.5]]);
player.look(null);
player.currentTime = 1; player.tick();
assert.deepEqual(seen().map(node => node.src), ['/media/preview.mp4']);
settings = {...settings, brightness: 0.1, contrast: 1, saturation: 1, dim: 0.5, transition_in: 2};
player.tick();
const [, effects, shade, curtain] = holder.children;
assert.equal(effects.children[0].style.filter, 'url("#clipTone")');
assert.equal(shade.style.backdropFilter, 'url("#clipShading")');
assert.equal(curtain.style.opacity, '0.5');

// Going back to a version that is one finished file puts the page's own element to work again.
player.show({live: undefined}, '/media/old.mp4');
assert.deepEqual([player.live, element.src, element.hidden, holder.hidden], [false, '/media/old.mp4', false, true]);
player.show(project, null);
player.tick();

// A clip shows its better copy as long as that copy holds everything the clip shows. The export has the same examples.
for (const {why, clip, asset, better, again, shown} of require('./fixtures/better_copy_examples.json')) {
    assert.equal(Boolean(Player.betterCopy({...clip, better}, asset, again)), shown, why);
}
{
    const better = {file: 'better_a.mp4', begin: 1.5, length: 4}, clip = {asset: 'background', start: 0, duration: 2, source_offset: 2, speed: 1, better};
    const studio = {assets: {background: {file: 'a.mov', view: 'a.mp4', kind: 'video', length: 9}}, settings: {}, tracks: [{kind: 'background', clips: [clip, {...clip, start: 2, source_offset: 6}]}]};
    assert.deepEqual(Player.arrange({studio, duration: 4}).clips.map(({file, second, length}) => [file, second, length]), [['better_a.mp4', .5, 4], ['a.mp4', 6, 9]]);
}

// The last picture of the finished file stays until the first clip has one, so that the stage is never empty (choosing a sound effect is a first change too).
{
    const file = new Node('video'), stage = new Node('div'), other = Player.mount(file, {holder: stage, url: name => '/media/' + name, settings: () => settings});
    other.show({live: undefined}, '/media/preview.mp4');
    Object.assign(file, {videoWidth: 270, videoHeight: 480});
    const before = made.length;
    other.show(project, null);
    const still = made.slice(before).find(node => node.tagName === 'CANVAS');
    assert.deepEqual([still.shows, still.width, still.style.zIndex], [file, 270, '-2']);
    other.tick();
    const clip = made.slice(before).find(node => node.tagName === 'VIDEO' && !node.hidden);
    assert.equal(still.parent.children.includes(still), false, 'the clip is there at once');
    other.show({live: undefined}, '/media/preview.mp4');
    file.videoWidth = 270;
    const again = made.length, play = Object.getOwnPropertyDescriptor(Node.prototype, 'src').set;
    other.show(project, null);
    const second = made.slice(again).find(node => node.tagName === 'CANVAS');
    Object.defineProperty(Node.prototype, 'src', {configurable: true, get() { return this.attrs.src; }, set(value) { play.call(this, value); this.readyState = 0; }});
    other.tick();
    assert.ok(second.parent.children.includes(second), 'the clip has no picture yet');
    for (const node of made.slice(again)) node.readyState = 4;
    other.tick();
    assert.equal(second.parent.children.includes(second), false);
    Object.defineProperty(Node.prototype, 'src', {configurable: true, get() { return this.attrs.src; }, set: play});
    assert.ok(clip);
    other.empty();
}

// Leaving the project lets go of every file.
player.empty();
assert.deepEqual([player.live, element.hidden, holder.hidden, made.filter(node => node.tagName !== 'IMG' && node.src).length], [false, false, true, 0]);
console.log('Main video player checks passed.');
