/* Library: one place to find everything the app has saved (downloads, exports, projects, history).
 * Fills #section-gallery of the main page. Another screen lets a person choose a saved file with
 * window.chooseSavedFile, which opens the same browser in a dialog. File data comes from
 * /api/gallery, projects from /api/captions and the save log from /api/history. */
(() => {
  'use strict';

  const PAGE = 60;
  const VIEWS = [['all', T('Everything')], ['downloads', T('Downloads')], ['made', T('Made here')],
    ['projects', T('Projects')], ['liked', T('Liked')], ['history', T('History')]];
  /** The views that hold files, for choosing one. */
  const FILE_VIEWS = VIEWS.filter(([key]) => ['downloads', 'made', 'liked'].includes(key));
  const POST_TYPES = [['', T('All posts')], ['reel', T('Reels')], ['photo', T('Photos')], ['carousel', T('Carousels')]];
  const POST_COUNTS = { reel: count => Tn(count, '{count} reel', '{count} reels'), photo: count => Tn(count, '{count} photo', '{count} photos'),
    carousel: count => Tn(count, '{count} carousel', '{count} carousels') };
  const FILE_TYPES = [['', T('All types')], ['video', T('Videos')], ['image', T('Photos')], ['audio', T('Audio')], ['frame', T('First frames')]];

  const SITE_ICONS = { Instagram: 'instagram', TikTok: 'tiktok', YouTube: 'youtube', Twitter: 'x-twitter', Pinterest: 'pinterest', Vimeo: 'vimeo-v' };
  const CREATORS_SHOWN = 8;
  /** Posts of one creator saved together, such as a whole profile, share one card. Fewer stay on their own. */
  const STACK_POSTS = 4;
  const STACK_GAP = 6 * 3600; // Seconds without a new post after which a creator's next posts are another stack.

  // What the app has saved. Every browser on the page shows the same data.
  let files = [], projects = [], entries = [], posters = new Map(), carousels = new Map();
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

  async function api(url, method = 'GET', body = undefined) {
    const response = await fetch(url, { method, cache: 'no-store',
      ...(body ? { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {}) });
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
  const postCount = count => Tn(count, '{count} post', '{count} posts');
  const posts = items => postCount(toTiles(items).length);

  function empty(title, text, action) {
    return el('div', { class: 'lib-empty' }, el('h3', {}, title), el('p', {}, text), action);
  }

  // ─── Loading ───
  /** Read what is saved. Asked again before the answer is in, the later answer counts for both. */
  function fetchSaved() {
    const request = (async () => {
      const [gallery, captions, history] = await Promise.allSettled([api('/api/gallery'), api('/api/captions'), api('/api/history')]);
      if (newest !== request) return newest;
      if (gallery.status === 'rejected') throw gallery.reason;
      files = gallery.value.sort((a, b) => b.added - a.added); // Newest in the library first.
      projects = captions.status === 'fulfilled' ? captions.value : [];
      entries = history.status === 'fulfilled' ? history.value : [];
      posters = new Map();
      carousels = new Map();
      const frames = new Map(files.filter(item => item.category === 'frame').map(item => [item.full_path, item.url]));
      for (const item of files) {
        if (item.group) carousels.set(item.group, [...(carousels.get(item.group) || []), item]);
        if (item.type !== 'video') continue;
        const mark = separator(item.full_path), folder = folderOf(item.full_path);
        const name = `${item.full_path.slice(folder.length + 1).replace(/\.[^.]+$/, '')}_first_frame.png`;
        const poster = frames.get(`${folder}${mark}Details${mark}${name}`) || frames.get(`${folder}${mark}${name}`);
        if (poster) posters.set(item.full_path, poster);
      }
      carousels.forEach(slides => slides.sort(byName));
      ready = true;
      return undefined;
    })();
    newest = request;
    return request;
  }

  // ─── A browser of saved files ───
  /** Fills ``root`` with tabs, search, filters and files. With ``choose``, a click on a file hands it
   *  over instead of opening its details: that is how another screen lets a person pick a file. */
  function createBrowser(root, { views = VIEWS, choose = null } = {}) {
    let picked = null; // While several files are picked: the files so far, by their path.
    let kinds = null; // The types of file that may be chosen, such as only songs. Nothing means every type.
    const state = { view: views[0][0], query: '', place: '', creator: '', post: '', type: '', allCreators: false, stack: null };
    let tiles = [], shown = PAGE, open = null, details = null, loadToken = 0;
    let wanted = ''; // The folder of a creator to open with the next load.

    const search = el('input', { type: 'search', class: 'mg-input', placeholder: T('Search by name or creator'), autofocus: Boolean(choose),
      'aria-label': choose ? T('Search your saved files') : T('Search the library'),
      oninput: event => { state.query = event.target.value.trim(); shown = PAGE; render(); } });
    const tabs = views.map(([key, label]) => el('button', { type: 'button', class: 'lib-tab', 'data-view': key,
      onclick: () => { reset(key); render(); } }, label));
    const people = el('div', { class: 'lib-people' });
    const filters = el('div', { class: 'lib-filters' });
    const where = el('div', { class: 'lib-where' });
    const results = el('div');
    root.append(
      el('div', { class: 'lib-top' },
        el('div', { class: 'lib-tabs', role: 'group', 'aria-label': T('What to show') }, ...tabs),
        el('label', { class: 'lib-search' }, icon('fa-magnifying-glass'), search)),
      people,
      el('div', { class: 'lib-bar' }, filters, where),
      results);

    async function setLiked(item, liked) {
      try {
        await api('/api/gallery/like', 'POST', { path: item.full_path, liked });
        item.liked = liked;
        render();
      } catch (error) { toast(T('Could not save the like'), error.message); }
    }

    // ─── Filtering ───
    function reset(view) {
      Object.assign(state, { view, place: '', creator: '', post: '', type: '', allCreators: false, stack: null });
      shown = PAGE;
    }

    const fileTypes = () => (kinds ? FILE_TYPES.filter(([key]) => !key || kinds.includes(key)) : FILE_TYPES);

    function inView(item) {
      if (kinds && !(kinds.includes(item.type) && item.category !== 'frame')) return false;
      if (state.view === 'downloads') return isDownload(item);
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
      if (state.view === 'projects' || state.view === 'history') return;
      if (state.view === 'downloads') {
        if (!state.creator && !state.stack) {
          const places = counted(files.filter(item => matches(item, 'place')), 'place');
          filters.append(select(T('Site'), 'place', [['', T('All sites')], ...places.map(([name]) => [name, translateMessage(name)])]));
        }
        if (state.place === 'Instagram' && (state.post || files.some(item => item.post_type && matches(item)))) {
          filters.append(el('div', { class: 'lib-segment', role: 'group', 'aria-label': T('Kind of post') },
            ...POST_TYPES.map(([key, label]) => el('button', { type: 'button', 'aria-pressed': String(state.post === key),
              onclick: () => { state.post = key; shown = PAGE; render(); } }, label))));
        }
      } else if (state.view === 'made') {
        const places = counted(files.filter(item => matches(item, 'place')), 'place');
        filters.append(select(T('Made with'), 'place', [['', T('All tools')], ...places.map(([name]) => [name, translateMessage(name)])]));
      }
      const types = fileTypes().filter(([key]) => state.view !== 'made' || key !== 'frame');
      if (!filters.querySelector('.lib-segment') && types.length > 2) filters.append(select(T('File type'), 'type', types));
      if (focused) [...filters.children].find(node => node.getAttribute('aria-label') === focused)?.focus();
    }

    // ─── Creators ───
    function creatorList() {
      const found = new Map();
      for (const item of files) {
        if (item.category !== 'download' || !item.uploader || (state.place && item.place !== state.place) || (kinds && !kinds.includes(item.type))) continue;
        const key = `${item.place}/${item.uploader}`;
        const creator = found.get(key) || { name: item.uploader, place: item.place, items: [] };
        creator.items.push(item);
        found.set(key, creator);
      }
      return [...found.values()]; // Files arrive newest first, so creators do too.
    }

    function renderCreators() {
      people.replaceChildren();
      if (state.stack) return renderStackHead();
      if (state.view !== 'downloads') return;
      if (state.creator) {
        const creator = creatorList().find(entry => entry.name === state.creator);
        if (!creator) return;
        const kinds = Object.entries(POST_COUNTS).map(([key, words]) => {
          const count = toTiles(creator.items.filter(item => item.post_type === key)).length;
          return count ? words(count) : '';
        }).filter(Boolean);
        people.append(el('div', { class: 'lib-creator' }, face(creator),
          el('div', { class: 'lib-creator-text' }, el('h2', {}, creator.name),
            el('p', {}, siteIcon(creator.place), [creator.place, ...(kinds.length ? kinds : [posts(creator.items)])].join(' · '))),
          button(T('All creators'), () => { reset('downloads'); render(); }, 'is-quiet', 'fa-arrow-left')));
        return;
      }
      if (state.query || state.type) return;
      const creators = creatorList();
      if (creators.length < 2) return;
      const visible = state.allCreators ? creators : creators.slice(0, CREATORS_SHOWN);
      people.append(el('div', { class: 'lib-creators' }, ...visible.map(creator => el('button', { type: 'button', class: 'lib-creator-card',
        onclick: () => { Object.assign(state, { creator: creator.name, place: creator.place, post: '' }); shown = PAGE; render();
          root.closest('.screen, .mg-dialog-body').scrollTop = 0; } },
        face(creator), el('span', { class: 'lib-creator-text' }, el('strong', { title: creator.name }, creator.name),
          el('span', {}, siteIcon(creator.place), posts(creator.items)))))));
      if (creators.length > visible.length) {
        people.append(button(T('Show all {count} creators', { count: creators.length }), () => { state.allCreators = true; render(); }, 'is-quiet is-small'));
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
      people.querySelector('button')?.focus({ preventScroll: true });
    }

    function closeStack() {
      const { shown: before, top } = state.stack.back;
      state.stack = null;
      shown = before;
      render();
      scroller().scrollTop = top;
    }

    function renderStackHead() {
      const { stack } = state, items = files.filter(item => stack.paths.has(item.full_path));
      const everything = files.filter(item => item.category === 'download' && item.uploader === stack.creator && item.place === stack.place);
      people.append(el('div', { class: 'lib-creator' }, face({ items: items.length ? items : stack.items }),
        el('div', { class: 'lib-creator-text' }, el('h2', {}, stack.creator),
          el('p', {}, siteIcon(stack.place), `${posts(items)} · ${T('Saved {date}', { date: when(stack.added) })}`)),
        everything.length > items.length ? button(T('All {posts}', { posts: posts(everything) }), () => {
          reset('downloads'); Object.assign(state, { creator: stack.creator, place: stack.place }); render();
        }, 'is-quiet') : null,
        button(T('Back'), closeStack, 'is-quiet', 'fa-arrow-left')));
    }

    function stackTile(card) {
      const count = card.tiles.length, covers = card.tiles.map(tile => tile[0]);
      const shownCovers = [...covers.filter(hasStill), ...covers.filter(item => !hasStill(item))].slice(0, STACK_POSTS);
      return el('div', { class: 'lib-tile lib-stack' },
        el('button', { type: 'button', class: 'lib-thumb', 'aria-label': T('Open {posts} by {name}', { posts: postCount(count), name: card.creator }), onclick: () => openStack(card) },
          el('span', { class: 'lib-pile' }, ...shownCovers.map(picture)),
          el('span', { class: 'lib-mark' }, icon('fa-images'), String(count))),
        el('div', { class: 'lib-acts' }, el('button', { type: 'button', class: 'lib-act', title: T('Show in folder'),
          'aria-label': T('Show the posts by {name} in their folder', { name: card.creator }),
          onclick: () => showInFolder(commonFolder(card.tiles.flat().map(item => item.full_path))) }, icon('fa-folder-open'))),
        el('div', { class: 'lib-name', title: card.creator }, card.creator),
        el('div', { class: 'lib-from' }, siteIcon(card.place), el('span', {}, postCount(count))));
    }

    function renderWhere(items) {
      where.replaceChildren();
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
      where.append(el('span', { title: folder }, folder ? trail(folder, 3) : ''),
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
      return el('div', { class: 'lib-tile' },
        el('button', { type: 'button', class: 'lib-thumb', 'aria-pressed': picked ? String(picked.has(item.full_path)) : null, 'aria-label': choose ? T('Choose {name}', { name: slide ? `${title}, ${slide}` : title }) : T('Open {name}', { name: title }),
          onclick: event => (choose ? choose(item, event.currentTarget) : openDetails(tile, 0)) },
          picture(item), mark.some(Boolean) ? el('span', { class: 'lib-mark' }, ...mark) : null),
        choose ? null : el('div', { class: 'lib-acts' },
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
      if (list.length > shown) {
        results.append(el('div', { class: 'lib-more' },
          button(T('Show more ({count} left)', { count: list.length - shown }), () => { shown += PAGE; render(); })));
      }
    }

    function render() {
      tabs.forEach(choice => choice.setAttribute('aria-pressed', String(choice.dataset.view === state.view)));
      renderCreators();
      renderFilters();
      if (state.view === 'projects') { renderWhere([]); return renderProjects(); }
      if (state.view === 'history') { renderWhere([]); return renderHistory(); }
      const items = files.filter(item => matches(item));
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
          button(T('Delete'), () => remove(item), 'is-quiet is-danger push'),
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

    async function remove(item) {
      if (!window.confirm(T('Move "{name}" to the Recycle Bin?', { name: item.name }))) return;
      try {
        await api('/api/gallery/delete', 'POST', { path: item.full_path });
        dialog().close();
        await load();
      } catch (error) { toast(T('Could not delete the file'), error.message); }
    }

    async function load() {
      const token = ++loadToken;
      if (!results.childElementCount) results.append(el('p', { class: 'mg-hint' }, T('Loading your files…')));
      try {
        await fetchSaved();
      } catch (error) {
        if (token === loadToken) results.replaceChildren(empty(T('The library could not be loaded'), error.message, button(T('Try again'), load)));
        return;
      }
      if (token !== loadToken) return;
      if (wanted) {
        const file = files.find(item => item.category === 'download' && item.uploader && item.full_path.startsWith(wanted + separator(wanted)));
        if (file) Object.assign(state, { creator: file.uploader, place: file.place });
        wanted = '';
      }
      // Nothing of the type that should show first: show the other files instead of an empty screen.
      if (kinds && state.type && !files.some(item => item.type === state.type && inView(item))) state.type = '';
      render();
    }

    return {
      load,
      quiet: stopListening,
      /** Show which files are in this list of picked ones; nothing ends the picking of several. */
      pickInto(list) { picked = list; if (list) render(); },
      /** Switch to another view; the next load shows it. */
      show(view) { if (view && view !== state.view) reset(view); },
      /** Open the files of the creator whose downloads are in this folder; the next load shows them. */
      showCreator(folder) { reset('downloads'); state.query = search.value = ''; wanted = folder; },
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

  if (typeof module !== 'undefined') { module.exports = { toTiles, toCards }; return; } // For tests/test_library.js.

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
