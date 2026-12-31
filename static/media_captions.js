/* Captions in Media Tools: a few ready looks, where they are, and the words to check before the export.
 * The app listens, draws and exports (media_captions.py); this page shows and corrects. */
(root => {
  'use strict';

  const MOST_WORDS = 4, MOST_LETTERS = 20, PAUSE = 0.5;

  /** What is shown at once: a few words of a line. The same rules as `short` in media_captions.py. */
  function short(lines) {
    const shown = [];
    for (const line of lines) {
      const joined = line.text.split(/\s+/).length === 1 && line.words.length > 1 ? '' : ' ';
      const most = joined ? MOST_LETTERS : MOST_LETTERS / 2, groups = [];
      for (const word of line.words) {
        const now = groups.at(-1) ?? [], last = now.at(-1);
        const full = [...now.map(one => one.text), word.text].join(joined).length > most || (joined && now.length >= MOST_WORDS);
        if (last && !full && word.start - last.end <= PAUSE && !(now.length > 1 ? /[.!?…,;:。！？、]$/ : /[.!?…。！？]$/).test(last.text)) now.push(word);
        else groups.push([word]);
      }
      groups.forEach((group, number) => {
        const following = groups[number + 1]?.[0].start ?? line.end, last = group.at(-1).end;
        shown.push({ start: group[0].start, end: Math.max(following - last <= PAUSE ? following : last, Math.min(group[0].start + 0.01, following)),
          text: group.map(word => word.text).join(joined), words: joined && !group.some(word => word.text.includes(' ')) ? group : [] });
      });
    }
    return shown;
  }

  /** How much smaller these rows have to be, so that nothing leaves the picture when a word pops up. The same sum as `shrink` in media_captions.py.
   *  `rows` are [width, width of the longest word], for letters that are `em` high. */
  function shrink(rows, em, look, width, height, animation) {
    const pop = look.word_pop ? animation.word_pop.scale : 1, whole = look.animation === 'bounce' ? animation.bounce.peak_scale : 1;
    const pad = look.word_box ? 2 * animation.word_box.pad_x * em : 0;
    const largest = Math.max(...rows.map(([row, word]) => (row + (word + pad) * pop - word) * whole));
    const edge = 2 * height * ((look.outline ?? 0) + (look.shadow ?? 0)) / 360;
    return Math.min(1, 0.88 * width / Math.max(...rows.map(([row]) => row)), Math.max(0.1, 0.98 * width - edge) / largest);
  }

  /** A line with other words. Corrected words keep their times while their number stays the same. */
  function corrected(line, text) {
    const words = text.trim().split(/\s+/).filter(Boolean);
    if (words.length === line.words.length) return { ...line, text: words.join(' '), words: line.words.map((word, number) => ({ ...word, text: words[number] })) };
    const letters = words.reduce((sum, word) => sum + word.length, 0) || 1, long = line.end - line.start;
    let at = line.start;
    return { ...line, text: words.join(' '), words: words.map(word => ({ text: word, start: at, end: at += long * word.length / letters })) };
  }

  /** What stays on the page of an answer. Its ``lines`` are always what was said, also when a translation comes with them. */
  const taken = answer => ({ original: answer.lines, lines: answer.translated ?? answer.lines, language: answer.language });

  /** Is the clip longer than the part that was listened to? Both are [start, end] in seconds, null for the beginning or the end. */
  const longer = ([from, to], [start, end]) => (from ?? 0) > (start ?? 0) + 0.05 || (to !== null && (end === null || end > to + 0.05));

  if (typeof module !== 'undefined') module.exports = { short, shrink, corrected, taken, longer };
  if (typeof document === 'undefined') return;

  const $ = id => document.getElementById(id);
  const video = $('videoPreview'), look = $('convCaptionLook'), place = $('convCaptionPlace'), language = $('convTranslateLang'), sample = $('captionSample');
  const button = $('captionsCheck'), status = $('captionsStatus'), list = $('captionsList');
  let looks = {}, places = {}, animation = null, task = null;
  let lines = null, original = null, linesLanguage = 'none', part = ['', ''];     // part: the trim they were listened in

  const pressed = (selector, value) => document.querySelectorAll(selector).forEach(one => one.setAttribute('aria-pressed', String(one.dataset.value === value)));

  /** The letters of a look, on a button or on the preview. ``size`` is their height in pixels. */
  function letters(node, name, size, words, lit) {
    const style = looks[name];
    Object.assign(node.style, { fontFamily: `"${style.font}", sans-serif`, fontSize: `${size}px`, color: style.color,
      webkitTextStroke: `${style.outline * size / style.size / 3.6 * 2}px ${style.outline_color ?? '#000000'}`, background: style.background ? 'rgba(10, 12, 20, .78)' : '' });
    node.replaceChildren(...words.flatMap((word, number) => {
      const one = document.createElement('span');
      one.textContent = word;
      if (number === lit && style.karaoke) {
        if (style.word_box) Object.assign(one.style, { background: style.highlight, color: '#101114', webkitTextStroke: '0', borderRadius: '.2em', padding: '0 .15em' });
        else one.style.color = style.highlight;
      }
      return number ? [' ', one] : [one];
    }));
  }

  /** Smaller letters for a word that would not fit into the picture, as in the exported video. */
  function fit(node, style, kept) {
    if (!animation || !node.childElementCount) return;
    for (let tries = 0, size = kept.height * style.size / 100; tries < 4; tries++) {
      const rows = new Map();
      for (const word of node.children) rows.set(word.offsetTop, [...(rows.get(word.offsetTop) ?? []), word]);
      const wide = [...rows.values()].map(words => [words.at(-1).offsetLeft + words.at(-1).offsetWidth - words[0].offsetLeft, Math.max(...words.map(word => word.offsetWidth))]);
      const part = shrink(wide, size, style, kept.width, kept.height, animation);
      if (part > 0.995) return;
      node.style.fontSize = `${size *= part}px`;
    }
  }

  /** The captions on the preview, where and as large as they will be. */
  function draw() {
    const shown = $('convBurnSubtitles').checked && looks[look.value] && video.videoWidth && !video.closest('.hidden')
      && $('convFormat').value !== 'copy' && !$('converterForm').classList.contains('has-several');
    sample.classList.toggle('hidden', !shown);
    if (!shown) return;
    const kept = root.mediaFrame.kept();
    let words = T('Say hello').split(' '), lit = words.length - 1;
    if (lines) {
      const now = short(lines).find(cue => cue.start <= video.currentTime && video.currentTime < cue.end);
      words = now ? (now.words.length ? now.words.map(word => word.text) : [now.text]) : [];
      lit = now ? now.words.findIndex(word => word.start <= video.currentTime && video.currentTime < word.end) : -1;
    }
    letters(sample.firstElementChild, look.value, kept.height * looks[look.value].size / 100, words, lit);
    fit(sample.firstElementChild, looks[look.value], kept);
    const down = places[place.value][kept.height > kept.width ? 0 : 1];
    Object.assign(sample.style, { left: `${kept.left}px`, width: `${kept.width}px`, top: `${kept.top + kept.height * down / 100}px` });
  }

  function sync() {
    pressed('#captionLooks .mg-choice', look.value);
    pressed('#captionPlaces .mg-choice', place.value);
    $('captionStyle').classList.toggle('hidden', !$('convBurnSubtitles').checked);
    const wanted = $('convBurnSubtitles').checked || $('convExportSubtitles').checked || language.value !== 'none';
    $('captionsCheckRow').classList.toggle('hidden', !wanted || !video.currentSrc || video.closest('.hidden') !== null || $('converterForm').classList.contains('has-several'));
    button.textContent = task ? T('Stop') : lines ? (needsTranslation() && !isLonger() ? T('Translate the words') : T('Listen again')) : T('Check the words first');
    draw();
  }
  const needsTranslation = () => Boolean(lines) && language.value !== 'none' && language.value !== linesLanguage;

  const trim = () => [$('trimStart').value, $('trimEnd').value];
  /** Words outside the part that was listened to are not known, so there is something to listen to before anything is translated. */
  function isLonger() {
    const seconds = text => (text.trim() ? parseTimeToSec(text) : null);
    return Boolean(lines) && longer(part.map(seconds), trim().map(seconds));
  }

  function say(text, bad = false) {
    status.textContent = text;
    status.classList.toggle('is-bad', bad);
    status.classList.toggle('hidden', !text);
  }

  function showLines() {
    list.classList.toggle('hidden', !lines);
    list.replaceChildren(...(lines ?? []).map((line, number) => {
      const row = document.createElement('li'), time = document.createElement('button'), text = document.createElement('textarea');
      Object.assign(time, { type: 'button', className: 'mg-btn is-small is-quiet', title: T('Play from here'),
        textContent: `${Math.floor(line.start / 60)}:${String(Math.floor(line.start % 60)).padStart(2, '0')}` });
      time.onclick = () => { video.currentTime = line.start + 0.01; video.play(); };
      Object.assign(text, { className: 'mg-input', rows: 1, value: line.text, spellcheck: true });
      text.setAttribute('aria-label', T('Words of this line'));
      const grow = () => { text.style.height = 'auto'; text.style.height = `${text.scrollHeight + 2}px`; };
      text.addEventListener('input', event => {
        event.stopPropagation();
        lines[number] = corrected(lines[number], text.value);
        if (linesLanguage === 'none') original = lines;
        grow();
        draw();
      });
      text.addEventListener('change', event => event.stopPropagation());
      text.addEventListener('focus', () => { if (video.paused) video.currentTime = line.start + 0.01; });
      row.append(time, text);
      requestAnimationFrame(grow);
      return row;
    }));
  }

  function take(answer, listened) {
    ({ original, lines, language: linesLanguage } = taken(answer));
    if (listened) part = listened;
    say(T('Correct a word by typing over it. An empty line is left out.'));
    showLines();
    trimmed();
  }

  /** Ask the app for the words, or for a translation of those that are here already. */
  async function check() {
    if (task) { task.stopped = true; await fetch(`/api/cancel/${task.id}`, { method: 'POST' }); return; }
    if (root.captionsNeedSetup?.()) return;
    const mine = task = { id: generateUUID(), stopped: false }, body = new FormData($('converterForm'));
    if (needsTranslation() && !isLonger()) {
      body.delete('files');
      body.set('captions', JSON.stringify(original));
    } else {
      root.addToolsFile(body);
      mine.part = trim();
    }
    body.set('translate_lang', language.value);
    body.set('task_id', mine.id);
    say(T('Starting…'));
    sync();
    try {
      const response = await fetch('/api/convert/captions', { method: 'POST', body });
      if (!response.ok) throw new Error((await response.json()).error);
      const reader = response.body.getReader(), decoder = new MediaEventDecoder();
      let ended = false;
      while (!ended) {
        const { done, value } = await reader.read();
        if (done) break;
        for (const line of decoder.decode(value)) {
          if (!line.startsWith('data: ') || task !== mine) continue;
          const answer = JSON.parse(line.slice(6));
          if (answer.error) throw new Error(answer.error);
          if (answer.done) { ended = true; take(answer, mine.part); } else say(translateMessage(answer.status));
        }
      }
      if (!ended && task === mine) throw new Error(T('The connection to the app was lost.'));
    } catch (error) {
      if (task === mine) say(mine.stopped ? T('Stopped') : translateMessage(error.message), !mine.stopped);
    }
    if (task === mine) task = null;
    sync();
  }

  button.onclick = check;
  document.querySelectorAll('#captionLooks .mg-choice, #captionPlaces .mg-choice').forEach(one => {
    one.onclick = () => {
      const select = one.closest('#captionLooks') ? look : place;
      select.value = one.dataset.value;
      select.dispatchEvent(new Event('change', { bubbles: true }));
    };
  });
  language.addEventListener('change', () => {
    if (lines && language.value === 'none' && linesLanguage !== 'none') {   // back to what was said
      [lines, linesLanguage] = [original, 'none'];
      showLines();
    }
    if (isLonger()) trimmed();
    else if (needsTranslation()) say(T('Press the button to translate the words, or export and it is done then.'));
    else if (lines) say(T('Correct a word by typing over it. An empty line is left out.'));
  });
  for (const id of ['trimStart', 'trimEnd']) $(id).addEventListener('input', trimmed);
  function trimmed() {
    if (isLonger()) say(T('The clip is longer now, and nobody has listened to the new part yet. Listen again to get its words.'), true);
    if (lines && !task) sync();
  }
  $('converterForm').addEventListener('change', sync);
  for (const name of ['timeupdate', 'seeked']) video.addEventListener(name, draw);
  for (const name of ['loadedmetadata', 'emptied']) video.addEventListener(name, sync);

  root.toolCaptions = {
    draw,
    trimmed,
    opened() {
      if (task) fetch(`/api/cancel/${task.id}`, { method: 'POST' });
      [task, lines, original, linesLanguage] = [null, null, null, 'none'];
      say('');
      showLines();
      sync();
    },
    /** What the export needs to know about words that were checked. */
    addTo(body) {
      if (!lines) return;
      body.set('captions', JSON.stringify(needsTranslation() ? original : lines));
      body.set('captions_language', needsTranslation() ? 'none' : linesLanguage);
    }
  };

  Promise.all(['caption_looks', 'anim_constants'].map(name => fetch(`/static/${name}.json`).then(response => response.json()))).then(([known, moves]) => {
    [looks, animation] = [known, moves];
    places = JSON.parse($('captionPlaces').dataset.places);
    document.querySelectorAll('#captionLooks .mg-choice').forEach(one => letters(one.querySelector('.look-sample'), one.dataset.value, 15, T('Say hello').split(' '), 1));
    sync();
  }).catch(error => console.warn('The caption looks did not load', error));
})(globalThis);
