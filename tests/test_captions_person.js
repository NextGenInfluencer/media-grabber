// Words behind the person (static/captions_person.js), and which file the player shows for a clip then.
const assert = require('assert');
const Person = globalThis.CaptionPerson = require('../static/captions_person.js');

const rowStyle = (style, kind) => ({...style, ...style.rows?.[kind]}), styleOf = (style, cue) => ({...style, ...cue?.style_override});
assert.deepEqual(Person.rowsBehind({track_mode: 'both', romanize: true, behind: true, rows: {translation: {behind: false}}}, rowStyle), ['original', 'romanized']);
assert.deepEqual(Person.rowsBehind({rows: {translation: {behind: true}}}, rowStyle), [], 'a row that is not shown does not count');
assert.deepEqual(Person.rowsBehind({track_mode: 'translation', rows: {translation: {behind: true}}}, rowStyle), ['translation']);

const used = project => Person.used(project, styleOf, rowStyle), cue = {start: 0, end: 1};
assert.equal(used(null), false);
assert.equal(used({style: {}, cues: [cue], layers: [{behind: false}, {behind: true, hidden: true}]}), false);
assert.equal(used({style: {}, cues: [], layers: [{behind: true}]}), true);
assert.equal(used({style: {behind: true}, cues: []}), false, 'without lines nothing has to be cut out');
assert.equal(used({style: {behind: true}, cues: [cue]}), true);
assert.equal(used({style: {}, cues: [cue, {...cue, style_override: {behind: true}}]}), true);

const entry = {kind: 'video', people: 'some', begin: 2, length: 5, view: 'personview_a.mp4'}, project = {person: {'a.mp4': entry, 'b.mp4': {...entry, people: 'nobody'}}};
assert.equal(Person.viewOf(project, 'a.mp4', 3), entry);
assert.equal(Person.viewOf(project, 'a.mp4', 1), null, 'the clip begins before what was cut out');
assert.equal(Person.viewOf(project, 'b.mp4', 3), null);
assert.equal(Person.viewOf({}, 'a.mp4', 3), null);
assert.equal(Person.viewOf({person: {'a.png': {...entry, kind: 'image'}}}, 'a.png', 0).kind, 'image');
console.log('Words behind the person: checks passed.');
