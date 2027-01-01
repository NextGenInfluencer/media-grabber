/* "Connect Instagram" and "Connect TikTok" under "Login for private posts". The person signs in on the site's own page,
 * in a window that the app opens. This page only learns whether it worked. */
(root => {
  'use strict';

  const SITES = { instagram: 'Instagram', tiktok: 'TikTok' };
  const LOOK_EVERY = 1000;
  const $ = id => document.getElementById(id);
  let looking = null;   // the timer while a login window is open
  let connected = {};   // site -> whether the app has a login for it

  const el = (tag, className = '', text = '') => Object.assign(document.createElement(tag), { className, textContent: text });

  /** The site of a link that can be connected, or null. */
  function siteOf(link) {
    const first = String(link ?? '').trim().split(/\s+/)[0];
    if (first.startsWith('@')) return 'instagram';
    let host = '';
    try { host = new URL(first).hostname; } catch { return null; }
    return Object.keys(SITES).find(site => host === `${site}.com` || host.endsWith(`.${site}.com`)) ?? null;
  }

  /** The buttons under a message that says a login is needed for `link`. */
  function loginActionsHtml(link) {
    const has = value => [...$('browser').options].some(option => option.value === value);
    const site = has('connected') && siteOf(link);
    const button = (action, text) => `<button type="button" onclick="${action}" class="mg-btn is-small">${text}</button>`;
    const refused = site && connected[site] && $('browser').value === 'connected';
    const why = refused ? `<p class="mg-hint">${T("{site} didn't accept the connected login. It may have run out, or your account can't see this. Connect again to renew it.", { site: SITES[site] })}</p>` : '';
    return `${why}<div class="login-actions">${[
      site && button(`connectLogin('${site}')`, T('Connect {site}', { site: SITES[site] })),
      has('firefox') && button("chooseLoginSession('firefox')", T('Use my Firefox login')),
      button("chooseLoginSession('cookies.txt', true)", T('Import cookies.txt')),
    ].filter(Boolean).join('')}</div>`;
  }

  function choose(value) {
    $('browser').value = value;
    $('browser').dispatchEvent(new Event('change'));   // looks the links up again, also when it was chosen already
  }

  async function ask(address = '', method = 'GET') {
    const response = await fetch(`/api/logins${address}`, { method });
    const answer = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(translateMessage(answer.error) || T('The app did not answer. Try again.'));
    show(answer);
    return answer;
  }

  function show(state) {
    connected = Object.fromEntries(Object.entries(state.sites).map(([site, row]) => [site, row.connected]));
    if (state.waiting) looking ??= setInterval(look, LOOK_EVERY);   // also after the page was loaded again
    const chosen = $('browser').value === 'connected', any = Object.values(connected).some(Boolean);
    $('loginMissing').classList.toggle('hidden', state.available);   // the buttons can't be pressed then
    $('loginShort').classList.toggle('hidden', any || chosen || !state.available || Boolean(state.waiting));
    $('loginHelp').classList.toggle('hidden', any || !(chosen || state.waiting));   // read once is enough
    $('loginSites').replaceChildren(...Object.entries(state.sites).map(([site, row]) => siteRow(site, row, state, chosen)));
  }

  /** One button while a site is not connected; its name, state and a way out once it is. */
  function siteRow(site, { name, connected }, state, chosen) {
    const row = el('div', 'login-site');
    const icon = el('i', `fa-brands fa-${site}`);
    icon.setAttribute('aria-hidden', 'true');
    const button = (text, onclick, extra = '') => Object.assign(el('button', `mg-btn is-small ${extra}`, text), { type: 'button', onclick });
    if (state.waiting === site) row.append(icon, el('strong', '', name), el('span', '', T('Sign in, in the window that opened. It closes by itself.')));
    else if (connected) {
      row.append(icon, el('strong', '', name), el('span', chosen ? 'is-good' : '', chosen ? T('Connected') : T('Connected, not in use')));
      if (!chosen) row.append(button(T('Use'), () => choose('connected')));
      row.append(button(T('Disconnect'), () => disconnect(site), 'is-quiet'));
    } else {
      const start = button(T('Connect {site}', { site: name }), () => connect(site));
      start.disabled = !state.available;
      start.prepend(icon, ' ');
      row.append(start);
    }
    return row;
  }

  async function connect(site) {
    try {
      await ask(`/${site}`, 'POST');
    } catch (error) {
      root.showToast(T('Connect {site}', { site: SITES[site] }), error.message);
    }
  }

  async function look() {
    const state = await ask().catch(() => null);
    if (!state || state.waiting || !looking) return;
    clearInterval(looking);
    looking = null;
    const { site, outcome } = state.last ?? {};
    if (outcome === 'connected') {
      choose('connected');
      root.showToast(T('{site} is connected', { site: SITES[site] }), T('Your downloads use this login from now on.'));
    } else if (outcome === 'failed') {
      root.showToast(T('Connect {site}', { site: SITES[site] }), T('This did not work. Try again, or use your Firefox login.'));
    }
  }

  async function disconnect(site) {
    try {
      const { sites } = await ask(`/${site}`, 'DELETE');
      if (!Object.values(sites).some(({ connected }) => connected) && $('browser').value === 'connected') choose('none');
      root.showToast(T('{site} is disconnected', { site: SITES[site] }), T('The login is gone from this PC. To end it on the site as well, log out there in the list of your devices.'));
    } catch (error) {
      root.showToast(T('Disconnect'), error.message);
    }
  }

  /** Called whenever another login was chosen. */
  function showLogins() {
    const offered = [...$('browser').options].some(option => option.value === 'connected');
    $('loginPanel').classList.toggle('hidden', !offered);
    if (offered) ask().catch(error => { $('loginSites').textContent = error.message; });
  }

  Object.assign(root, { connectLogin: connect, loginActionsHtml, showLogins });
  if (typeof module !== 'undefined') module.exports = { siteOf, loginActionsHtml, show };
})(globalThis);
