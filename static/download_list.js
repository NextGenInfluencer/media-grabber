/* "Your downloads": draws the list that the app keeps (download_list.py). The page only asks for it and sends
 * what is clicked, so another screen, a closed window or a restart loses nothing. */
(root => {
  'use strict';

  const ENDED = ['done', 'failed', 'stopped'];
  const ACTIVE = ['waiting', 'running'];
  const QUICK = 700, QUIET = 4000;   // milliseconds between two looks at the list

  /** One file shows its path. A profile or carousel shows how many files were saved, and the folder. */
  function savedMessage(data) {
    const skipped = data.already_saved ? Tn(data.already_saved, '{count} post was already in your library', '{count} posts were already in your library') : '';
    if (!data.file_path && data.already_path && data.already_saved === 1) return T('You already have this post: {place}', { place: data.already_path });
    if (!data.file_path) return skipped ? T('Nothing new. {posts}', { posts: skipped }) : T('Saved');
    const saved = data.saved_count > 1 ? Tn(data.saved_count, 'Saved {count} file to {folder}', 'Saved {count} files to {folder}', { folder: data.folder })
      : T('Saved to {place}', { place: data.file_path });
    return skipped ? `${saved}. ${skipped}` : saved;
  }

  function statusOf(entry) {
    if (entry.state === 'waiting') return T('Waiting to start');
    return entry.state === 'done' ? savedMessage(entry.result) : translateMessage(entry.message);
  }

  /** What making the H.264 copy says under a finished download. */
  function copyMessage(copy) {
    if (!copy) return '';
    if (copy.state === 'running') return `${T('Making a copy that works everywhere.')} ${translateMessage(copy.message)}`;
    return copy.state === 'done' ? T('The copy is saved: {place}', { place: copy.file_path }) : T('The copy was not made: {message}', { message: translateMessage(copy.message) });
  }

  /** What a row offers, in order, as the names of its buttons. */
  function actionsOf({ state, result }) {
    if (ACTIVE.includes(state)) return ['stop'];
    if (state === 'done') {
      if (!result.file_path) return result.already_path ? ['play', 'show', 'again'] : [];
      if (result.saved_count > 1) return ['folder'];
      return ['play', 'show', ...(root.canHaveCaptions?.(result.file_path) ? ['captions'] : []),
        ...(!result.other_format ? [] : result.copy?.state === 'running' ? ['stopCopy'] : result.copy?.state === 'done' ? ['showCopy'] : ['everywhere']), 'copy'];
    }
    return ['retry', ...(result.tools_may_help ? ['update'] : []), ...(result.login_required ? ['login'] : [])];
  }

  const percentIn = text => /(\d+)(?:\.\d+)?%/.exec(text || '')?.[1];
  if (typeof module !== 'undefined') module.exports = { savedMessage, copyMessage, statusOf, actionsOf, percentIn };
  if (typeof document === 'undefined') return;

  const list = document.getElementById('queueContainer');
  let entries = [], version = 0, timer = null, asking = false, askAgain = false;

  async function send(path, body = {}) {
    const response = await fetch(`/api/downloads${path}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    const answer = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(answer.error || T('The app answered with error {status}.', { status: response.status }));
    return answer;
  }

  /** Send what was clicked and draw what came of it. */
  async function act(path, body) {
    try { await send(path, body); }
    catch (error) { root.showToast(T('That did not work'), error.message); }
    await refresh();
  }

  // ─── Rows ───
  const retry = (entry, changes = {}) => act(`/${entry.id}/retry`, { browser: document.getElementById('browser').value, ...changes });

  function buttonsFor(entry) {
    const { result } = entry, place = result.file_path || result.already_path;
    const make = {
      play: () => root.taskButton(T('Play'), () => root.playCompletedFile(place)),
      show: () => root.taskButton(T('Show in folder'), () => root.openFolder(place)),
      folder: () => root.taskButton(T('Open folder'), () => root.openFolder(result.folder)),
      captions: () => root.taskButton(T('Add captions'), () => { location.href = `/captions?import=${encodeURIComponent(place)}`; }),
      copy: () => root.taskButton(T('Copy path'), () => root.copyCompletedPath(place), 'is-quiet'),
      everywhere: () => Object.assign(root.taskButton(T('Make it work everywhere (H.264)'), () => act(`/${entry.id}/copy`)),
        { title: T('This video is in a format that some phones, editors and AI video sites such as Kling refuse. This makes a copy in H.264, which works everywhere.') }),
      stopCopy: () => root.taskButton(T('Stop'), () => fetch(`/api/cancel/${result.copy.task}`, { method: 'POST' })),
      showCopy: () => root.taskButton(T('Show the copy'), () => root.openFolder(result.copy.file_path)),
      again: () => root.taskButton(T('Download again'), () => retry(entry, { download_again: true })),
      retry: () => root.taskButton(T('Try again'), () => retry(entry)),
      update: () => Object.assign(root.taskButton(T('Update and try again'), () => retry(entry, { update_tools: true })),
        { title: T('Gets the newest download tools first. That often fixes links that fail.') })
    };
    return actionsOf(entry).filter(name => make[name]).map(name => make[name]());
  }

  function createRow(entry) {
    const row = document.createElement('div');
    row.className = 'task';
    row.dataset.id = entry.id;
    row.dataset.url = entry.url;
    row.dataset.state = entry.state;
    row.dataset.buttons = actionsOf(entry).join(' ');
    row.innerHTML = `
      <div class="task-thumb"></div>
      <div class="task-main">
        <div class="task-title"></div>
        <div class="task-status" role="status"></div>
        <div class="mg-bar"><div class="task-progress"></div></div>
        <div class="task-note mg-hint" role="status"></div>
      </div>`;
    root.describeLink(row, entry.url, infoOf(entry));
    const main = row.querySelector('.task-main');
    if (ACTIVE.includes(entry.state)) {
      row.append(root.taskButton(T('Stop'), () => act(`/${entry.id}/stop`), 'is-quiet task-stop'));
    } else {
      const buttons = buttonsFor(entry);
      if (buttons.length) {
        const actions = document.createElement('div');
        actions.className = 'task-actions';
        actions.append(...buttons);
        main.append(actions);
      }
      if (entry.result.login_required) main.insertAdjacentHTML('beforeend', root.loginActionsHtml(entry.url));
    }
    if (entry.state === 'done') {
      row.querySelector('.task-status').title = (entry.result.saved_count > 1 ? entry.result.folder : entry.result.file_path || entry.result.already_path) || '';
      const info = infoOf(entry);
      if (info?.is_profile) root.offerCreator?.(row, entry.url, info);
      else root.offerPoster?.(row, entry.result.posted_by);
    }
    return row;
  }

  const isDescribed = entry => Object.keys(entry.info).length > 0;
  const infoOf = entry => (isDescribed(entry) ? entry.info : root.linkPreviewOf(entry.url));

  /** The title and picture of a link can come after it was put in the list. The app keeps them for later. */
  function shareInfo() {
    for (const url of new Set(entries.filter(entry => !isDescribed(entry) && root.linkPreviewOf(entry.url)).map(entry => entry.url))) {
      const info = root.linkPreviewOf(url);
      list.querySelectorAll('.task[data-id]').forEach(row => { if (row.dataset.url === url) root.describeLink(row, url, info); });
      send('/describe', { url, info }).catch(error => console.warn('Could not keep the title of a link', error));
    }
  }

  function showProgress(row, entry) {
    const status = row.querySelector('.task-status'), text = statusOf(entry);
    if (status.textContent !== text) status.textContent = text;
    const note = row.querySelector('.task-note'), more = copyMessage(entry.result.copy);
    if (note.textContent !== more) note.textContent = more;
    const percent = percentIn(entry.message);
    if (entry.state === 'running' && percent) row.querySelector('.task-progress').style.width = `${percent}%`;
  }

  function announceEnd(row, entry) {
    root.creatorDownloadEnded?.(entry.url);
    if (entry.state !== 'done') return;
    const { file_path: file, already_path: already } = entry.result;
    root.showToast(file || !already ? T('Download finished') : T('Already in your library'), row.querySelector('.task-title').textContent);
    root.loadGallery?.();
    root.loadHistory?.();
  }

  /** Rows whose state did not change stay as they are, so nothing jumps while someone reads or clicks. */
  function draw(fresh) {
    const before = new Map(entries.map(entry => [entry.id, entry.state]));
    entries = fresh;
    const rows = new Map([...list.querySelectorAll('.task[data-id]')].map(row => [row.dataset.id, row]));
    let last = [...list.querySelectorAll('.is-preview')].at(-1) || null;
    for (const entry of entries) {
      let row = rows.get(entry.id);
      rows.delete(entry.id);
      if (!row || row.dataset.state !== entry.state || row.dataset.buttons !== actionsOf(entry).join(' ')) {
        const old = row;
        row = createRow(entry);
        if (old) old.replaceWith(row);
        if (ACTIVE.includes(before.get(entry.id)) && ENDED.includes(entry.state)) announceEnd(row, entry);
      }
      showProgress(row, entry);
      if (last ? last.nextElementSibling !== row : list.firstElementChild !== row) last ? last.after(row) : list.prepend(row);
      last = row;
    }
    rows.forEach(row => row.remove());
    const count = entries.filter(entry => ACTIVE.includes(entry.state)).length;
    const badge = document.getElementById('headerQueueBadge');
    badge.textContent = count;
    badge.classList.toggle('hidden', count === 0);
    shareInfo();
  }

  async function refresh() {
    if (asking) { askAgain = true; return; }
    asking = true;
    clearTimeout(timer);
    try {
      do {
        askAgain = false;
        const response = await fetch(`/api/downloads?after=${version}`, { cache: 'no-store' });
        const answer = response.ok ? await response.json() : {};
        if (answer.entries) { version = answer.version; draw(answer.entries); }
      } while (askAgain);
    } catch { /* the app is restarting or closed; the list is still there afterwards */ }
    asking = false;
    timer = setTimeout(refresh, entries.some(entry => ACTIVE.includes(entry.state) || entry.result.copy?.state === 'running') ? QUICK : QUIET);
  }

  // ─── For the rest of the page ───
  root.downloadList = {
    async add(items) {
      try { await send('', { items }); }
      catch (error) { root.showToast(T('Could not add the links'), error.message); return false; }
      await refresh();
      return true;
    },
    stopAll: () => act('/stop'),
    clearEnded: () => act('/clear'),
    shareInfo
  };
  document.addEventListener('DOMContentLoaded', refresh);
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') refresh(); });
})(globalThis);
