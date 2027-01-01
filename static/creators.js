/* Saved creators: a few on the Download screen, those with new posts first, and all of them on their own screen with
 * search, filters and tools. Data comes from /api/creators; downloads go through the normal download list. The app
 * also looks for new posts by itself (creator_watch.py), and what it finds shows on the cards. */
(() => {
  'use strict';

  const FIRST = 4;
  const ASK_ABOVE = 30;       // More posts than this are not downloaded without asking.
  const ICONS = { instagram: 'fa-instagram', tiktok: 'fa-tiktok', youtube: 'fa-youtube' };
  const SITES = { instagram: 'Instagram', tiktok: 'TikTok', youtube: 'YouTube' };
  const SORTS = [['new', T('New posts first')], ['added', T('Recently added')], ['name', T('By name')], ['files', T('Most files')]];
  const CHECKS = [['never', T('Only when I press a button')], ['twice', T('Twice a day')], ['day', T('Once a day')], ['week', T('Once a week')]];

  const count = creator => creator.new?.urls.length || 0;
  const label = creator => (creator.site === 'youtube' ? creator.name : `@${creator.handle}`);

  /** The creators that fit what was typed and the chosen site. Every word has to be in the name, the site or the note. */
  function matching(creators, query = '', site = '') {
    const words = query.toLowerCase().split(/\s+/).filter(Boolean);
    return creators.filter(creator => {
      const text = `${label(creator)} ${creator.name} ${creator.handle} ${SITES[creator.site]} ${creator.note || ''}`.toLowerCase();
      return (!site || creator.site === site) && words.every(word => text.includes(word));
    });
  }

  /** The app keeps them with the newest on top, and those who are equal stay in that order. */
  function sorted(creators, order) {
    const compare = { new: (a, b) => Boolean(count(b)) - Boolean(count(a)), name: (a, b) => label(a).replace('@', '').localeCompare(label(b).replace('@', '')),
      files: (a, b) => b.files - a.files }[order];
    return compare ? [...creators].sort(compare) : [...creators];
  }

  if (typeof module !== 'undefined') { module.exports = { matching, sorted }; return; } // For tests/test_creators.js.

  const short = document.getElementById('creatorsShort'), page = document.getElementById('creatorsPage');
  const states = new Map(); // creator id -> { text, busy, isNew, bad, login, pending, more }
  const checks = new Map(); // creator id -> { taskId, controller } of a running check
  const view = { query: '', site: '', order: 'new', picked: null }; // picked: ids, while creators are being chosen
  let creators = [], loaded = false, checkingAll = false, loadToken = 0, version = null;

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
  /** An icon that says what it does when it is pointed at. ``act`` can change the icon through the button it gets. */
  const tool = (text, name, act, { on = null, danger = false } = {}) =>
    el('button', { type: 'button', class: `creator-tool ${danger ? 'is-danger' : ''}`, 'data-tip': text, 'aria-label': text,
      'aria-pressed': on === null ? null : String(on), onclick: event => act(event.currentTarget) },
    el('i', { class: `fa-solid ${name}`, 'aria-hidden': 'true' }));
  const newPosts = urls => Tn(urls.length, '{count} new post', '{count} new posts');
  const siteIcon = creator => el('i', { class: `fa-brands ${ICONS[creator.site]}`, 'aria-hidden': 'true' });
  const fileUrl = path => `/api/preview_file?path=${encodeURIComponent(path)}`;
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

  /** Opens the creator's page on Instagram, TikTok or YouTube in the normal browser. */
  const profileLink = (creator, props, ...children) =>
    el('a', { href: creator.url, target: '_blank', rel: 'noreferrer', title: T('Open the profile'), ...props }, ...children);

  function picture(creator) {
    const box = el('span', { class: 'creator-picture' });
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

  /** What helps to remember who this is. A click on it is enough to write. */
  function noteField(creator) {
    const field = el('textarea', { class: 'creator-note', rows: '1', maxlength: '500', placeholder: T('Add a note'),
      'aria-label': T('Note about {name}', { name: label(creator) }) });
    field.value = creator.note || '';
    field.addEventListener('keydown', event => { if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); field.blur(); } });
    field.addEventListener('change', async () => {
      try {
        creator.note = field.value = (await api(`/api/creators/${creator.id}`, 'PATCH', { note: field.value })).note;
        copies(creator).forEach(copy => { copy.querySelector('.creator-note').value = creator.note; });
      } catch (error) { window.showToast(T('The note was not saved'), error.message); }
    });
    return field;
  }

  async function setWatch(list, watch) {
    try {
      for (const creator of list) {
        await api(`/api/creators/${creator.id}`, 'PATCH', { watch });
        Object.assign(creator, { watch, problem: null });
        setState(creator, states.get(creator.id));
      }
    } catch (error) { window.showToast(T('Not saved'), error.message); }
  }

  function tools(creator) {
    return el('div', { class: 'creator-tools' },
      tool(creator.watch ? T('Checked automatically') : T('Not checked automatically'), creator.watch ? 'fa-bell' : 'fa-bell-slash',
        async () => {
          await setWatch([creator], !creator.watch);
          copies(creator).forEach(copy => copy.querySelector('.creator-tool').classList.add('is-ringing'));
        }, { on: creator.watch }),
      creator.home ? tool(T('Files in Library'), 'fa-photo-film', () => window.showCreatorFiles(creator.home)) : null,
      creator.folder ? tool(T('Show in folder'), 'fa-folder-open', () => window.openFolder(creator.folder)) : null,
      tool(T('Write a note'), 'fa-pen', node => node.closest('.creator').querySelector('.creator-note').focus()),
      tool(T('Remove from the list'), 'fa-trash-can', () => remove([creator]), { danger: true }));
  }

  const downloadText = urls => Tn(urls.length, 'Download {count} new post', 'Download {count} new posts');

  function actions(creator, state) {
    if (state.pending) {
      const amount = state.pending.length.toLocaleString(APP_LOCALE);
      return [button(state.more ? T('Download these {count}', { count: amount }) : T('Download all {count}', { count: amount }), () => downloadPosts(creator, state.pending)),
        button(T('Only from now on'), () => skipPosts(creator, state.pending)),
        state.more ? button(T('Whole profile'), () => downloadProfile(creator)) : null];
    }
    if (state.busy) return [button(T('Stop'), () => stopCheck(creator))];
    if (count(creator) && !state.links) {
      return [button(T('Download'), () => downloadPosts(creator, creator.new.urls), 'is-new'),
        button(T('Skip'), () => skipPosts(creator, creator.new.urls), 'is-quiet')];
    }
    return [creator.files ? button(T('Get new posts'), () => check(creator)) : button(T('Download everything'), () => downloadProfile(creator))];
  }

  const foundText = (urls, more) => {
    const found = urls.length > ASK_ABOVE || more ? Tn(urls.length, "{count} post you haven't downloaded", "{count} posts you haven't downloaded") : newPosts(urls);
    return more ? `${found}. ${T('There may be older ones too.')}` : found;
  };

  /** The line on a card: what is going on, else what the app found by itself, else what is saved. */
  function stateOf(creator) {
    const state = states.get(creator.id) || {};
    if (state.text) return state;
    if (count(creator)) return { ...state, text: foundText(creator.new.urls, creator.new.more), isNew: true };
    if (creator.problem) {
      return { ...state, text: T('The automatic check did not work: {message}', { message: translateMessage(creator.problem.text) }), bad: true, login: creator.problem.login };
    }
    return { ...state, text: [creator.files ? Tn(creator.files, '{count} file saved', '{count} files saved') : T('Nothing downloaded yet'),
      checkedText(creator.last_checked)].join('. ') };
  }

  function card(creator, onPage) {
    const state = stateOf(creator), picking = onPage ? view.picked : null;
    const status = el('p', { class: `creator-state ${state.isNew ? 'is-new' : ''} ${state.bad ? 'is-bad' : ''} ${state.busy ? 'is-busy' : ''}`, role: 'status' }, state.text);
    if (state.login) status.insertAdjacentHTML('beforeend', window.loginActionsHtml(creator.url));
    const node = el('article', { class: 'creator', 'data-id': creator.id },
      el('div', { class: 'creator-top' }, profileLink(creator, { class: 'creator-face', tabindex: '-1', 'aria-hidden': 'true' }, picture(creator)),
        el('div', { class: 'creator-who' },
          profileLink(creator, { class: 'creator-name' }, el('span', {}, label(creator)), el('i', { class: 'fa-solid fa-arrow-up-right-from-square', 'aria-hidden': 'true' })),
          el('div', { class: 'creator-site' }, siteIcon(creator), creator.site_name)),
        picking ? el('label', { class: 'mg-check creator-pick' }, el('input', { type: 'checkbox', checked: picking.has(creator.id),
          'aria-label': T('Choose {name}', { name: label(creator) }),
          onchange: event => { picking[event.target.checked ? 'add' : 'delete'](creator.id); node.classList.toggle('is-picked', event.target.checked); drawBar(); } })) : null),
      noteField(creator),
      creator.thumbnails.length ? el('div', { class: 'creator-shots' }, ...creator.thumbnails.map(shot)) : null,
      status,
      el('div', { class: 'creator-foot' }, ...actions(creator, state).filter(Boolean), tools(creator)));
    node.classList.toggle('is-picked', Boolean(picking?.has(creator.id)));
    return node;
  }

  const checkable = list => list.filter(creator => creator.files && !states.get(creator.id)?.pending);
  const waiting = list => list.filter(creator => count(creator) && !states.get(creator.id)?.links && !states.get(creator.id)?.busy);

  /** "Download 12 new posts" for several creators at once, and "Check all", which turns into "Stop checking". */
  function groupButtons(list, checkText) {
    const fresh = waiting(list);
    return [
      fresh.length > 1 ? button(downloadText(fresh.flatMap(creator => creator.new.urls)), () => downloadNew(fresh), 'is-new') : null,
      checkingAll ? button(T('Stop checking'), stopCheckingAll) : checkable(list).length > 1 ? button(checkText, () => checkEach(checkable(list))) : null];
  }

  function drawShort() {
    short.hidden = !creators.length;
    const visible = sorted(creators, 'new').slice(0, FIRST);
    short.replaceChildren(
      el('div', { class: 'creators-head' }, el('h2', { id: 'creatorsTitle' }, T('Creators')), ...groupButtons(creators, T('Check all')).filter(Boolean)),
      el('div', { class: 'creators-list' }, ...visible.map(creator => card(creator, false))),
      button(creators.length > FIRST ? T('Show all {count}', { count: creators.length }) : T('Open the Creators screen'), openPage, 'creators-more'));
  }

  // ─── The Creators screen ───
  const download = document.getElementById('section-downloader');
  let cameFrom = 0; // how far the Download screen was scrolled

  function openPage() {
    cameFrom = download.scrollTop;
    window.switchTab('creators');
    page.closest('.screen').scrollTop = 0;
    document.querySelector('.creators-back').focus({ preventScroll: true });
  }

  /** Back to the same place on the Download screen. */
  window.leaveCreators = () => {
    window.switchTab('downloader');
    download.scrollTop = cameFrom;
    short.querySelector('.creators-more')?.focus({ preventScroll: true });
  };

  let bar, grid;
  const shown = () => sorted(matching(creators, view.query, view.site), view.order);

  function select(name, options, value, onchange) {
    const node = el('select', { class: 'mg-select', 'aria-label': name, onchange: event => onchange(event.target.value) },
      ...options.map(([key, text]) => el('option', { value: key }, text)));
    node.value = value;
    return node;
  }

  function buildPage() {
    const link = el('input', { type: 'url', class: 'mg-input', placeholder: T('Paste the link of a profile'), 'aria-label': T('Link of a profile') });
    const answer = el('p', { class: 'mg-hint creators-answer', role: 'status' });
    const add = el('form', { class: 'creators-add', onsubmit: async event => {
      event.preventDefault();
      answer.textContent = '';
      try {
        const creator = await api('/api/creators', 'POST', { url: link.value.trim() });
        const known = creators.some(row => row.id === creator.id);
        answer.textContent = known ? T('{name} is already in Creators', { name: label(creator) }) : '';
        link.value = '';
        await load();
        if (!known) fetchPicture(creator);
      } catch (error) { answer.textContent = error.message; }
    } }, link, el('button', { type: 'submit', class: 'mg-btn' }, T('Add creator')));
    const automatic = select(T('Look for new posts'), CHECKS, 'day', async choice => {
      try { await api('/api/creators/checks', 'POST', { choice }); }
      catch (error) { window.showToast(T('Not saved'), error.message); }
    });
    api('/api/creators/checks').then(({ choice }) => { automatic.value = choice; }).catch(error => console.warn('Could not read how often creators are checked', error));
    const search = el('input', { type: 'search', class: 'mg-input', placeholder: T('Search names and notes'), 'aria-label': T('Search names and notes'),
      oninput: event => { view.query = event.target.value; drawBar(); drawGrid(); } });
    bar = el('div', { class: 'creators-bar' });
    grid = el('div');
    page.replaceChildren(
      el('div', { class: 'creators-top' }, add,
        el('label', { class: 'creators-auto' }, el('span', {}, T('Look for new posts')), automatic)),
      answer,
      el('p', { class: 'mg-hint creators-explain' }, T('While Media Grabber is open, it looks for new posts and shows them here. It downloads nothing before you say so. The bell on a card leaves that creator out.')),
      el('div', { class: 'creators-find' }, el('label', { class: 'lib-search' }, el('i', { class: 'fa-solid fa-magnifying-glass', 'aria-hidden': 'true' }), search)),
      bar, grid);
  }

  function drawBar() {
    if (!bar) return;
    const sites = Object.keys(SITES).filter(site => creators.some(creator => creator.site === site));
    if (!sites.includes(view.site)) view.site = '';
    const list = shown(), focused = bar.contains(document.activeElement) ? document.activeElement.dataset.key : null;
    const redraw = change => { Object.assign(view, change); drawBar(); drawGrid(); };
    const filters = el('div', { class: 'creators-filters' },
      sites.length > 1 ? el('div', { class: 'lib-segment', role: 'group', 'aria-label': T('Site') }, ...['', ...sites].map(site =>
        el('button', { type: 'button', 'data-key': `site-${site}`, 'aria-pressed': String(view.site === site), onclick: () => redraw({ site }) }, site ? SITES[site] : T('All sites')))) : null,
      creators.length > 1 ? select(T('Order'), SORTS, view.order, order => redraw({ order })) : null);
    const chosen = view.picked ? creators.filter(creator => view.picked.has(creator.id)) : null;
    const some = chosen && chosen.length > 0;
    const group = chosen
      ? [el('span', { class: 'mg-hint', role: 'status' }, some ? Tn(chosen.length, '{count} creator chosen', '{count} creators chosen') : T('Choose creators')),
        button(T('Choose all'), () => redraw({ picked: new Set(list.map(creator => creator.id)) }), 'is-quiet'),
        ...(checkingAll ? [button(T('Stop checking'), stopCheckingAll)] : [button(T('Check them'), () => checkEach(checkable(chosen)), '', !checkable(chosen).length)]),
        waiting(chosen).length ? button(downloadText(waiting(chosen).flatMap(creator => creator.new.urls)), () => downloadNew(waiting(chosen)), 'is-new') : null,
        button(T('Check automatically'), () => setWatch(chosen, true), '', !some),
        button(T('Leave out of automatic checks'), () => setWatch(chosen, false), '', !some),
        button(T('Remove'), () => remove(chosen), 'is-danger', !some),
        button(T('Done'), () => redraw({ picked: null }), 'is-quiet')]
      : [...groupButtons(list, list.length === creators.length ? T('Check all') : T('Check these {count}', { count: checkable(list).length })),
        creators.length > 1 ? button(T('Choose several'), () => redraw({ picked: new Set() }), 'is-quiet') : null];
    bar.replaceChildren(filters, el('div', { class: 'creators-group' }, ...group.filter(Boolean)));
    if (focused) bar.querySelector(`[data-key="${focused}"]`)?.focus();
  }

  function drawGrid() {
    if (!grid) return;
    page.classList.toggle('is-empty', !creators.length);
    const list = shown();
    if (list.length) grid.replaceChildren(el('div', { class: 'creators-list' }, ...list.map(creator => card(creator, true))));
    else if (!loaded) grid.replaceChildren();
    else if (creators.length) grid.replaceChildren(el('div', { class: 'lib-empty' }, el('h3', {}, T('Nobody found')), el('p', {}, T('Try another word, or look on all sites.'))));
    else {
      grid.replaceChildren(el('div', { class: 'lib-empty' }, el('h3', {}, T('Nobody saved yet')),
        el('p', {}, T('Save the people you follow on Instagram, TikTok or YouTube, and get their new posts with one click. Paste the link of a profile above, or press "Save creator" after a download.'))));
    }
  }

  /** The note that someone is writing now. Its field is never replaced: the cursor and the words would be lost. */
  const writing = () => (document.activeElement?.matches('.creator-note') ? document.activeElement : null);
  const later = new WeakSet();

  /** Everything is drawn again as soon as the note is finished. */
  function loadAfterNote(field) {
    if (later.has(field)) return;
    later.add(field);
    field.addEventListener('blur', () => { later.delete(field); setTimeout(load, 300); }, { once: true });
  }

  function render() {
    const field = writing();
    if (field) { drawBar(); loadAfterNote(field); return; }
    drawShort();
    drawBar();
    drawGrid();
  }

  /** The cards of a creator: one on this screen, and one on the Download screen when they are among the first. */
  const copies = creator => [short, page].flatMap(place => [...place.querySelectorAll(`[data-id="${creator.id}"]`)]);

  /** Redraw one creator only, so a note being typed on another card is not lost. */
  function setState(creator, state) {
    if (state) states.set(creator.id, state); else states.delete(creator.id);
    const current = creators.find(row => row.id === creator.id) || creator;
    for (const old of copies(creator)) {
      const fresh = card(current, page.contains(old));
      if (old.contains(writing())) for (const part of ['.creator-state', '.creator-foot']) old.querySelector(part).replaceWith(fresh.querySelector(part));
      else old.replaceWith(fresh);
    }
    drawBar();
  }

  async function load() {
    const token = ++loadToken;
    try {
      const rows = await api('/api/creators');
      if (token !== loadToken) return;
      creators = rows;
      loaded = true;
      for (const creator of creators.filter(count)) { // An old "No new posts" would hide what was found since.
        const state = states.get(creator.id);
        if (state && !state.busy && !state.pending && !state.links) states.delete(creator.id);
      }
      render();
    } catch (error) {
      console.error('Could not load the saved creators', error);
    }
  }

  // ─── Actions ───
  const accepted = () => window.ensureNoticeAccepted('download_copyright');

  async function downloadPosts(creator, urls) {
    if (!(await accepted())) return;
    getPosts(creator, urls);
  }

  function getPosts(creator, urls) {
    creator.new = null;
    const links = window.queuePosts(urls, T('{posts} from {name}', { posts: newPosts(urls), name: label(creator) }), pictureUrl(creator));
    setState(creator, { text: T('Downloading {posts}. Follow it under Your downloads.', { posts: newPosts(urls) }), links });
  }

  /** One row in the download list for each creator, so each can be stopped or tried again. */
  async function downloadNew(list) {
    if (!(await accepted())) return;
    list.forEach(creator => getPosts(creator, creator.new.urls));
    render();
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
      creator.new = null;
      setState(creator, { text: T('Only posts from now on will count as new.') });
      render();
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
        if (!message.status) continue;
        states.get(creator.id).text = translateMessage(message.status);
        copies(creator).forEach(copy => { copy.querySelector('.creator-state').textContent = states.get(creator.id).text; });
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
    creator.new = creator.problem = null;
    setState(creator, { text: T('Looking for new posts…'), busy: true });
    try {
      const { urls, more, stopped } = await findPosts(creator, running);
      if (stopped) { setState(creator, { text: T('Stopped') }); return; }
      creator.last_checked = Date.now() / 1000;
      if (!urls.length) setState(creator, { text: T('No new posts') });
      else if (urls.length > ASK_ABOVE || more) {
        setState(creator, { text: foundText(urls, more), isNew: true, pending: urls, more });
      } else await downloadPosts(creator, urls);
    } catch (error) {
      if (error.name === 'AbortError') { setState(creator, { text: T('Stopped') }); return; }
      setState(creator, { text: error.message, bad: true, login: error.login });
    } finally {
      checks.delete(creator.id);
    }
    if (!creator.picture) fetchPicture(creator);
  }

  async function checkEach(list) {
    checkingAll = true;
    render();
    for (const creator of list) {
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

  async function remove(list) {
    const question = list.length === 1 ? T('Remove {name} from your creators? The files you downloaded stay.', { name: label(list[0]) })
      : Tn(list.length, 'Remove {count} creator from your list? The files you downloaded stay.', 'Remove {count} creators from your list? The files you downloaded stay.');
    if (!window.confirm(question)) return;
    try {
      for (const creator of list) {
        await api(`/api/creators/${creator.id}`, 'DELETE');
        states.delete(creator.id);
        view.picked?.delete(creator.id);
      }
    } catch (error) { window.showToast(T('Could not remove the creator'), error.message); }
    await load();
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

  /** Called when the Creators screen opens. */
  window.showCreators = () => load();

  /** Comes with every heartbeat, and changes when the app has checked a creator by itself. */
  window.creatorsVersion = fresh => {
    if (version !== null && version !== fresh) load();
    version = fresh;
  };

  buildPage();
  document.addEventListener('DOMContentLoaded', load);
})();
