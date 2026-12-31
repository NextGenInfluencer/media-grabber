// How the Library piles up posts of one creator that were saved together (static/library.js).
const assert = require('node:assert/strict');
require('../static/i18n.js');
const {toTiles, toCards, toCreators, findCreators, pressed, pickTile} = require('../static/library.js');
const HOUR = 3600, NOW = 1_800_000_000;
let made = 0;
const file = (uploader, hoursAgo, extra = {}) => ({name: `${++made}.jpg`, category: 'download', place: 'Instagram', type: 'image', uploader, added: NOW - hoursAgo * HOUR, ...extra});
const cardsOf = files => toCards(toTiles([...files].sort((a, b) => b.added - a.added)));
const outline = files => cardsOf(files).map(card => (card.tiles ? `${card.creator} x${card.tiles.length}` : card[0].uploader || card[0].place));
const many = (count, uploader, hoursAgo, extra) => Array.from({length: count}, (_, index) => file(uploader, hoursAgo + index / 100, extra));

// A profile becomes one card, and a download made in between stays visible beside it.
assert.deepEqual(outline([...many(200, 'ana', 1), file('ben', 1.5)]), ['ana x200', 'ben']);
// Up to three posts stay as they are, each in its own place in time.
assert.deepEqual(outline([file('ana', 1), file('ben', 2), file('ana', 3), file('ana', 4)]), ['ana', 'ben', 'ana', 'ana']);
assert.deepEqual(outline(many(4, 'ana', 1)), ['ana x4']);
// Posts from another day are another card, or stay single when they are few.
assert.deepEqual(outline([...many(5, 'ana', 1), ...many(6, 'ana', 48), file('ana', 96)]), ['ana x5', 'ana x6', 'ana']);
// The same name on another site is somebody else.
assert.deepEqual(outline([...many(3, 'ana', 1), ...many(3, 'ana', 1, {place: 'TikTok'})]), Array(6).fill('ana'));
// The slides of a carousel are one post.
assert.deepEqual(outline(many(9, 'ana', 1, {group: 'ana/Carousels/one'})), ['ana']);
assert.deepEqual(outline([...many(9, 'ana', 1, {group: 'ana/Carousels/one'}), ...many(3, 'ana', 1)]), ['ana x4']);
// Exports, music and files of nobody in particular are never piled up.
assert.deepEqual(outline(many(5, null, 1, {category: 'export', place: 'Media Tools'})), Array(5).fill('Media Tools'));
assert.deepEqual(outline(many(5, 'mix', 1, {type: 'audio'})), Array(5).fill('mix'));
assert.deepEqual(outline(many(5, null, 1)), Array(5).fill('Instagram'));
// Nothing is lost.
const all = [...many(120, 'ana', 1), ...many(2, 'ben', 1), ...many(7, 'cem', 30)];
assert.equal(cardsOf(all).flatMap(card => card.tiles || [card]).flat().length, all.length);
// Everything of one person is one card on the Creators tab, whatever day it was saved.
const saved = new Map([['1', {handle: 'ana.moves', note: 'Dance covers'}]]);
const persons = toCreators([file('ben', 1), file('ana', 2, {creator_id: '1'}), file('ana', 400, {creator_id: '1'}), file('ana', 3, {place: 'TikTok'}), file(null, 1), file('x', 1, {category: 'export'})], saved);
assert.deepEqual(persons.map(one => [one.name, one.place, one.items.length]), [['ben', 'Instagram', 1], ['ana', 'Instagram', 2], ['ana', 'TikTok', 1]]);
const names = (...how) => findCreators(persons, ...how).map(one => `${one.name} ${one.place}`);
assert.deepEqual(names('dance ANA'), ['ana Instagram']);
assert.deepEqual(names('@ana.moves'), ['ana Instagram']);
assert.deepEqual(names('', 'posts')[0], 'ana Instagram');
assert.deepEqual(names('', 'name'), ['ana Instagram', 'ana TikTok', 'ben Instagram']);
// Picking: a click takes a whole tile, again gives it back, and Shift takes everything in between.
const groups = [['a'], ['b', 'c', 'd'], ['e'], ['f']].map(tile => tile.map(full_path => ({full_path}))), picked = new Map();
const picks = () => [...picked.keys()].join('');
pickTile(groups, 1, picked);
assert.equal(picks(), 'bcd');
picked.delete('c');
assert.deepEqual(groups.map(tile => pressed(tile, picked)), ['false', 'mixed', 'false', 'false']);
pickTile(groups, 1, picked);
assert.equal(pressed(groups[1], picked), 'true');
pickTile(groups, 1, picked);
assert.equal(picks(), '');
pickTile(groups, 3, picked);
pickTile(groups, 1, picked, 'f', true);
assert.equal(picks().split('').sort().join(''), 'bcdef');
pickTile(groups, 0, picked, 'gone', true);
assert.equal(picks().length, 6);
console.log('Library stack checks passed.');
