/* Saved creators on the Download screen: who they are, and a button that downloads what they posted
 * since last time. Data comes from /api/creators; downloads go through the normal download list. */
(() => {
  'use strict';

  const FIRST = 4;
  const ASK_ABOVE = 30;       // More posts than this are not downloaded without asking.
  const ICONS = { instagram: 'fa-instagram', tiktok: 'fa-tiktok', youtube: 'fa-youtube' };

  const root = document.getElementById('creators');
  const states = new Map(); // creator id -> { text, busy, isNew, bad, login, pending, more }
  const checks = new Map(); // creator id -> { taskId, controller } of a running check
  let creators = [], showAll = false, checkingAll = false, loadToken = 0;

  function el(tag, props = {}, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(props)) {
      if (value === undefined || value === null || value === false) continue;
      if (key === 'class') node.className = value;
      else if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
      else if (key in node && typeof value !== 'string') node[key] = value;
      else node.setAttribute(key, value);
    }
    node.append(...children.filter(child => child !== null && child !== undefined && child !== false));
    return node;
  }
  const button = (label, onclick, extra = '', disabled = false) =>
    el('button', { type: 'button', class: `mg-btn is-small ${extra}`, onclick, disabled }, label);
  const iconButton = (label, name, onclick) =>
    el('button', { type: 'button', class: 'mg-btn is-small is-quiet is-icon', title: label, 'aria-label': label, onclick },
      el('i', { class: `fa-solid ${name}`, 'aria-hidden': 'true' }));
  const newPosts = urls => Tn(urls.length, '{count} new post', '{count} new posts');
  const siteIcon = creator => el('i', { class: `fa-brands ${ICONS[creator.site]}`, 'aria-hidden': 'true' });
  const fileUrl = path => `/api/preview_file?path=${encodeURIComponent(path)}`;
  const label = creator => (creator.site === 'youtube' ? creator.name : `@${creator.handle}`);
  const pictureUrl = creator => (creator.picture ? new URL(`/api/creators/${creator.id}/picture`, location.href).href : '');
  const browser = () => document.getElementById('browser').value;

  async function api(url, method = 'GET', body = undefined) {
    const response = await fetch(url, { method, cache: 'no-store',
      ...(body ? { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {}) });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw Object.assign(new Error(translateMessage(data.error) || T('The app did not answer. Try again.')), { login: data.login_required });
    }
    return data;
  }

  function checkedText(timestamp) {
    if (!timestamp) return T('Not checked yet');
    const date = new Date(timestamp * 1000);
    const days = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(date).setHours(0, 0, 0, 0)) / 864e5);
    if (days <= 0) return T('Checked today');
    if (days === 1) return T('Checked yesterday');
    if (days < 30) return Tn(days, 'Checked {count} day ago', 'Checked {count} days ago');
    return T('Checked on {date}', { date: date.toLocaleDateString(APP_LOCALE, { dateStyle: 'medium' }) });
  }

  // ─── Cards ───
  function shot(thumbnail) {
    const box = el('div');
    const media = thumbnail.type === 'image'
      ? el('img', { src: fileUrl(thumbnail.path), alt: '', loading: 'lazy' })
      : el('video', { src: `${fileUrl(thumbnail.path)}#t=0.5`, preload: 'metadata', muted: true, playsInline: true, tabindex: '-1' });
    media.addEventListener('error', () => media.remove());
    box.append(media);
    return box;
  }

  function picture(creator) {
    const box = el('div', { class: 'creator-picture' });
    if (creator.picture) {
      const image = el('img', { src: `/api/creators/${creator.id}/picture?v=${creator.picture}`, alt: '' });
      image.addEventListener('error', () => image.replaceWith(siteIcon(creator)));
      box.append(image);
    } else if (creator.thumbnails.length) {
      box.append(shot(creator.thumbnails[0]).firstChild);
    } else {
      box.append(siteIcon(creator));
    }
    return box;
  }

  function noteField(creator) {
    const field = el('input', { type: 'text', class: 'creator-note', value: creator.note, maxlength: '200',
      placeholder: T('Add a note'), 'aria-label': T('Note about {name}', { name: label(creator) }) });
    field.addEventListener('keydown', event => { if (event.key === 'Enter') field.blur(); });
    field.addEventListener('change', async () => {
      try { creator.note = (await api(`/api/creators/${creator.id}`, 'PATCH', { note: field.value })).note; }
      catch (error) { window.showToast(T('The note was not saved'), error.message); }
    });
    return field;
  }

  function actions(creator, state) {
    if (state.pending) {
      const count = state.pending.length.toLocaleString(APP_LOCALE);
      return [button(state.more ? T('Download these {count}', { count }) : T('Download all {count}', { count }), () => downloadPosts(creator, state.pending)),
        button(T('Only from now on'), () => skipPosts(creator, state.pending), state.more ? '' : 'push'),
        state.more ? button(T('Whole profile'), () => downloadProfile(creator), 'push') : null];
    }
    if (state.busy) return [button(T('Stop'), () => stopCheck(creator), 'push')];
    const main = creator.files
      ? button(T('Get new posts'), () => check(creator), 'push')
      : button(T('Download everything'), () => downloadProfile(creator), 'push');
    return [main,
      creator.folder ? iconButton(T('Show in folder'), 'fa-folder-open', () => window.openFolder(creator.folder)) : null,
      iconButton(T('Remove from the list'), 'fa-xmark', () => remove(creator))];
  }

  function card(creator) {
    const state = states.get(creator.id) || {};
    const summary = [creator.files ? Tn(creator.files, '{count} file saved', '{count} files saved') : T('Nothing downloaded yet'), checkedText(creator.last_checked)];
    const status = el('p', { class: `creator-state ${state.isNew ? 'is-new' : ''} ${state.bad ? 'is-bad' : ''}`, role: 'status' },
      state.text || summary.join('. '));
    if (state.login) status.insertAdjacentHTML('beforeend', window.loginActionsHtml());
    return el('article', { class: 'creator', 'data-id': creator.id },
      el('div', { class: 'creator-top' }, picture(creator),
        el('div', { class: 'creator-who' },
          el('a', { class: 'creator-name', href: creator.url, target: '_blank', rel: 'noreferrer', title: T('Open the profile') }, label(creator)),
          el('div', { class: 'creator-site' }, siteIcon(creator), creator.site_name),
          noteField(creator))),
      creator.thumbnails.length
        ? el('div', { class: 'creator-shots' }, ...creator.thumbnails.map(shot))
        : el('div', { class: 'creator-shots is-empty' }, el('p', { class: 'mg-hint' }, T('Their latest downloads will show here'))),
      status,
      el('div', { class: 'creator-foot' }, ...actions(creator, state).filter(Boolean)));
  }

  function render() {
    root.hidden = !creators.length;
    const visible = showAll ? creators : creators.slice(0, FIRST);
    root.replaceChildren(
      el('div', { class: 'creators-head' }, el('h2', { id: 'creatorsTitle' }, T('Creators')),
        creators.filter(creator => creator.files).length > 1
          ? button(checkingAll ? T('Stop checking') : T('Check all'), checkingAll ? stopCheckingAll : checkAll, 'is-quiet') : null),
      el('div', { class: 'creators-list' }, ...visible.map(card)),
      creators.length > FIRST
        ? button(showAll ? T('Show fewer') : T('Show all {count}', { count: creators.length }), () => { showAll = !showAll; render(); }, 'is-quiet creators-more') : '');
  }

  /** Redraw one card only, so a note being typed on another card is not lost. */
  function setState(creator, state) {
    if (state) states.set(creator.id, state); else states.delete(creator.id);
    const old = root.querySelector(`[data-id="${creator.id}"]`);
    if (old) old.replaceWith(card(creators.find(row => row.id === creator.id) || creator));
  }

  async function load() {
    const token = ++loadToken;
    try {
      const rows = await api('/api/creators');
      if (token !== loadToken) return;
      creators = rows;
      if (root.querySelector('.creator-note:focus')) return; // Redrawn after the next change.
      render();
    } catch (error) {
      console.error('Could not load the saved creators', error);
    }
  }

  // ─── Actions ───
  const accepted = () => window.ensureNoticeAccepted('download_copyright');

  async function downloadPosts(creator, urls) {
    if (!(await accepted())) return;
    const links = window.queuePosts(urls, T('{posts} from {name}', { posts: newPosts(urls), name: label(creator) }), pictureUrl(creator));
    setState(creator, { text: T('Downloading {posts}. Follow it under Your downloads.', { posts: newPosts(urls) }), links });
  }

  async function downloadProfile(creator) {
    if (!(await accepted())) return;
    startProfile(creator);
  }

  function startProfile(creator) {
    const links = window.queueProfile(creator.url, { is_profile: true, platform: creator.site, username: label(creator).replace(/^@/, ''), thumbnail: pictureUrl(creator) });
    setState(creator, { text: T('Downloading everything. Follow it under Your downloads.'), links });
  }

  async function skipPosts(creator, urls) {
    try {
      await api(`/api/creators/${creator.id}/skip`, 'POST', { urls });
      setState(creator, { text: T('Only posts from now on will count as new.') });
    } catch (error) { setState(creator, { text: error.message, bad: true }); }
  }

  /** Follow a check until it ends. The app sends how far it is, then the posts it found. */
  async function findPosts(creator, { taskId, controller }) {
    const response = await fetch(`/api/creators/${creator.id}/check`, { method: 'POST', signal: controller.signal,
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ task_id: taskId, browser: browser(), path: document.getElementById('path').value }) });
    if (!response.ok) throw new Error(translateMessage((await response.json().catch(() => ({}))).error) || T('The app did not answer. Try again.'));
    const reader = response.body.getReader();
    const decoder = new MediaEventDecoder();
    for (;;) {
      const { done, value } = await reader.read();
      if (done) throw new Error(T('The connection to the app was lost. Try again.'));
      for (const frame of decoder.decode(value)) {
        if (!frame.startsWith('data: ')) continue;
        const message = JSON.parse(frame.slice(6));
        if (message.error) throw Object.assign(new Error(translateMessage(message.error)), { login: message.login_required });
        if (message.done) return message;
        const line = root.querySelector(`[data-id="${creator.id}"] .creator-state`);
        if (message.status && line) line.textContent = states.get(creator.id).text = translateMessage(message.status);
      }
    }
  }

  async function stopCheck(creator) {
    const running = checks.get(creator.id);
    if (!running) return;
    try { await fetch(`/api/cancel/${running.taskId}`, { method: 'POST' }); }
    catch (error) { console.warn('Could not reach the app to stop the check', error); }
    running.controller.abort(); // The app also ends a check that nobody is waiting for.
  }

  function stopCheckingAll() {
    checkingAll = false;
    render();
    for (const creator of creators) stopCheck(creator);
  }

  async function check(creator) {
    if (states.get(creator.id)?.busy) return;
    const running = { taskId: window.generateUUID(), controller: new AbortController() };
    checks.set(creator.id, running);
    setState(creator, { text: T('Looking for new posts…'), busy: true });
    try {
      const { urls, more, stopped } = await findPosts(creator, running);
      if (stopped) { setState(creator, { text: T('Stopped') }); return; }
      creator.last_checked = Date.now() / 1000;
      if (!urls.length) setState(creator, { text: T('No new posts') });
      else if (urls.length > ASK_ABOVE || more) {
        const found = Tn(urls.length, "{count} post you haven't downloaded", "{count} posts you haven't downloaded");
        setState(creator, { text: more ? `${found}. ${T('There may be older ones too.')}` : found, isNew: true, pending: urls, more });
      } else await downloadPosts(creator, urls);
    } catch (error) {
      if (error.name === 'AbortError') { setState(creator, { text: T('Stopped') }); return; }
      setState(creator, { text: error.message, bad: true, login: error.login });
    } finally {
      checks.delete(creator.id);
    }
    if (!creator.picture) fetchPicture(creator);
  }

  async function checkAll() {
    checkingAll = true;
    render();
    for (const creator of creators.filter(row => row.files && !states.get(row.id)?.pending)) {
      if (!checkingAll) break;
      await check(creator);
    }
    checkingAll = false;
    render();
  }

  /** The card works without a picture, so a failure here is not reported. */
  async function fetchPicture(creator) {
    try {
      await api(`/api/creators/${creator.id}/picture`, 'POST', { browser: browser() });
      await load();
    } catch (error) { console.warn(`No profile picture for ${label(creator)}:`, error.message); }
  }

  async function remove(creator) {
    if (!window.confirm(T('Remove {name} from your creators? The files you downloaded stay.', { name: label(creator) }))) return;
    try {
      await api(`/api/creators/${creator.id}`, 'DELETE');
      states.delete(creator.id);
      await load();
    } catch (error) { window.showToast(T('Could not remove the creator'), error.message); }
  }

  /** A button that saves someone. ``save`` returns the new creator, or nothing when they were saved before. */
  function saveButton(text, extra, save, failed = message => window.showToast(T('Could not save the creator'), message)) {
    const node = button(text, async () => {
      node.disabled = true;
      try {
        const creator = await save(node);
        node.textContent = T('Saved to Creators');
        await load();
        if (creator) fetchPicture(creator);
      } catch (error) {
        node.disabled = false;
        node.textContent = text;
        failed(error.message);
      }
    }, extra);
    return node;
  }

  /** "Save @name" on a finished download of one person's post. */
  window.offerPoster = (row, poster) => {
    if (!poster || poster.saved) return;
    row.querySelector('.task-actions')?.append(saveButton(T('Save {name} to Creators', { name: poster.label }), '', () =>
      api('/api/creators', 'POST', { url: poster.url, name: poster.name })));
  };

  /** The same for a downloaded file in the Library, put into ``place``. Older downloads don't say who
   *  posted them, so the site is asked, and only after a click. */
  window.offerCreatorOfFile = async (place, path) => {
    try {
      const poster = await api(`/api/creators/of_file?path=${encodeURIComponent(path)}`);
      if (poster.saved) return;
      if (poster.unknown) { place.textContent = T("The app can't tell who posted this"); return; }
      if (!poster.label && !poster.look_up) return;
      const answer = el('span', { role: 'status' }); // Shown here, because the dialog covers the usual messages.
      const save = saveButton(poster.label ? T('Save {name} to Creators', { name: poster.label }) : T('Save who posted this to Creators'), '', async node => {
        answer.textContent = '';
        if (!poster.label) node.textContent = T('Looking up who posted this…');
        const found = await api('/api/creators/of_file', 'POST', { path, browser: browser() });
        place.textContent = found.already ? T('{name} is already in Creators', { name: found.label }) : T('Saved {name} to Creators', { name: found.label });
        return found.creator;
      }, message => { answer.textContent = message; });
      save.className = 'mg-link';
      place.append(save, answer);
    } catch (error) { console.warn('Could not check who posted this file:', error.message); }
  };

  /** "Save creator" on a profile link, before and after it is downloaded. */
  window.offerCreator = (row, url, info) => {
    if (!info?.is_profile || !ICONS[info.platform] || new URL(url).searchParams.has('list')) return;
    const save = saveButton(T('Save creator'), 'creator-offer', () =>
      api('/api/creators', 'POST', { url, name: info.creator || info.username }));
    const saved = creators.some(creator => creator.site === info.platform
      && [creator.handle, creator.name.toLowerCase()].includes(String(info.username).toLowerCase()));
    if (!saved) row.querySelector('.task-main').append(save);
  };

  /** Called for every download that finished, failed or was stopped. */
  window.creatorDownloadEnded = links => {
    for (const [id, state] of states) if (state.links === links) states.delete(id);
    load();
  };

  window.checkingCreators = () => checks.size > 0;

  document.addEventListener('DOMContentLoaded', load);
})();
