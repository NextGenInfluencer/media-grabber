/* Library: one place to find everything the app has saved (downloads, exports, projects, history).
 * Fills #section-gallery of the main page. Another screen lets a person choose a saved file with
 * window.chooseSavedFile, which opens the same browser in a dialog. File data comes from
 * /api/gallery, projects from /api/captions and the save log from /api/history. */
(() => {
  'use strict';

  const PAGE = 60;
  const VIEWS = [['all', T('Everything')], ['creators', T('Creators')], ['downloads', T('Downloads')], ['made', T('Made here')],
    ['projects', T('Projects')], ['liked', T('Liked')], ['history', T('History')], ['removed', T('Hidden')]];
  /** The views that hold files, for choosing one. */
  const FILE_VIEWS = VIEWS.filter(([key]) => ['downloads', 'creators', 'made', 'liked'].includes(key));
  const POST_TYPES = [['', T('All posts')], ['reel', T('Reels')], ['photo', T('Photos')], ['carousel', T('Carousels')]];
  const POST_COUNTS = { reel: count => Tn(count, '{count} reel', '{count} reels'), photo: count => Tn(count, '{count} photo', '{count} photos'),
    carousel: count => Tn(count, '{count} carousel', '{count} carousels') };
  const FILE_TYPES = [['', T('All types')], ['video', T('Videos')], ['image', T('Photos')], ['audio', T('Audio')], ['frame', T('First frames')]];

  const SITE_ICONS = { Instagram: 'instagram', TikTok: 'tiktok', YouTube: 'youtube', Twitter: 'x-twitter', Pinterest: 'pinterest', Vimeo: 'vimeo-v' };
  const CREATORS_SHOWN = 8;
  const CREATOR_ORDERS = [['new', T('Newest downloads first')], ['name', T('By name')], ['posts', T('Most posts')]];
  const AT_ONCE = 40; // Files in one request to delete or move, so that the page can say how far it is.
  /** Posts of one creator saved together, such as a whole profile, share one card. Fewer stay on their own. */
  const STACK_POSTS = 4;
  const STACK_GAP = 6 * 3600; // Seconds without a new post after which a creator's next posts are another stack.

  // What the app has saved. Every browser on the page shows the same data.
  let most = 0; // How many files the app shows when there are more, else 0.
  let files = [], removed = [], people = new Map(), projects = [], entries = [], posters = new Map(), carousels = new Map();
  let newest = null, ready = false;

  // ─── Small helpers ───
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
  const icon = name => el('i', { class: `fa-solid ${name}`, 'aria-hidden': 'true' });
  const button = (label, onclick, extra = '', iconName = '') =>
    el('button', { type: 'button', class: `mg-btn ${extra}`, onclick }, iconName ? icon(iconName) : null, label);
  const toast = (title, message) => window.showToast?.(title, message);

  async function api(url, method = 'GET', body = undefined, look = null) {
    const response = await fetch(url, { method, cache: 'no-store',
      ...(body ? { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {}) });
    look?.(response);
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(translateMessage(data.error) || T('The app did not answer. Try again.'));
    return data;
  }

  function size(bytes) {
    if (!bytes) return '';
    const units = ['B', 'KB', 'MB', 'GB', 'TB'];
    const power = Math.min(units.length - 1, Math.floor(Math.log(bytes) / Math.log(1024)));
    return `${(bytes / 1024 ** power).toFixed(power > 1 ? 1 : 0)} ${units[power]}`;
  }
  const length = seconds => `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, '0')}`;

  function day(timestamp) {
    const date = new Date(timestamp * 1000), today = new Date();
    const days = Math.round((new Date(today).setHours(0, 0, 0, 0) - new Date(date).setHours(0, 0, 0, 0)) / 864e5);
    if (days < 1) return T('Today');
    if (days < 7) return T('Last 7 days');
    return date.toLocaleDateString(APP_LOCALE, { month: 'long', year: 'numeric' });
  }
  const when = timestamp => new Date(timestamp * 1000).toLocaleString(APP_LOCALE, { dateStyle: 'medium', timeStyle: 'short' });

  /** File names end in the post's id, which only the computer needs. */
  function cleanTitle(item) {
    const cut = item.title.lastIndexOf('_'), id = item.title.slice(cut + 1);
    if (cut < 1 || id.length < 4 || !(item.source_url || '').includes(id)) return item.title;
    return item.title.slice(0, cut).trim() || item.title;
  }
  const siteIcon = place => (SITE_ICONS[place] ? el('i', { class: `fa-brands fa-${SITE_ICONS[place]}`, title: place, role: 'img', 'aria-label': place }) : null);

  const separator = path => (path.includes('\\') ? '\\' : '/');
  const folderOf = path => path.slice(0, Math.max(path.lastIndexOf('/'), path.lastIndexOf('\\')));
  /** "Documents › Media Grabber › Exports": the end of a path, which is the part people recognise. */
  function trail(path, parts = 4) {
    return path.split(/[\\/]/).filter(Boolean).slice(-parts).join(' › ');
  }
  function commonFolder(paths) {
    if (!paths.length) return '';
    const mark = separator(paths[0]);
    let common = folderOf(paths[0]).split(mark);
    for (const path of paths) {
      const parts = folderOf(path).split(mark);
      let same = 0;
      while (same < common.length && common[same] === parts[same]) same += 1;
      common = common.slice(0, same);
    }
    return common.length > 1 ? common.join(mark) : '';
  }

  // ─── Actions on a file ───
  async function showInFolder(path) {
    try {
      const result = await api('/api/open_folder', 'POST', { path });
      if (result.missing) toast(T('File not found'), T('It was moved or deleted. This is the folder it was saved in.'));
    } catch (error) { toast(T('Could not open the folder'), error.message); }
  }
  async function openInPlayer(path) {
    try { await api('/api/open_file', 'POST', { path }); } catch (error) { toast(T('Could not open the file'), error.message); }
  }
  async function copyPath(path) {
    try { await navigator.clipboard.writeText(path); toast(T('Location copied'), path); } catch { toast(T('Location'), path); }
  }

  // ─── Sorting files into tiles ───
  const isDownload = item => item.category === 'download' || item.category === 'frame' || item.category === 'stock';
  const byName = (a, b) => a.name.localeCompare(b.name, undefined, { numeric: true });

  /** One tile per file, except that the slides of a carousel share one. */
  function toTiles(items) {
    const groups = new Map(), result = [];
    for (const item of items) {
      if (!item.group) { result.push([item]); continue; }
      const existing = groups.get(item.group);
      if (existing) existing.push(item);
      else { const tile = [item]; groups.set(item.group, tile); result.push(tile); }
    }
    groups.forEach(tile => tile.sort(byName));
    return result;
  }

  const savedAt = tile => Math.max(...tile.map(item => item.added));

  /** What the screen shows: tiles, and one ``{ creator, place, tiles, added }`` for each run of posts of the
   *  same creator that were saved together. ``tiles`` are newest first; downloads in between stay visible. */
  function toCards(tiles) {
    const running = new Map(), cards = [];
    for (const tile of tiles) {
      const [item] = tile, time = savedAt(tile);
      if (item.category !== 'download' || !item.uploader || item.type === 'audio') { cards.push(tile); continue; }
      const key = `${item.place}/${item.uploader}`;
      let run = running.get(key);
      if (!run || run.last - time > STACK_GAP) {
        run = { creator: item.uploader, place: item.place, tiles: [], added: time };
        running.set(key, run);
        cards.push(run);
      }
      run.tiles.push(tile);
      run.last = time;
    }
    if (!running.size) return cards;
    // Runs that are too short fall apart again, and each post goes back to its own place in time.
    return cards.flatMap(card => (card.tiles && card.tiles.length < STACK_POSTS ? card.tiles : [card]))
      .map(card => [card, card.tiles ? card.added : savedAt(card)]).sort((a, b) => b[1] - a[1]).map(([card]) => card);
  }

  /** The people behind downloads: ``{ name, place, items, saved }``. ``saved`` is their card on the Creators screen, if any. */
  function toCreators(items, saved = new Map()) {
    const found = new Map();
    for (const item of items) {
      if (item.category !== 'download' || !item.uploader) continue;
      const key = `${item.place}/${item.uploader}`;
      if (!found.has(key)) found.set(key, { name: item.uploader, place: item.place, items: [], saved: saved.get(item.creator_id) || null });
      found.get(key).items.push(item);
    }
    return [...found.values()]; // Files arrive newest first, so creators do too.
  }

  /** Those that fit what was typed: every word is in the name, the username, the site or the note. */
  function findCreators(creators, query, order = 'new') {
    const words = query.toLowerCase().split(/\s+/).filter(Boolean);
    const list = creators.filter(({ name, place, saved }) => {
      const text = `${name} ${place} ${saved ? `@${saved.handle} ${saved.note}` : ''}`.toLowerCase();
      return words.every(word => text.includes(word));
    });
    if (order === 'name') list.sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }));
    if (order === 'posts') list.sort((a, b) => toTiles(b.items).length - toTiles(a.items).length);
    return list;
  }

  /** Whether all, some or none of a tile's files are picked, as ``aria-pressed`` says it. */
  function pressed(items, picked) {
    const count = items.filter(item => picked.has(item.full_path)).length;
    return !count ? 'false' : count === items.length ? 'true' : 'mixed';
  }

  /** A click while picking. ``groups`` are the files of each tile on the screen, ``from`` a file of the tile clicked before.
   *  With Shift, everything from there to this tile is picked. */
  function pickTile(groups, index, picked, from = '', shift = false) {
    const start = shift ? groups.findIndex(items => items.some(item => item.full_path === from)) : -1;
    if (start >= 0) {
      groups.slice(Math.min(start, index), Math.max(start, index) + 1).flat().forEach(item => picked.set(item.full_path, item));
      return;
    }
    const all = pressed(groups[index], picked) === 'true';
    groups[index].forEach(item => (all ? picked.delete(item.full_path) : picked.set(item.full_path, item)));
  }

  const counted = (items, key) => {
    const counts = new Map();
    items.forEach(item => { if (item[key]) counts.set(item[key], (counts.get(item[key]) || 0) + 1); });
    return [...counts].sort((a, b) => a[0].localeCompare(b[0]));
  };

  function picture(item) {
    if (item.type === 'image') return el('img', { src: item.url, alt: '', loading: 'lazy' });
    if (item.type === 'audio') return el('span', { class: 'lib-audio' }, icon('fa-music'));
    const poster = posters.get(item.full_path);
    if (poster) return el('img', { src: poster, alt: '', loading: 'lazy' });
    return el('video', { src: `${item.url}#t=0.5`, preload: 'metadata', muted: true, playsInline: true, tabindex: '-1' });
  }
  /** A still picture shows at once; a video without one has to be opened first. */
  const hasStill = item => item.type === 'image' || posters.has(item.full_path);
  const face = creator => el('span', { class: 'lib-face' }, picture(creator.items.find(hasStill) || creator.items[0]));
  /** The person's own profile picture, where the app has one. */
  const portrait = creator => (creator.saved?.picture ? el('span', { class: 'lib-face' },
    el('img', { src: `/api/creators/${creator.saved.id}/picture?v=${creator.saved.picture}`, alt: '', loading: 'lazy' })) : face(creator));
  const postCount = count => Tn(count, '{count} post', '{count} posts');
  const posts = items => postCount(toTiles(items).length);

  function empty(title, text, action) {
    return el('div', { class: 'lib-empty' }, el('h3', {}, title), el('p', {}, text), action);
  }

  // ─── Loading ───
  /** Read what is saved. Asked again before the answer is in, the later answer counts for both. */
  const CREATORS_WAIT = 300; // milliseconds
  function fetchSaved() {
    const request = (async () => {
      // With many creators and a long history their list takes long, so the files don't wait for it.
      let full = 0;
      const creators = api('/api/creators').then(list => {
        if (newest !== request) return false;
        people = new Map(list.map(creator => [creator.id, creator]));
        return true;
      }).catch(() => false);
      const [gallery, captions, history] = await Promise.allSettled([api('/api/gallery?removed=1', 'GET', undefined, answer => { full = Number(answer.headers.get('X-Library-Full')); }), api('/api/captions'), api('/api/history')]);
      const inTime = await Promise.race([creators, new Promise(done => setTimeout(done, CREATORS_WAIT, null))]);
      if (newest !== request) return newest;
      if (gallery.status === 'rejected') throw gallery.reason;
      const everything = gallery.value.sort((a, b) => b.added - a.added); // Newest in the library first.
      files = everything.filter(item => !item.removed);
      removed = everything.filter(item => item.removed);
      most = full;
      projects = captions.status === 'fulfilled' ? captions.value : [];
      entries = history.status === 'fulfilled' ? history.value : [];
      posters = new Map();
      carousels = new Map();
      const frames = new Map(everything.filter(item => item.category === 'frame').map(item => [item.full_path, item.url]));
      for (const item of everything) {
        if (item.group) carousels.set(item.group, [...(carousels.get(item.group) || []), item]);
        if (item.type !== 'video') continue;
        const mark = separator(item.full_path), folder = folderOf(item.full_path);
        const name = `${item.full_path.slice(folder.length + 1).replace(/\.[^.]+$/, '')}_first_frame.png`;
        const poster = frames.get(`${folder}${mark}Details${mark}${name}`) || frames.get(`${folder}${mark}${name}`);
        if (poster) posters.set(item.full_path, poster);
      }
      carousels.forEach(slides => slides.sort(byName));
      ready = true;
      return { later: inTime === null ? creators : null };
    })();
    newest = request;
    return request;
  }

  // ─── A browser of saved files ───
  /** Fills ``root`` with tabs, search, filters and files. With ``choose``, a click on a file hands it
   *  over instead of opening its details: that is how another screen lets a person pick a file. */
  function createBrowser(root, { views = VIEWS, choose = null } = {}) {
    const PLAIN_LISTS = ['projects', 'history']; // Views without files to pick.
    let pickedFrom = null; // The list that the picked files are on.
    let picked = null; // While several files are picked: the files so far, by their path.
    let kinds = null; // The types of file that may be chosen, such as only songs. Nothing means every type.
    const state = { view: views[0][0], query: '', place: '', creator: '', post: '', type: '', order: 'new', stack: null };
    let tiles = [], shown = PAGE, open = null, details = null, loadToken = 0;
    let matching = [], cells = [], lastPicked = '', busy = ''; // For picking: files that fit the filters, tiles on the screen, what runs now.
    let wanted = ''; // The folder of a creator to open with the next load.

    const search = el('input', { type: 'search', class: 'mg-input', placeholder: T('Search by name or creator'), autofocus: Boolean(choose),
      'aria-label': choose ? T('Search your saved files') : T('Search the library'),
      oninput: event => { state.query = event.target.value.trim(); shown = PAGE; render(); } });
    const tabs = views.map(([key, label]) => el('button', { type: 'button', class: 'lib-tab', 'data-view': key,
      onclick: () => { reset(key); render(); } }, label));
    const crowd = el('div', { class: 'lib-people' });
    const filters = el('div', { class: 'lib-filters' });
    const where = el('div', { class: 'lib-where' });
    const results = el('div');
    const bar = el('div', { class: 'lib-bar' }, filters, where);
    const notice = el('div', { class: 'lib-notice', role: 'alert' });
    root.append(
      el('div', { class: 'lib-top' },
        el('div', { class: 'lib-tabs', role: 'group', 'aria-label': T('What to show') }, ...tabs),
        el('label', { class: 'lib-search' }, icon('fa-magnifying-glass'), search)),
      crowd,
      bar, notice, results);
    if (!choose) {
      root.addEventListener('keydown', event => { if (event.key === 'Escape' && picked && !busy) stopPicking(); });
    }

    async function setLiked(item, liked) {
      try {
        await api('/api/gallery/like', 'POST', { path: item.full_path, liked });
        item.liked = liked;
        render();
      } catch (error) { toast(T('Could not save the like'), error.message); }
    }

    // ─── Filtering ───
    function reset(view) {
      Object.assign(state, { view, place: '', creator: '', post: '', type: '', stack: null, back: null });
      shown = PAGE;
      if (!choose && (PLAIN_LISTS.includes(view) || pool() !== pickedFrom)) picked = null;
    }

    /** The files a view is about: everything, or what was taken off the list. */
    const pool = () => (state.view === 'removed' ? removed : files);
    const overview = () => state.view === 'creators' && !state.creator;

    const fileTypes = () => (kinds ? FILE_TYPES.filter(([key]) => !key || kinds.includes(key)) : FILE_TYPES);

    function inView(item) {
      if (kinds && !(kinds.includes(item.type) && item.category !== 'frame')) return false;
      if (state.view === 'downloads') return isDownload(item);
      if (state.view === 'creators') return item.category === 'download' && Boolean(item.uploader);
      if (state.view === 'made') return item.category === 'export';
      if (state.view === 'liked') return item.liked;
      return true;
    }

    function matches(item, ignore = '') {
      if (!inView(item) || state.stack && !state.stack.paths.has(item.full_path)) return false;
      // Automatic first frames repeat every video, so they only show when asked for (or liked).
      if (state.type === 'frame' ? item.category !== 'frame' : item.category === 'frame' && !(state.view === 'liked')) return false;
      if (state.type && state.type !== 'frame' && item.type !== state.type) return false;
      if (state.place && ignore !== 'place' && item.place !== state.place) return false;
      if (state.creator && ignore !== 'creator' && item.uploader !== state.creator) return false;
      if (state.post && item.post_type !== state.post) return false;
      if (!state.query) return true;
      const text = `${item.title} ${item.name} ${item.uploader || ''} ${item.place}`.toLowerCase();
      return state.query.toLowerCase().split(/\s+/).every(word => text.includes(word));
    }

    // ─── Building the screen ───
    function select(label, key, options) {
      const node = el('select', { class: 'mg-select', 'aria-label': label,
        onchange: event => {
          state[key] = event.target.value;
          if (key === 'place') { state.post = ''; state.type = ''; }
          shown = PAGE; render();
        } }, ...options.map(([value, text]) => el('option', { value }, text)));
      node.value = state[key];
      return node;
    }

    function renderFilters() {
      const focused = filters.contains(document.activeElement) ? document.activeElement.getAttribute('aria-label') : '';
      filters.replaceChildren();
      if (PLAIN_LISTS.includes(state.view)) return;
      if (state.view === 'downloads' || state.view === 'creators') {
        if (!state.creator && !state.stack) {
          const places = counted(pool().filter(item => matches(item, 'place')), 'place');
          filters.append(select(T('Site'), 'place', [['', T('All sites')], ...places.map(([name]) => [name, translateMessage(name)])]));
        }
        if (overview()) { filters.append(select(T('Order'), 'order', CREATOR_ORDERS)); return refocus(focused); }
        if (state.place === 'Instagram' && (state.post || pool().some(item => item.post_type && matches(item)))) {
          filters.append(el('div', { class: 'lib-segment', role: 'group', 'aria-label': T('Kind of post') },
            ...POST_TYPES.map(([key, label]) => el('button', { type: 'button', 'aria-pressed': String(state.post === key),
              onclick: () => { state.post = key; shown = PAGE; render(); } }, label))));
        }
      } else if (state.view === 'made') {
        const places = counted(pool().filter(item => matches(item, 'place')), 'place');
        filters.append(select(T('Made with'), 'place', [['', T('All tools')], ...places.map(([name]) => [name, translateMessage(name)])]));
      }
      const types = fileTypes().filter(([key]) => state.view !== 'made' || key !== 'frame');
      if (!filters.querySelector('.lib-segment') && types.length > 2) filters.append(select(T('File type'), 'type', types));
      refocus(focused);
    }
    const refocus = label => { if (label) [...filters.children].find(node => node.getAttribute('aria-label') === label)?.focus(); };

    // ─── Creators ───
    const creatorList = () => toCreators(files.filter(item => (!state.place || item.place === state.place) && (!kinds || kinds.includes(item.type))), people);

    function openCreator(creator) {
      const back = overview() ? { shown, top: scroller().scrollTop, query: state.query, place: state.place } : null;
      Object.assign(state, { view: 'creators', creator: creator.name, place: creator.place, post: '', type: '', query: '', back });
      search.value = '';
      shown = PAGE;
      render();
      scroller().scrollTop = 0;
      crowd.querySelector('button')?.focus({ preventScroll: true });
    }

    function closeCreator() {
      const { back } = state;
      reset('creators');
      if (back) Object.assign(state, { query: back.query, place: back.place, back: null });
      search.value = state.query;
      shown = back?.shown || PAGE;
      render();
      scroller().scrollTop = back?.top || 0;
    }

    function renderCreators() {
      crowd.replaceChildren();
      if (state.stack) return renderStackHead();
      if (state.creator) {
        const creator = creatorList().find(entry => entry.name === state.creator);
        if (!creator) return;
        const kinds = Object.entries(POST_COUNTS).map(([key, words]) => {
          const count = toTiles(creator.items.filter(item => item.post_type === key)).length;
          return count ? words(count) : '';
        }).filter(Boolean);
        crowd.append(el('div', { class: 'lib-creator' }, portrait(creator),
          el('div', { class: 'lib-creator-text' }, el('h2', {}, creator.name),
            el('p', {}, siteIcon(creator.place), [creator.place, ...(kinds.length ? kinds : [posts(creator.items)])].join(' · ')),
            creator.saved?.note ? el('p', { class: 'lib-note' }, creator.saved.note) : null),
          button(T('All creators'), closeCreator, 'is-quiet', 'fa-arrow-left')));
        return;
      }
      if (state.view !== 'downloads' || state.query || state.type) return;
      const creators = creatorList();
      if (creators.length < 2) return;
      const visible = creators.slice(0, CREATORS_SHOWN);
      crowd.append(el('div', { class: 'lib-creators' }, ...visible.map(creator => el('button', { type: 'button', class: 'lib-creator-card',
        onclick: () => openCreator(creator) },
        face(creator), el('span', { class: 'lib-creator-text' }, el('strong', { title: creator.name }, creator.name),
          el('span', {}, siteIcon(creator.place), posts(creator.items)))))));
      if (creators.length > visible.length) {
        crowd.append(button(T('Show all {count} creators', { count: creators.length }), () => { const { place } = state; reset('creators'); state.place = place; render(); scroller().scrollTop = 0; }, 'is-quiet is-small'));
      }
    }

    // ─── Posts that were saved together ───
    const scroller = () => root.closest('.screen, .mg-dialog-body');

    function openStack(card) {
      const items = card.tiles.flat();
      state.stack = { creator: card.creator, place: card.place, added: card.added, items, paths: new Set(items.map(item => item.full_path)),
        back: { shown, top: scroller().scrollTop } };
      shown = PAGE;
      render();
      scroller().scrollTop = 0;
      crowd.querySelector('button')?.focus({ preventScroll: true });
    }

    function closeStack() {
      const { shown: before, top } = state.stack.back;
      state.stack = null;
      shown = before;
      render();
      scroller().scrollTop = top;
    }

    function renderStackHead() {
      const { stack } = state, items = pool().filter(item => stack.paths.has(item.full_path));
      const everything = files.filter(item => item.category === 'download' && item.uploader === stack.creator && item.place === stack.place);
      crowd.append(el('div', { class: 'lib-creator' }, face({ items: items.length ? items : stack.items }),
        el('div', { class: 'lib-creator-text' }, el('h2', {}, stack.creator),
          el('p', {}, siteIcon(stack.place), `${posts(items)} · ${T('Saved {date}', { date: when(stack.added) })}`)),
        everything.length > items.length ? button(T('All {posts}', { posts: posts(everything) }), () => {
          reset('creators'); Object.assign(state, { creator: stack.creator, place: stack.place }); render();
        }, 'is-quiet') : null,
        button(T('Back'), closeStack, 'is-quiet', 'fa-arrow-left')));
    }

    /** A pile of pictures that stands for many posts: posts saved together, or everything of one creator. */
    function pile(card, { label, open: openPile, from, name = card.creator }) {
      const items = card.tiles.flat(), count = card.tiles.length, covers = card.tiles.map(tile => tile[0]);
      const shownCovers = [...covers.filter(hasStill), ...covers.filter(item => !hasStill(item))].slice(0, STACK_POSTS);
      return el('div', { class: 'lib-tile lib-stack' },
        thumb(items, { choosing: T('Choose {posts} by {name}', { posts: postCount(count), name }), opening: label, open: openPile },
          el('span', { class: 'lib-pile' }, ...shownCovers.map(picture)),
          el('span', { class: 'lib-mark' }, icon('fa-images'), String(count))),
        choose ? null : el('div', { class: 'lib-acts' }, picked
          ? el('button', { type: 'button', class: 'lib-act', title: T('Look inside'), 'aria-label': label, onclick: openPile }, icon('fa-up-right-and-down-left-from-center'))
          : el('button', { type: 'button', class: 'lib-act', title: T('Show in folder'),
            'aria-label': T('Show the posts by {name} in their folder', { name }),
            onclick: () => showInFolder(commonFolder(items.map(item => item.full_path))) }, icon('fa-folder-open'))),
        el('div', { class: 'lib-name', title: name }, name),
        el('div', { class: 'lib-from' }, siteIcon(card.place), el('span', {}, from)));
    }

    const stackTile = card => pile(card, { label: T('Open {posts} by {name}', { posts: postCount(card.tiles.length), name: card.creator }),
      open: () => openStack(card), from: postCount(card.tiles.length) });

    function creatorTile(creator) {
      const list = toTiles(creator.items), count = postCount(list.length);
      const node = pile({ creator: creator.name, place: creator.place, tiles: list }, {
        label: T('Open {posts} by {name}', { posts: count, name: creator.name }), open: () => openCreator(creator), from: count });
      if (creator.saved?.picture) node.querySelector('.lib-name').prepend(portrait(creator));
      if (creator.saved?.note) node.append(el('div', { class: 'lib-from lib-note', title: creator.saved.note }, el('span', {}, creator.saved.note)));
      return node;
    }

    // ─── Picking several files ───
    /** The picture of a tile. While files are picked, a click picks its ``items`` instead of opening them. */
    function thumb(items, { choosing, opening, open: openIt }, ...children) {
      const selecting = !choose && picked, index = cells.length;
      const node = el('button', { type: 'button', class: 'lib-thumb', 'aria-label': selecting ? choosing : opening,
        'aria-pressed': selecting ? pressed(items, picked) : null,
        onclick: event => {
          if (choose || !picked && !event.ctrlKey && !event.metaKey && !(event.shiftKey && lastPicked)) return openIt();
          if (!picked) startPicking(false);
          pickTile(cells.map(cell => cell.items), index, picked, lastPicked, event.shiftKey);
          lastPicked = items[0].full_path;
          if (selecting) return showPicked();
          render();
          return cells[index]?.node.focus({ preventScroll: true });
        } }, ...children);
      cells.push({ items, node });
      return node;
    }

    function startPicking(draw = true) {
      picked = new Map();
      pickedFrom = pool();
      lastPicked = '';
      notice.replaceChildren();
      if (!draw) return;
      render();
      where.querySelector('button')?.focus({ preventScroll: true });
    }

    function stopPicking() {
      picked = null;
      lastPicked = '';
      notice.replaceChildren();
      render();
      where.querySelector('.lib-select')?.focus({ preventScroll: true });
    }

    function showPicked() {
      cells.forEach(({ items, node }) => node.setAttribute('aria-pressed', pressed(items, picked)));
      renderPickBar();
    }

    /** "12 files chosen · 340 MB", and how many of them the filters hide now. */
    function pickedText(list) {
      if (!list.length) return T('Click the files you want. Shift and click picks everything in between.');
      const hidden = outOfSight(list);
      return [Tn(list.length, '{count} file chosen', '{count} files chosen'), size(list.reduce((sum, item) => sum + item.size, 0)),
        hidden ? T('{count} not shown here', { count: hidden }) : ''].filter(Boolean).join(' · ');
    }

    /** How many of these files the filters hide now. */
    function outOfSight(list) {
      const here = new Set(matching.map(item => item.full_path));
      return list.filter(item => !here.has(item.full_path)).length;
    }

    function renderPickBar() {
      const list = [...picked.values()], all = matching.length > 0 && matching.every(item => picked.has(item.full_path));
      const key = where.contains(document.activeElement) ? document.activeElement.dataset.key : '';
      const act = (name, label, onclick, extra = 'is-quiet', off = !list.length) => {
        const node = button(label, onclick, `${extra} is-small`);
        node.dataset.key = name;
        node.disabled = Boolean(busy) || off;
        return node;
      };
      where.replaceChildren(el('span', { role: 'status' }, busy || pickedText(list)),
        act('all', all ? T('Select none') : T('Select all'), () => {
          matching.forEach(item => (all ? picked.delete(item.full_path) : picked.set(item.full_path, item)));
          showPicked();
        }, 'is-quiet', !matching.length),
        state.view === 'removed' ? act('back', T('Show in Library again'), () => putBack(list), '') : act('move', T('Move'), () => askWhere(list), ''),
        act('delete', T('Delete'), () => askDelete(list), 'is-danger'),
        act('done', T('Done'), stopPicking, 'is-quiet', false));
      if (key) where.querySelector(`[data-key="${key}"]`)?.focus({ preventScroll: true });
    }

    function renderWhere(items) {
      where.replaceChildren();
      bar.classList.toggle('is-picking', Boolean(!choose && picked));
      if (!choose && picked) return renderPickBar();
      if (choose) return; // Where a file is kept matters once it is opened, not while picking one.
      if (state.view === 'history') {
        where.append(el('span', {}, T('Everything the app saved, newest first.')));
        if (entries.length) where.append(button(T('Clear history'), clearHistory, 'is-quiet is-small'));
        return;
      }
      if (state.view === 'projects') {
        where.append(el('span', {}, T('Captions Studio projects are saved as you work. Open one to keep editing.')));
        return;
      }
      const folder = commonFolder(items.map(item => item.full_path));
      if (!items.length) return;
      if (most) where.append(el('span', { class: 'is-bad' }, T('The Library shows {count} files and leaves out the rest. Move some to another folder to see the others.', { count: most.toLocaleString(APP_LOCALE) })));
      where.append(el('span', { title: folder }, state.view === 'removed' ? T('Not in the Library any more. The files are still in their folders.') : folder ? trail(folder, 3) : ''),
        button(T('Select'), () => startPicking(), 'is-small lib-select', 'fa-check'),
        button(T('Open folder'), () => showInFolder(folder), 'is-small', 'fa-folder-open'));
    }

    function fileTile(tile) {
      const item = tile[0], slides = tile.length > 1 ? tile.length : 0;
      const title = slides || item.post_type === 'carousel' ? T('Carousel') : cleanTitle(item);
      const from = item.uploader && isDownload(item) ? item.uploader : translateMessage(item.place);
      // While choosing, every slide of a carousel is a tile of its own and says which slide it is.
      const carousel = choose && carousels.get(item.group)?.length > 1 ? carousels.get(item.group) : null;
      const slide = carousel ? T('{number} of {total}', { number: carousel.indexOf(item) + 1, total: carousel.length }) : '';
      const playable = item.type === 'video' && !slides;
      const mark = [playable ? icon('fa-play') : slides || carousel ? icon('fa-images') : null, slides ? String(slides) : slide];
      const inner = [picture(item), mark.some(Boolean) ? el('span', { class: 'lib-mark' }, ...mark) : null];
      return el('div', { class: 'lib-tile' },
        choose ? el('button', { type: 'button', class: 'lib-thumb', 'aria-pressed': picked ? String(picked.has(item.full_path)) : null, 'aria-label': T('Choose {name}', { name: slide ? `${title}, ${slide}` : title }),
          onclick: event => choose(item, event.currentTarget) }, ...inner)
          : thumb(tile, { choosing: T('Choose {name}', { name: title }), opening: T('Open {name}', { name: title }), open: () => openDetails(tile, 0) }, ...inner),
        choose || picked ? null : el('div', { class: 'lib-acts' },
          slides ? null : el('button', { type: 'button', class: 'lib-act', title: T('Edit in Media Tools'), 'aria-label': T('Edit {name} in Media Tools', { name: title }),
            onclick: () => window.editInMediaTools(item) }, icon('fa-scissors')),
          el('button', { type: 'button', class: 'lib-act', title: T('Show in folder'), 'aria-label': T('Show {name} in its folder', { name: title }),
            onclick: () => showInFolder(item.full_path) }, icon('fa-folder-open')),
          el('button', { type: 'button', class: `lib-act${item.liked ? ' is-on' : ''}`, title: item.liked ? T('Remove like') : T('Like'),
            'aria-label': item.liked ? T('Remove like from {name}', { name: title }) : T('Like {name}', { name: title }), onclick: () => setLiked(item, !item.liked) }, icon('fa-heart'))),
        el('div', { class: 'lib-name', title: item.name }, title),
        wall() ? null : el('div', { class: 'lib-from' }, isDownload(item) ? siteIcon(item.place) : null, el('span', { title: from }, from)));
    }

    // ─── Songs while choosing one: a list to listen through ───
    const listen = choose ? new Audio() : null;
    let heard = '', listenButtons = new Map();
    function showListening() {
      listenButtons.forEach((node, path) => {
        const on = path === heard;
        node.firstChild.className = `fa-solid ${on ? 'fa-pause' : 'fa-play'}`;
        node.setAttribute('aria-pressed', String(on));
      });
    }
    function stopListening() { listen?.pause(); heard = ''; showListening(); }
    function listenTo(item) {
      const again = heard === item.full_path;
      stopListening();
      if (again) return;
      heard = item.full_path;
      listen.src = item.url;
      listen.play().catch(() => { if (heard === item.full_path) { stopListening(); toast(T('This song could not be played'), item.name); } });
      showListening();
    }
    if (listen) listen.onended = stopListening;

    function songRow([item]) {
      const title = cleanTitle(item), from = item.uploader && isDownload(item) ? item.uploader : translateMessage(item.place);
      const play = el('button', { type: 'button', class: 'mg-btn is-icon', 'aria-label': T('Listen to {name}', { name: title }), onclick: () => listenTo(item) }, icon('fa-play'));
      listenButtons.set(item.full_path, play);
      return el('div', { class: 'lib-row lib-song' }, play,
        el('button', { type: 'button', class: 'lib-row-main', 'aria-pressed': picked ? String(picked.has(item.full_path)) : null,
          'aria-label': T('Choose {name}', { name: title }), onclick: event => choose(item, event.currentTarget) },
          el('span', { class: 'lib-name', title: item.name }, title),
          el('span', { class: 'lib-from' }, isDownload(item) ? siteIcon(item.place) : null, el('span', {}, from))));
    }

    const clearFilters = () => button(T('Clear search and filters'), () => {
      reset(state.view); state.query = ''; search.value = ''; render();
    });

    function nothingHere() {
      if (overview() && !files.some(inView)) {
        return empty(T('Nobody here yet'), T('Everyone you download from gets a card here, with all their posts in one place.'));
      }
      if (state.query || state.place || state.creator || state.post || state.type || state.stack) {
        return empty(T('Nothing matches'), T('Try fewer words, or clear the filters.'), clearFilters());
      }
      if (state.view === 'liked') {
        return empty(T('No liked files yet'), choose ? T('Press the heart on a file in Library to find it here.') : T('Press the heart on any file to keep it here.'));
      }
      if (state.view === 'made') return empty(T('Nothing made yet'), T('Videos from Captions Studio and Media Tools, cleaned files and grabbed frames appear here.'));
      return empty(T('Nothing saved yet'), T('Your downloads appear here as soon as they finish.'),
        window.switchTab ? button(T('Go to Download'), () => { root.closest('dialog')?.close(); window.switchTab('downloader'); }, 'is-main')
          : el('a', { class: 'mg-btn is-main', href: '/#downloader' }, T('Go to Download')));
    }

    const wall = () => Boolean(state.creator || state.stack);

    /** Append items under date headings, a page at a time. */
    function fill(list, timeOf, make, gridClass) {
      results.replaceChildren();
      let heading = '', grid = null;
      list.slice(0, shown).forEach(entry => {
        // One creator's posts read best as a single wall, without gaps between dates.
        const label = wall() ? T('Posts') : day(timeOf(entry));
        if (label !== heading) {
          heading = label;
          grid = el('div', { class: gridClass });
          if (!wall()) results.append(el('h3', { class: 'lib-day' }, label));
          results.append(grid);
        }
        grid.append(make(entry));
      });
      results.append(...more(list));
    }

    const more = list => (list.length > shown ? [el('div', { class: 'lib-more' },
      button(T('Show more ({count} left)', { count: list.length - shown }), () => { shown += PAGE; render(); }))] : []);

    function render() {
      if (state.view === 'removed' && !removed.length) reset('all');
      tabs.forEach(choice => {
        choice.setAttribute('aria-pressed', String(choice.dataset.view === state.view));
        choice.hidden = choice.dataset.view === 'removed' && !removed.length;
      });
      cells = [];
      renderCreators();
      renderFilters();
      if (state.view === 'projects') { renderWhere([]); return renderProjects(); }
      if (state.view === 'history') { renderWhere([]); return renderHistory(); }
      if (overview()) return renderOverview();
      const items = matching = pool().filter(item => matches(item));
      tiles = toTiles(items);
      if (choose) tiles = tiles.flat().map(item => [item]);
      renderWhere(items);
      if (!tiles.length) return results.replaceChildren(nothingHere());
      if (choose && state.type === 'audio') { listenButtons = new Map(); fill(tiles, savedAt, songRow, 'lib-list'); return showListening(); }
      if (wall()) tiles.sort((a, b) => b[0].timestamp - a[0].timestamp); // In the order they were posted, where the file knows.
      // Someone who searches, or looks through what they liked, wants the files themselves.
      const stacked = !choose && !wall() && !state.query && (state.view === 'all' || state.view === 'downloads');
      const cards = stacked ? toCards(tiles) : tiles;
      if (stacked) tiles = cards.filter(card => !card.tiles); // Previous and next in the details skip a stack.
      fill(cards, card => (card.tiles ? card.added : savedAt(card)), card => (card.tiles ? stackTile(card) : fileTile(card)), 'lib-grid');
    }

    /** One card for each person, with everything that was downloaded from them, whatever day it was. */
    function renderOverview() {
      const list = findCreators(creatorList(), state.query, state.order);
      matching = list.flatMap(creator => creator.items);
      renderWhere(matching);
      if (!list.length) return results.replaceChildren(nothingHere());
      results.replaceChildren(el('div', { class: 'lib-grid' }, ...list.slice(0, shown).map(creatorTile)), ...more(list));
    }

    const found = text => state.query.toLowerCase().split(/\s+/).every(word => text.toLowerCase().includes(word));

    function renderProjects() {
      const list = projects.filter(project => found(project.name));
      if (!list.length) {
        return results.replaceChildren(state.query ? empty(T('Nothing matches'), T('Try fewer words.'), clearFilters())
          : empty(T('No projects yet'), T('Add captions to a video in Captions Studio and the project is kept here.'),
            el('a', { class: 'mg-btn is-main', href: '/captions' }, T('Open Captions Studio'))));
      }
      fill(list, project => project.updated, project => {
        const name = project.name.replace(/\.(mp4|mov|mkv|webm|avi|m4v|mp3|wav|m4a|flac|ogg)$/i, '');
        const facts = [project.duration ? length(project.duration) : '', Tn(project.lines || 0, '{count} caption', '{count} captions'),
          project.last_export_path ? T('Exported') : ''].filter(Boolean).join(' · ');
        return el('div', { class: 'lib-tile' },
          el('a', { class: 'lib-thumb', href: `/captions?project=${encodeURIComponent(project.id)}`, 'aria-label': T('Open project {name}', { name }) },
            el('video', { src: `/api/captions/${encodeURIComponent(project.id)}/media/preview.mp4#t=0.5`, preload: 'metadata', muted: true, playsInline: true, tabindex: '-1' })),
          project.last_export_path ? el('div', { class: 'lib-acts' }, el('button', { type: 'button', class: 'lib-act', title: T('Show the exported video in its folder'),
            'aria-label': T('Show the exported video of {name} in its folder', { name }), onclick: () => showInFolder(project.last_export_path) }, icon('fa-folder-open'))) : null,
          el('div', { class: 'lib-name', title: name }, name),
          el('div', { class: 'lib-from' }, el('span', { title: when(project.updated) }, facts)));
      }, 'lib-grid');
    }

    function renderHistory() {
      const list = entries.filter(entry => found(`${entry.title || ''} ${entry.uploader || ''} ${entry.platform || ''} ${entry.url || ''}`));
      if (!list.length) {
        return results.replaceChildren(state.query ? empty(T('Nothing matches'), T('Try fewer words.'), clearFilters())
          : empty(T('No history yet'), T('Every download and export is listed here, with where it was saved.')));
      }
      const saved = new Map(files.map(item => [item.full_path, item]));
      fill(list, entry => entry.timestamp || 0, entry => {
        const item = entry.exists ? saved.get(entry.file_path) : null;
        const title = cleanTitle({ title: entry.title || T('Untitled'), source_url: entry.url });
        const from = [entry.uploader && entry.uploader !== 'Unknown' ? entry.uploader : '', translateMessage(entry.platform)].filter(Boolean).join(' · ');
        return el('div', { class: 'lib-row' },
          el('span', { class: 'lib-row-thumb' }, item ? picture(item) : null),
          el('div', { class: 'lib-row-main' },
            el('div', { class: 'lib-name', title: entry.title || '' }, title),
            el('div', { class: 'lib-from' }, el('span', { title: entry.file_path || '' },
              `${from} · ${when(entry.timestamp || 0)}`, entry.file_path && entry.exists ? ` · ${trail(folderOf(entry.file_path), 2)}` : ''))),
          entry.exists ? null : el('span', { class: 'lib-gone' }, T('Moved or deleted')),
          /^https?:\/\//.test(entry.url || '') ? el('a', { class: 'mg-btn is-quiet is-small', href: entry.url, target: '_blank', rel: 'noreferrer' }, T('Original post')) : null,
          entry.exists ? button(T('Show in folder'), () => showInFolder(entry.file_path), 'is-small', 'fa-folder-open') : null,
          el('button', { type: 'button', class: 'mg-btn is-quiet is-small is-icon', title: T('Remove from history. The file is kept.'),
            'aria-label': T('Remove {name} from history', { name: title }), onclick: () => forget(entry) }, icon('fa-xmark')));
      }, 'lib-list');
    }

    async function forget(entry) {
      try {
        await api(`/api/history/${encodeURIComponent(entry.id)}`, 'DELETE');
        entries = entries.filter(other => other !== entry);
        render();
      } catch (error) { toast(T('Could not change the history'), error.message); }
    }
    async function clearHistory() {
      if (!window.confirm(T('Clear the whole history? Your files are kept.'))) return;
      try { await api('/api/history', 'DELETE'); entries = []; render(); } catch (error) { toast(T('Could not clear the history'), error.message); }
    }

    // ─── Details of one file ───
    function dialog() {
      if (details) return details;
      const node = details = el('dialog', { class: 'mg-dialog is-wide lib-dialog', id: 'libraryDialog', 'aria-labelledby': 'libraryDialogTitle',
        onclick: event => { if (event.target === node) node.close(); },
        onclose: () => { open = null; node.replaceChildren(); },
        onkeydown: event => {
          if (event.target.closest('video, audio')) return;
          if (event.key === 'ArrowLeft') step(-1);
          if (event.key === 'ArrowRight') step(1);
        } });
      document.body.append(node);
      return node;
    }

    function step(direction) {
      if (!open) return;
      const slide = open.slide + direction;
      if (open.tile[slide]) return openDetails(open.tile, slide);
      const next = tiles[tiles.indexOf(open.tile) + direction];
      if (next) openDetails(next, direction > 0 ? 0 : next.length - 1);
    }

    function openDetails(tile, slide) {
      const item = tile[slide], node = dialog();
      open = { tile, slide };
      let player = null;
      if (item.type === 'image') player = el('img', { src: item.url, alt: item.title });
      else player = el(item.type === 'audio' ? 'audio' : 'video', { src: item.url, controls: true, autoplay: true, playsInline: true });
      const facts = [item.uploader && isDownload(item) ? item.uploader : '', translateMessage(item.place), size(item.size), when(item.added),
        tile.length > 1 ? T('Slide {number} of {total}', { number: slide + 1, total: tile.length }) : ''].filter(Boolean).join(' · ');
      const poster = el('span', { class: 'lib-poster' });
      if (isDownload(item)) window.offerCreatorOfFile?.(poster, item.full_path);
      node.replaceChildren(
        el('div', { class: 'mg-dialog-head' }, el('h2', { id: 'libraryDialogTitle', title: item.name }, tile.length > 1 ? item.uploader ? T('Carousel by {name}', { name: item.uploader }) : T('Carousel') : cleanTitle(item)),
          el('button', { type: 'button', class: 'mg-btn is-quiet is-icon', 'aria-label': T('Close'), onclick: () => node.close() }, icon('fa-xmark'))),
        el('div', { class: 'lib-stage' },
          el('button', { type: 'button', class: 'mg-btn is-icon', 'aria-label': T('Previous'), onclick: () => step(-1) }, icon('fa-chevron-left')),
          el('div', { class: 'lib-player' }, player),
          el('button', { type: 'button', class: 'mg-btn is-icon', 'aria-label': T('Next'), onclick: () => step(1) }, icon('fa-chevron-right'))),
        el('div', { class: 'lib-facts' }, el('span', {}, facts, poster),
          el('span', { class: 'lib-path' }, `${T('Saved in')} `, el('strong', { title: item.full_path }, trail(folderOf(item.full_path), 5)),
            el('button', { type: 'button', class: 'mg-link', onclick: () => copyPath(item.full_path) }, T('Copy location')))),
        el('div', { class: 'mg-dialog-foot' },
          button(T('Delete'), () => askDelete([item]), 'is-quiet is-danger'),
          item.removed ? button(T('Show in Library again'), () => { node.close(); putBack([item]); }, 'is-quiet push') : button(T('Move'), () => askWhere([item]), 'is-quiet push'),
          item.source_url ? el('a', { class: 'mg-btn is-quiet', href: item.source_url, target: '_blank', rel: 'noreferrer' }, T('Original post')) : null,
          item.type === 'video' ? button(T('Save this frame'), () => grabFrame(item, player), 'is-quiet') : null,
          button(T('Edit in Media Tools'), () => { node.close(); window.editInMediaTools(item); }),
          item.type === 'video' ? el('a', { class: 'mg-btn', href: `/captions?import=${encodeURIComponent(item.full_path)}` }, T('Add captions')) : null,
          button(T('Play in my player'), () => openInPlayer(item.full_path)),
          button(T('Show in folder'), () => showInFolder(item.full_path), 'is-main', 'fa-folder-open')));
      if (!node.open) node.showModal();
    }

    async function grabFrame(item, player) {
      try {
        await api('/api/grab_frame', 'POST', { path: item.full_path, timestamp: player.currentTime || 0 });
        toast(T('Frame saved'), T('It is in Library, under Made here.'));
        load();
      } catch (error) { toast(T('Could not save the frame'), error.message); }
    }

    // ─── Deleting, removing and moving files, one or many ───
    /** A question on top of the page. ``fill(node)`` puts the parts in; it goes away when it is closed. */
    function ask(title, extra, fill) {
      const node = el('dialog', { class: `mg-dialog ${extra}`, 'aria-labelledby': 'libraryAskTitle',
        onclick: event => { if (event.target === node) node.close(); },
        onclose: () => node.remove(),
        onkeydown: event => event.stopPropagation() });
      node.append(el('div', { class: 'mg-dialog-head' }, el('h2', { id: 'libraryAskTitle' }, title),
        el('button', { type: 'button', class: 'mg-btn is-quiet is-icon', 'aria-label': T('Close'), onclick: () => node.close() }, icon('fa-xmark'))));
      fill(node);
      document.body.append(node);
      node.showModal();
      return node;
    }

    function askDelete(list) {
      const total = size(list.reduce((sum, item) => sum + item.size, 0));
      const choice = (name, title, text, onclick, extra = '') => el('button', { type: 'button', class: `lib-choice ${extra}`,
        onclick: () => { node.close(); onclick(); } }, icon(name), el('span', {}, el('strong', {}, title), el('span', {}, text)));
      const node = ask(list.length === 1 ? T('Delete "{name}"?', { name: cleanTitle(list[0]) }) : Tn(list.length, 'Delete {count} file?', 'Delete {count} files?'), 'lib-ask', dialog => dialog.append(
        el('div', { class: 'mg-dialog-body' },
          picked && outOfSight(list) ? el('p', { class: 'mg-hint' }, pickedText(list)) : null,
          choice('fa-trash-can', Tn(list.length, 'Delete {count} file', 'Delete {count} files'),
            T('Goes to the Recycle Bin, and can be restored from there. Frees {size} once the bin is emptied.', { size: total || '0 B' }), () => recycle(list), 'is-danger'),
          list[0].removed ? null : choice('fa-eye-slash', T('Only remove from the Library'),
            T('Hides it in the app only. Nothing in the folder changes, and you can bring it back under Hidden.'), () => takeOff(list))),
        el('div', { class: 'mg-dialog-foot' }, el('button', { type: 'button', class: 'mg-btn is-quiet', autofocus: true, onclick: () => dialog.close() }, T('Cancel')))));
    }

    /** Close players of these files: Windows neither deletes nor moves a file that the page still plays. */
    function letGo(list) {
      const paths = new Set(list.map(item => item.full_path));
      document.querySelectorAll('video[src], audio[src]').forEach(player => {
        if (!paths.has(new URL(player.src, location.href).searchParams.get('path'))) return;
        player.pause();
        player.removeAttribute('src');
        player.load();
      });
    }

    /** Send the files a part at a time. ``collect`` gets each answer; returns the files that stayed, with the reason. */
    async function inParts(list, words, url, body, collect) {
      const stayed = [];
      details?.close();
      try {
        letGo(list);
        for (let start = 0; start < list.length; start += AT_ONCE) {
          busy = words(start);
          if (picked) renderPickBar();
          const part = list.slice(start, start + AT_ONCE);
          const answer = await api(url, 'POST', { ...body, paths: part.map(item => item.full_path) });
          collect(answer);
          stayed.push(...answer.stayed);
        }
      } finally { busy = ''; }
      return stayed;
    }

    /** After a change: files that are done leave the choice, and files that stayed are listed with the reason. */
    async function finish(list, stayed, title) {
      const left = new Set(stayed.map(one => one.path));
      if (picked) list.forEach(item => { if (!left.has(item.full_path)) picked.delete(item.full_path); });
      if (picked && !picked.size) picked = null;
      await load();
      notice.replaceChildren(...(stayed.length ? [el('div', {}, el('strong', {}, title(stayed.length)),
        ...stayed.slice(0, 5).map(one => el('p', {}, `${one.path.split(/[\\/]/).pop()}: ${translateMessage(one.error)}`)),
        stayed.length > 5 ? el('p', {}, T('And {count} more.', { count: stayed.length - 5 })) : null),
      el('button', { type: 'button', class: 'mg-btn is-quiet is-icon', 'aria-label': T('Close'), onclick: () => notice.replaceChildren() }, icon('fa-xmark'))] : []));
    }

    async function recycle(list) {
      let gone = 0, stayed;
      try {
        stayed = await inParts(list, done => T('Deleting {done} of {total}…', { done, total: list.length }), '/api/gallery/delete', {}, answer => { gone += answer.gone.length; });
      } catch (error) { toast(T('Could not delete the files'), error.message); return load(); }
      if (gone) toast(T('Deleted'), Tn(gone, '{count} file is in the Recycle Bin.', '{count} files are in the Recycle Bin.'));
      return finish(list, stayed, count => Tn(count, '{count} file was not deleted', '{count} files were not deleted'));
    }

    async function changeList(list, back) {
      details?.close();
      try { await api('/api/gallery/remove', 'POST', { paths: list.map(item => item.full_path), back }); } catch (error) { toast(T('Not saved'), error.message); return; }
      if (back) toast(T('Back in the Library'), Tn(list.length, '{count} file shows again.', '{count} files show again.'));
      else toast(T('Removed from the Library'), T('Nothing was deleted. You find it under Hidden.'));
      await finish(list, [], String);
    }
    const takeOff = list => changeList(list, false);
    const putBack = list => changeList(list, true);

    async function moveTo(list, folder, name) {
      let moved = 0, stayed;
      try {
        stayed = await inParts(list, done => T('Moving {done} of {total}…', { done, total: list.length }), '/api/gallery/move', { folder }, answer => { moved += answer.moved.length; });
      } catch (error) { toast(T('Could not move the files'), error.message); return load(); }
      if (moved) toast(T('Moved to {name}', { name }), Tn(moved, '{count} file moved.', '{count} files moved.'));
      return finish(list, stayed, count => Tn(count, '{count} file was not moved', '{count} files were not moved'));
    }

    /** Where to? One of the creators, or any folder of this PC. */
    function askWhere(list) {
      ask(list.length === 1 ? T('Move "{name}"', { name: cleanTitle(list[0]) }) : Tn(list.length, 'Move {count} file', 'Move {count} files'), 'lib-ask lib-move', node => {
        const body = el('div', { class: 'mg-dialog-body' }), line = el('span', { class: 'mg-hint push', role: 'status' });
        let target = null;
        const go = button(T('Move here'), () => { node.close(); moveTo(list, target.folder, target.name); }, 'is-main');
        const aim = (next, hint = '') => { target = next; go.disabled = !next; line.textContent = hint; };
        const homes = [...new Set(list.map(item => item.home))];
        const everyone = toCreators(files, people).map(creator => ({ ...creator, home: creator.items.find(item => item.home)?.home }))
          .filter(creator => creator.home && !(homes.length === 1 && creator.items.some(item => item.home === homes[0])));

        function toPerson() {
          const rows = el('div', { class: 'lib-list lib-targets' });
          const draw = query => rows.replaceChildren(...findCreators(everyone, query).map(creator => el('button', { type: 'button', class: 'lib-row lib-target', 'aria-pressed': String(target?.folder === creator.home),
            onclick: event => {
              rows.querySelector('[aria-pressed="true"]')?.setAttribute('aria-pressed', 'false');
              event.currentTarget.setAttribute('aria-pressed', 'true');
              aim({ folder: creator.home, name: creator.name }, creator.name);
            } }, portrait(creator), el('span', { class: 'lib-row-main' }, el('span', { class: 'lib-name' }, creator.name),
            el('span', { class: 'lib-from' }, siteIcon(creator.place), el('span', {}, posts(creator.items)))))));
          const field = el('input', { type: 'search', class: 'mg-input', placeholder: T('Search creators'), 'aria-label': T('Search creators'), autofocus: true, oninput: () => draw(field.value) });
          aim(null);
          draw('');
          body.replaceChildren(ways(true), field, rows);
        }

        async function toFolder(path = '', name = undefined) {
          let place;
          try { place = name === undefined ? await api(`/api/folders?path=${encodeURIComponent(path)}`) : await api('/api/folders', 'POST', { path, name }); } catch (error) { line.textContent = error.message; return; }
          const enter = folder => el('button', { type: 'button', class: 'lib-row lib-target', onclick: () => toFolder(folder.path) }, icon('fa-folder'), el('span', { class: 'lib-row-main lib-name' }, folder.name));
          const label = el('input', { class: 'mg-input', placeholder: T('Name of a new folder'), 'aria-label': T('Name of a new folder'),
            onkeydown: event => { if (event.key === 'Enter' && label.value.trim()) toFolder(place.path, label.value); } });
          body.replaceChildren(ways(false),
            el('div', { class: 'mg-choices' }, ...place.places.map(one => el('button', { type: 'button', class: 'mg-choice', 'aria-pressed': String(one.path === place.path), onclick: () => toFolder(one.path) }, translateMessage(one.name)))),
            el('div', { class: 'lib-here' }, button(T('Up'), () => toFolder(place.parent), 'is-quiet is-small', 'fa-arrow-up'), el('strong', { title: place.path }, trail(place.path, 4) || place.path)),
            el('div', { class: 'lib-list lib-targets' }, ...(place.folders.length ? place.folders.map(enter) : [el('p', { class: 'mg-hint' }, T('No folders in here.'))])),
            el('div', { class: 'lib-new' }, label, button(T('Make folder'), () => toFolder(place.path, label.value), 'is-small')));
          body.querySelector('.lib-here button').disabled = !place.parent;
          aim(place.usable ? { folder: place.path, name: trail(place.path, 1) || place.path } : null,
            !place.usable ? T('Choose a folder inside this one.') : place.shown ? T('The Library shows this folder.') : T("The Library doesn't show this folder. The files will be there, but no longer in the Library."));
          line.classList.toggle('is-warning', place.usable && !place.shown);
        }

        const ways = person => el('div', { class: 'lib-segment', role: 'group', 'aria-label': T('Where to') },
          el('button', { type: 'button', 'aria-pressed': String(person), onclick: toPerson }, T('To a creator')),
          el('button', { type: 'button', 'aria-pressed': String(!person), onclick: () => toFolder() }, T('To a folder')));
        node.append(body, el('div', { class: 'mg-dialog-foot' }, line, button(T('Cancel'), () => node.close(), 'is-quiet'), go));
        if (everyone.length) toPerson(); else toFolder();
      });
    }

    async function load() {
      const token = ++loadToken;
      if (!results.childElementCount) results.append(el('p', { class: 'mg-hint' }, T('Loading your files…')));
      let saved;
      try {
        saved = await fetchSaved();
      } catch (error) {
        if (token === loadToken) results.replaceChildren(empty(T('The library could not be loaded'), error.message, button(T('Try again'), load)));
        return;
      }
      if (token !== loadToken) return;
      if (wanted) {
        const file = files.find(item => item.category === 'download' && item.uploader && item.full_path.startsWith(wanted + separator(wanted)));
        if (file) Object.assign(state, { view: 'creators', creator: file.uploader, place: file.place });
        wanted = '';
      }
      if (picked && !choose) { // Files that are still there, as they are now.
        pickedFrom = pool();
        const there = new Map(pickedFrom.map(item => [item.full_path, item]));
        picked = new Map([...picked.keys()].filter(path => there.has(path)).map(path => [path, there.get(path)]));
      }
      // Everything of this creator, or of these posts, was deleted or moved: back to where they were opened.
      if (state.stack && !pool().some(item => state.stack.paths.has(item.full_path))) state.stack = null;
      if (state.creator && !files.some(item => item.uploader === state.creator && item.place === state.place)) Object.assign(state, { creator: '', place: '', post: '', back: null });
      // Nothing of the type that should show first: show the other files instead of an empty screen.
      if (kinds && state.type && !files.some(item => item.type === state.type && inView(item))) state.type = '';
      render();
      // Now with the pictures and names of the saved creators.
      saved.later?.then(came => { if (came && token === loadToken) render(); });
    }

    return {
      load,
      quiet: stopListening,
      /** Show which files are in this list of picked ones; nothing ends the picking of several. */
      pickInto(list) { picked = list; if (list) render(); },
      /** Switch to another view; the next load shows it. */
      show(view) { if (view && view !== state.view) reset(view); },
      /** Open the files of the creator whose downloads are in this folder; the next load shows them. */
      showCreator(folder) { reset('creators'); state.query = search.value = ''; wanted = folder; },
      /** Back to the first view with nothing typed, showing what is known until the next load is in. */
      restart(types = null, first = '') {
        kinds = types;
        reset(views[0][0]);
        state.type = first;
        state.query = search.value = '';
        if (ready) render(); else results.replaceChildren();
      },
    };
  }

  if (typeof module !== 'undefined') { module.exports = { toTiles, toCards, toCreators, findCreators, pressed, pickTile }; return; } // For tests/test_library.js.

  // ─── The Library screen ───
  let library = null;
  function theLibrary() {
    const root = document.getElementById('libraryRoot');
    if (root && !library) library = createBrowser(root);
    return library;
  }

  /** Called by the page whenever something new was saved; only refreshes when Library is on screen. */
  window.loadGallery = () => {
    const section = document.getElementById('section-gallery');
    if (section && !section.classList.contains('hidden')) theLibrary()?.load();
  };
  window.loadHistory = window.loadGallery;
  /** Open Library on one of its views, e.g. from the old #history link. */
  window.showCreatorFiles = folder => { theLibrary()?.showCreator(folder); window.switchTab('gallery'); };
  window.showLibraryView = view => theLibrary()?.show(view);

  // ─── Choosing a saved file from another screen ───
  let chooser = null;

  /** Let the person choose one saved file in a dialog. ``done(file)`` gets it; closing the dialog
   *  chooses nothing. ``note`` is a line under the files, ``other`` one more way as [label, action].
   *  ``types`` are the only types to offer, and ``first`` is the one that shows first. With ``several``
   *  the dialog offers to pick more than one file, and ``several(files)`` gets them. */
  window.chooseSavedFile = ({ title = T('Choose a file'), note = '', other = null, types = null, first = '', done, several = null }) => {
    if (!chooser) {
      const node = el('dialog', { class: 'mg-dialog is-wide lib-chooser', 'aria-labelledby': 'libraryChooserTitle',
        onclick: event => { if (event.target === node) node.close(); },
        onclose: () => chooser.browser.quiet(),
        onkeydown: event => event.stopPropagation() }); // Keys typed here are not shortcuts of the page behind.
      const root = el('div', { class: 'lib-root' });
      chooser = { node, done, heading: el('h2', { id: 'libraryChooserTitle' }), body: el('div', { class: 'mg-dialog-body' }, root),
        foot: el('div', { class: 'mg-dialog-foot' }),
        browser: createBrowser(root, { views: FILE_VIEWS, choose: (item, tile) => (chooser.pick ? chooser.pick(item, tile) : (node.close(), chooser.done(item))) }) };
      node.append(
        el('div', { class: 'mg-dialog-head' }, chooser.heading,
          el('button', { type: 'button', class: 'mg-btn is-quiet is-icon', 'aria-label': T('Close'), onclick: () => node.close() }, icon('fa-xmark'))),
        chooser.body, chooser.foot);
      document.body.append(node);
    }
    chooser.done = done;
    chooser.heading.textContent = title;
    chooser.pick = null;
    chooser.browser.pickInto(null);
    const line = el('span', { class: 'mg-hint push', role: 'status' }, note);
    chooser.foot.replaceChildren(line);
    if (several) chooser.foot.append(button(T('Select several'), () => {
      const files = new Map();
      const use = button('', () => { chooser.node.close(); several([...files.values()]); }, 'is-main');
      const count = () => {
        line.textContent = files.size ? Tn(files.size, '{count} file chosen', '{count} files chosen') : T('Click the files you want.');
        use.textContent = files.size ? Tn(files.size, 'Use {count} file', 'Use {count} files') : T('Use files');
        use.disabled = !files.size;
      };
      chooser.pick = (item, tile) => {
        if (!files.delete(item.full_path)) files.set(item.full_path, item);
        tile.setAttribute('aria-pressed', String(files.has(item.full_path)));
        count();
      };
      chooser.browser.pickInto(files);
      chooser.foot.replaceChildren(line, use);
      count();
    }));
    if (other) chooser.foot.append(button(other[0], () => { chooser.node.close(); other[1](); }));
    chooser.browser.restart(types, first);
    if (!chooser.node.open) chooser.node.showModal();
    chooser.body.scrollTop = 0;
    chooser.browser.load();
  };
})();
