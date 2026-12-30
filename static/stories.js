/* Stories and highlights in "Pick posts" of an Instagram profile. Only there when a login is chosen, and Instagram is
 * only asked when the button is pressed: it can limit an account that asks often. */
(root => {
  'use strict';

  const $ = id => document.getElementById(id);
  let account = null;   // { username, creator } of the profile the dialog shows
  let found = null;     // what the app answered for it

  const el = (tag, className = '', text = '') => Object.assign(document.createElement(tag), { className, textContent: text });
  const loginChosen = () => $('browser').value !== 'none';

  function tile(url, thumbnail, kind, title) {
    const card = el('label', 'post');
    const address = root.safeWebUrl(thumbnail || '');
    if (address) card.append(Object.assign(document.createElement('img'), { src: address, alt: '', loading: 'lazy', onerror() { this.remove(); } }));
    const box = Object.assign(document.createElement('input'), { type: 'checkbox', value: url, onchange: count });
    box.dataset.kind = kind;
    card.append(el('span', 'post-type', kind === 'story' ? T('Story') : T('Highlight')), box, el('span', 'post-title', title));
    return card;
  }

  const picked = kind => [...$('storiesPanel').querySelectorAll(`input[data-kind="${kind}"]:checked`)].map(box => box.value);

  function count() {
    const number = picked('story').length + picked('highlight').length;
    $('storiesDownload').disabled = !number;
    $('storiesDownload').textContent = number ? Tn(number, 'Download {count} pick', 'Download {count} picks') : T('Download');
  }

  function grid(heading, tiles) {
    const holder = el('div', 'post-grid');
    holder.append(...tiles);
    return [el('h3', 'stories-title', heading), holder];
  }

  function show() {
    const body = $('storiesFound');
    body.replaceChildren();
    $('storiesAsk').classList.toggle('hidden', Boolean(found));
    $('storiesDownload').classList.toggle('hidden', !found);
    if (!found) return;
    const time = story => (story.taken_at ? new Date(story.taken_at * 1000).toLocaleString(APP_LOCALE, { dateStyle: 'medium', timeStyle: 'short' }) : '');
    if (found.stories.length) body.append(...grid(T('Stories of the last 24 hours'), found.stories.map(story => tile(story.url, story.thumbnail, 'story', time(story)))));
    if (found.highlights.length) body.append(...grid(T('Highlights'), found.highlights.map(row => tile(row.url, row.thumbnail, 'highlight', row.count ? `${row.title} (${row.count})` : row.title))));
    if (!found.stories.length && !found.highlights.length) body.append(el('p', 'mg-hint', T('This account has no stories right now, and no highlights.')));
    count();
  }

  async function look() {
    const button = $('storiesLook'), status = $('storiesStatus'), asked = account;
    button.disabled = true;
    status.className = 'mg-hint';
    status.textContent = T('Asking Instagram. This takes about half a minute, because the app waits between its questions.');
    try {
      const response = await fetch('/api/instagram/stories', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username: asked.username, browser: $('browser').value }) });
      const answer = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(translateMessage(answer.error) || T('The app did not answer. Try again.'));
      if (asked.username !== account?.username) return;   // another profile was opened in the meantime
      found = answer;
      status.textContent = '';
      show();
    } catch (error) {
      if (asked.username !== account?.username) return;
      status.className = 'mg-hint is-bad';
      status.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  }

  function download() {
    const { username, creator } = account, stories = picked('story');
    if (stories.length) {
      root.queueStories(`https://www.instagram.com/stories/${username}/`, { title: T('Stories of {name}', { name: `@${username}` }), thumbnail: found.stories[0].thumbnail },
        { selected_urls: stories, story_creator: creator });
    }
    for (const url of picked('highlight')) {
      const row = found.highlights.find(one => one.url === url);
      root.queueStories(url, { title: `@${username}: ${row.title}`, thumbnail: row.thumbnail }, { story_creator: creator });
    }
    root.closeProfilePostPicker();
  }

  /** Called when "Pick posts" opens: ``data`` is the profile it shows. */
  root.offerStories = data => {
    const instagram = data.platform === 'instagram' && loginChosen();
    if (account?.username !== data.username) found = null;
    account = instagram ? { username: data.username, creator: data.creator || data.username } : null;
    root.showStories(false);
    if (!instagram) return null;
    const button = Object.assign(el('button', 'mg-choice', T('Stories')), { type: 'button', onclick: () => root.showStories(true) });
    button.dataset.kind = 'stories';
    return button;
  };
  /** Switch the dialog between the posts and the stories. */
  root.showStories = on => {
    $('storiesPanel').classList.toggle('hidden', !on);
    for (const id of ['profilePickerGrid', 'profilePickerFoot']) $(id).classList.toggle('hidden', on);
    if (!on) return;
    document.querySelectorAll('#profilePickerFilters .mg-choice').forEach(button => button.setAttribute('aria-pressed', String(button.dataset.kind === 'stories')));
    $('storiesStatus').textContent = '';
    show();
  };
  $('storiesLook').onclick = look;
  $('storiesDownload').onclick = download;
})(globalThis);
