// How the Library piles up posts of one creator that were saved together (static/library.js).
const assert = require('node:assert/strict');
require('../static/i18n.js');
const {toTiles, toCards} = require('../static/library.js');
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
console.log('Library stack checks passed.');
