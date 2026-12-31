// The crop box of Media Tools: dragging, turning and mirroring it (static/media_frame.js).
const assert = require('node:assert/strict');
const { middle, turned, mirrored, dragged, fitted } = require('../static/media_frame.js');
const near = (box, wanted) => Object.keys(wanted).forEach(side => assert.ok(Math.abs(box[side] - wanted[side]) < 1e-9, `${side}: ${JSON.stringify(box)}`));
const box = { x: 0.1, y: 0.2, w: 0.3, h: 0.4 };

near(middle(null), { x: 0, y: 0, w: 1, h: 1 });
near(middle(0.5), { x: 0.25, y: 0, w: 0.5, h: 1 });
near(middle(2), { x: 0, y: 0.25, w: 1, h: 0.5 });

// Four turns, a turn there and back, and two mirrors change nothing.
near([1, 2, 3, 4].reduce(one => turned(one, true), box), box);
near(turned(turned(box, true), false), box);
near(mirrored(mirrored(box)), box);
near(turned(box, true), { x: 0.4, y: 0.1, w: 0.4, h: 0.3 });

// The box stays in the picture and keeps its size when it is moved.
near(dragged(box, 'move', 5, -5, null), { x: 0.7, y: 0, w: 0.3, h: 0.4 });
near(dragged(box, 'se', 0.1, 0.1, null), { x: 0.1, y: 0.2, w: 0.4, h: 0.5 });
near(dragged(box, 'n', 0.3, -0.1, null), { x: 0.1, y: 0.1, w: 0.3, h: 0.5 });
near(dragged(box, 'e', -9, 0, null), { x: 0.1, y: 0.2, w: 0.05, h: 0.4 });

// With a fixed shape, every corner keeps the shape, the corner across, and the picture's edges.
for (const lock of [0.3, 1, 2.5]) {
  const start = { x: 0.3, y: 0.3, w: 0.2 * Math.min(1, lock), h: 0.2 * Math.min(1, lock) / lock };
  for (const grip of ['nw', 'ne', 'sw', 'se']) for (const [dx, dy] of [[-2, -2], [2, 2], [0.05, -0.02], [-0.03, 0.04], [2, -2]]) {
    const now = dragged(start, grip, dx, dy, lock);
    assert.ok(Math.abs(now.w / now.h - lock) < 1e-9, 'shape');
    assert.ok(now.x > -1e-9 && now.y > -1e-9 && now.x + now.w < 1 + 1e-9 && now.y + now.h < 1 + 1e-9 && now.w > 0.049 && now.h > 0.049, JSON.stringify([lock, grip, dx, dy, now]));
    if (grip.includes('e')) near(now, { x: start.x }); else near({ side: now.x + now.w }, { side: start.x + start.w });
    if (grip.includes('s')) near(now, { y: start.y }); else near({ side: now.y + now.h }, { side: start.y + start.h });
  }
}

near(fitted(1920, 1080, 960, 1000), { left: 0, top: 230, width: 960, height: 540 });
near(fitted(100, 50, 960, 1000, 1), { left: 430, top: 475, width: 100, height: 50 });
console.log('Crop box checks passed.');
