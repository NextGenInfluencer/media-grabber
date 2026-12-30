// Undo and Redo pressed while a change is still going into the video (static/captions_undo.js).
const assert = require('node:assert/strict');
const {presses} = require('../static/captions_undo.js');

/** A project where taking back a "video" step starts a change of its own, as in the app. */
function studio(steps) {
    const made = {state: '', said: 0, taken: [], timers: []};
    const queue = presses({
        blocked: () => made.state,
        step: redo => {
            if (redo) {made.taken.push('redo');return;}
            const kind = steps.pop();
            if (!kind) return;
            made.taken.push(kind);
            if (kind === 'video') made.state = 'change';
        },
        late: () => {made.said++;},
        wait: work => {made.timers.push(work);return made.timers.length;},
        stop: () => {made.timers = [];}
    });
    const done = () => {made.state = '';queue.run();};
    const later = () => {const now = made.timers;made.timers = [];now.forEach(work => work());};
    return {made, queue, done, later};
}

// Nothing in the way: at once.
let {made, queue, done, later} = studio(['words', 'words']);
queue.press(false);
assert.deepEqual(made.taken, ['words']);

// Split, then Ctrl+Z at once: it waits for the split, and is not lost.
({made, queue, done} = studio(['words', 'video']));
made.state = 'change';
queue.press(false);
assert.deepEqual(made.taken, []);
done();
assert.deepEqual(made.taken, ['video']);
done();
assert.deepEqual(made.taken, ['video'], 'one press takes back one step');

// Ten quick presses take back ten steps, one after another, also when each starts a change.
({made, queue, done} = studio(['words', ...Array(9).fill('video')]));
made.state = 'change';
for (let i = 0; i < 10; i++) queue.press(false);
for (let i = 1; i <= 9; i++) {done();assert.equal(made.taken.length, i);assert.equal(queue.count(), 10 - i);}
done();
assert.deepEqual(made.taken, [...Array(9).fill('video'), 'words']);
assert.equal(queue.count(), 0);

// Undo and Redo keep their order, also when one is pressed just after the change is in.
({made, queue, done} = studio(['words', 'video']));
made.state = 'change';
queue.press(false);queue.press(true);
done();done();
assert.deepEqual(made.taken, ['video', 'redo']);

// A long job: the press is dropped and the app says so. A short one is waited for.
({made, queue, done, later} = studio(['words']));
made.state = 'job';
queue.press(false);later();
assert.deepEqual([made.said, queue.count()], [1, 0]);
done();
assert.deepEqual(made.taken, []);
made.state = 'job';
queue.press(false);done();
assert.deepEqual([made.taken, made.said], [['words'], 1]);

// A change that takes long is waited for. When it turns into a job (new files are copied), the same rule holds.
({made, queue, done, later} = studio(['words']));
made.state = 'change';
queue.press(false);later();later();
assert.deepEqual([made.said, queue.count()], [0, 1]);
made.state = 'job';later();
assert.deepEqual([made.said, queue.count()], [1, 0]);

// An edit, another project or a failure in between: the presses are forgotten.
({made, queue, done} = studio(['words']));
made.state = 'change';
queue.press(false);queue.clear();done();
assert.deepEqual(made.taken, []);
console.log('Undo checks passed.');
