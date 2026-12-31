/* The picture on the stage of Media Tools: turn and mirror it, and choose what a crop keeps by dragging a box.
 * A box is { x, y, w, h } in shares (0 to 1) of the picture as it is shown, so after turning and mirroring. */
(root => {
  'use strict';

  const LEAST = 0.05;     // the smallest side of the box, as a share of the picture
  const clamp = (value, low, high) => Math.min(high, Math.max(low, value));

  /** The largest box of a shape in the middle. ``lock`` is its width in shares divided by its height in shares, or null for all of it. */
  function middle(lock) {
    if (!lock) return { x: 0, y: 0, w: 1, h: 1 };
    const w = Math.min(1, lock), h = Math.min(1, 1 / lock);
    return { x: (1 - w) / 2, y: (1 - h) / 2, w, h };
  }
  const turned = ({ x, y, w, h }, right) => (right ? { x: 1 - y - h, y: x, w: h, h: w } : { x: y, y: 1 - x - w, w: h, h: w });
  const mirrored = box => ({ ...box, x: 1 - box.x - box.w });

  /** The box after a drag by (dx, dy). ``grip`` is 'move', or the sides that are pulled, such as 'n' or 'se'. */
  function dragged({ x, y, w, h }, grip, dx, dy, lock) {
    if (grip === 'move') return { x: clamp(x + dx, 0, 1 - w), y: clamp(y + dy, 0, 1 - h), w, h };
    let left = x, top = y, right = x + w, bottom = y + h;
    if (grip.includes('w')) left = clamp(left + dx, 0, right - LEAST);
    if (grip.includes('e')) right = clamp(right + dx, left + LEAST, 1);
    if (grip.includes('n')) top = clamp(top + dy, 0, bottom - LEAST);
    if (grip.includes('s')) bottom = clamp(bottom + dy, top + LEAST, 1);
    if (!lock) return { x: left, y: top, w: right - left, h: bottom - top };
    // The corner across stays where it is, and the shape stays the same.
    const roomWide = grip.includes('w') ? right : 1 - left, roomHigh = grip.includes('n') ? bottom : 1 - top;
    const least = Math.max(LEAST, LEAST * lock);
    const wide = Math.min(Math.max(right - left, (bottom - top) * lock, least), roomWide, roomHigh * lock), high = wide / lock;
    return { x: grip.includes('w') ? right - wide : left, y: grip.includes('n') ? bottom - high : top, w: wide, h: high };
  }

  /** Where a picture of this size lies in a frame when all of it is seen. */
  function fitted(width, height, frameWidth, frameHeight, most = Infinity) {
    const scale = Math.min(frameWidth / width, frameHeight / height, most);
    return { left: (frameWidth - width * scale) / 2, top: (frameHeight - height * scale) / 2, width: width * scale, height: height * scale };
  }

  if (typeof module !== 'undefined') module.exports = { middle, turned, mirrored, dragged, fitted };
  if (typeof document === 'undefined') return;

  const $ = id => document.getElementById(id);
  const video = $('videoPreview'), image = $('imagePreview'), area = $('cropArea'), boxView = $('cropBox'), badge = $('cropSize');
  const shape = $('convResize'), playButton = $('previewPlay');
  let kind = '', box = null, boxShape = '';     // the box belongs to one value of the Shape choice

  const copies = () => $('convFormat').value === 'copy';     // only cut: the picture stays as it is
  const turn = () => (copies() ? 0 : Number($('convTurn').value));
  const isMirrored = () => !copies() && $('convMirror').value === 'true';
  const frame = () => (kind === 'image' ? $('imageFrame') : $('videoPreviewWrapper'));
  /** The size of the picture as it is shown, or null while nobody knows it. */
  function size() {
    const [width, height] = kind === 'image' ? [image.naturalWidth, image.naturalHeight] : [video.videoWidth, video.videoHeight];
    if (!width || !height) return null;
    return turn() % 180 ? [height, width] : [width, height];
  }
  const cropping = () => Boolean(size()) && !copies() && shape.value.startsWith('crop_') && !$('convAutoCrop').checked
    && !$('converterForm').classList.contains('has-several');
  function lock() {
    const [, wide, high] = shape.value.match(/^crop_(\d+)_(\d+)$/) ?? [];
    const [width, height] = size();
    return wide ? (wide / high) / (width / height) : null;
  }

  /** Where the picture lies in its frame, in pixels. */
  function shown() {
    const holder = frame(), sides = size() ?? [holder.clientWidth, holder.clientHeight];
    const edge = cropping() ? 14 : 0;           // room for the grips
    const place = fitted(...sides, Math.max(1, holder.clientWidth - edge * 2), Math.max(1, holder.clientHeight - edge * 2), kind === 'image' ? 1 : Infinity);
    return { ...place, left: place.left + edge, top: place.top + edge };
  }

  function layout() {
    if (!kind || !frame().clientWidth) return;
    const crop = cropping(), changed = Boolean(turn() || isMirrored() || crop), node = kind === 'image' ? image : video;
    const place = shown();
    if (size() && (changed || kind === 'image')) {
      const [width, height] = turn() % 180 ? [place.height, place.width] : [place.width, place.height];
      Object.assign(node.style, {
        position: 'absolute', width: `${width}px`, height: `${height}px`, maxWidth: 'none', maxHeight: 'none', margin: 0,
        left: `${place.left + (place.width - width) / 2}px`, top: `${place.top + (place.height - height) / 2}px`,
        transform: `${isMirrored() ? 'scaleX(-1) ' : ''}rotate(${turn()}deg)`
      });
    } else {
      node.removeAttribute('style');
    }
    root.toolCaptions?.draw();
    // The player's own buttons would be turned too, and lie under the box.
    const ownButtons = kind === 'video' && changed;
    video.controls = !ownButtons;
    playButton.classList.toggle('hidden', !ownButtons);

    area.classList.toggle('hidden', !crop);
    if (!crop) { $('convBox').value = ''; return; }
    if (area.parentElement !== frame()) frame().append(area);
    if (!box || boxShape !== shape.value) [box, boxShape] = [middle(lock()), shape.value];
    Object.assign(area.style, { left: `${place.left}px`, top: `${place.top}px`, width: `${place.width}px`, height: `${place.height}px` });
    for (const [name, share] of Object.entries({ left: box.x, top: box.y, right: box.x + box.w, bottom: box.y + box.h })) area.style.setProperty(`--${name}`, `${share * 100}%`);
    Object.assign(boxView.style, { left: `${box.x * 100}%`, top: `${box.y * 100}%`, width: `${box.w * 100}%`, height: `${box.h * 100}%` });
    area.classList.toggle('is-locked', Boolean(lock()));
    const [width, height] = size();
    const even = side => Math.floor(side / 2 + 0.1) * 2;       // as the app does it
    badge.textContent = `${even(width * box.w)} × ${even(height * box.h)}`;
    root.toolCaptions?.draw();
    // Untouched, a crop is the middle, which the app works out itself.
    const usual = middle(lock());
    const moved = ['x', 'y', 'w', 'h'].some(side => Math.abs(box[side] - usual[side]) > 0.0005);
    $('convBox').value = moved ? [box.x, box.y, box.w, box.h].map(share => Math.max(0, share).toFixed(5)).join(',') : '';
    $('cropReset').classList.toggle('hidden', !moved);
  }

  function changed() {
    layout();
    $('converterForm').dispatchEvent(new Event('change'));
  }

  function setTurn(degrees, mirror) {
    $('convTurn').value = (degrees + 360) % 360;
    $('convMirror').value = String(mirror);
    $('turnMirror').setAttribute('aria-pressed', String(mirror));
    $('turnReset').classList.toggle('hidden', !(turn() || mirror));
    $('btnResetTrackPoint').click();            // the person who was clicked is somewhere else now
  }
  function rotate(right) {
    const free = shape.value === 'crop_free';
    // In a mirrored picture, turning what is seen to the right turns the picture under it to the left.
    setTurn(turn() + (right === isMirrored() ? -90 : 90), isMirrored());
    box = box && free ? turned(box, right) : null;
    changed();
  }
  $('turnLeft').onclick = () => rotate(false);
  $('turnRight').onclick = () => rotate(true);
  $('turnMirror').onclick = () => {
    setTurn(turn(), !isMirrored());
    box = box && mirrored(box);
    changed();
  };
  $('turnReset').onclick = () => { setTurn(0, false); box = null; changed(); };
  $('cropReset').onclick = () => { box = null; changed(); };

  // ─── Dragging ───
  let drag = null;
  area.addEventListener('pointerdown', event => {
    const grip = event.target.dataset.grip ?? (event.target.closest('#cropBox') ? 'move' : '');
    if (!grip || event.button) return;
    event.preventDefault();
    boxView.focus({ preventScroll: true });
    area.setPointerCapture(event.pointerId);
    drag = { grip, from: box, x: event.clientX, y: event.clientY };
  });
  area.addEventListener('pointermove', event => {
    if (!drag) return;
    const place = area.getBoundingClientRect();
    box = dragged(drag.from, drag.grip, (event.clientX - drag.x) / place.width, (event.clientY - drag.y) / place.height, lock());
    layout();
  });
  const drop = () => { if (drag) { drag = null; changed(); } };
  area.addEventListener('pointerup', drop);
  area.addEventListener('pointercancel', drop);
  boxView.addEventListener('keydown', event => {
    const [dx, dy] = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[event.key] ?? [];
    if (dx === undefined) return;
    event.preventDefault();
    event.stopPropagation();
    // With a fixed shape both sides grow and shrink together.
    const step = 0.01, grow = event.shiftKey, ratio = lock();
    box = grow && ratio ? dragged(box, 'se', (dx + dy) * step, (dx + dy) * step / ratio, ratio) : dragged(box, grow ? 'se' : 'move', dx * step, dy * step, null);
    changed();
  });

  // ─── The player ───
  playButton.onclick = () => (video.paused ? video.play() : video.pause());
  const sayPlay = () => { playButton.textContent = video.paused ? T('Play') : T('Pause'); };
  for (const name of ['play', 'pause', 'emptied']) video.addEventListener(name, sayPlay);
  sayPlay();
  $('trimTrack').addEventListener('click', event => {
    if (event.target.matches('input') || !Number.isFinite(video.duration)) return;
    const place = $('trimTrack').getBoundingClientRect();
    video.currentTime = clamp((event.clientX - place.left) / place.width, 0, 1) * video.duration;
  });
  $('convVolume').addEventListener('input', () => { video.volume = Math.min(1, $('convVolume').value / 100); });

  new ResizeObserver(layout).observe($('videoPreviewWrapper'));
  new ResizeObserver(layout).observe($('imageFrame'));
  video.addEventListener('loadedmetadata', layout);
  image.addEventListener('load', layout);
  for (const id of ['convResize', 'convAutoCrop']) $(id).addEventListener('change', layout);

  /** Where the part that is kept lies in the frame. */
  function kept() {
    const place = shown();
    return cropping() && box ? { left: place.left + box.x * place.width, top: place.top + box.y * place.height, width: box.w * place.width, height: box.h * place.height } : place;
  }

  root.mediaFrame = {
    layout,
    shown,
    kept,
    /** A new file is on the stage: nothing is turned, and the box is in the middle. */
    opened(newKind) {
      kind = newKind;
      box = null;
      setTurn(0, false);
      for (const node of [video, image]) node.removeAttribute('style');
      video.controls = true;
      playButton.classList.add('hidden');
      area.classList.add('hidden');
      $('convBox').value = '';
      layout();
    }
  };
})(globalThis);
