// Which login buttons a message about a missing login gets (static/logins.js).
const assert = require('node:assert/strict');
Object.assign(globalThis, require('../static/i18n.js'));
let options = ['none', 'connected', 'firefox', 'cookies.txt'];
globalThis.document = { getElementById: () => ({ options: options.map(value => ({ value })) }) };
const { siteOf, loginActionsHtml, show } = require('../static/logins.js');

assert.equal(siteOf('https://www.instagram.com/p/abc/'), 'instagram');
assert.equal(siteOf(' https://vm.tiktok.com/x/ https://youtu.be/y'), 'tiktok');
assert.equal(siteOf('@someone'), 'instagram');
for (const link of ['https://instagram.com.example.com/', 'https://notinstagram.com/', 'https://youtu.be/y', '', undefined, 'words']) assert.equal(siteOf(link), null, String(link));

const buttons = link => [...loginActionsHtml(link).matchAll(/<button[^>]*>([^<]*)/g)].map(match => match[1]);
assert.deepEqual(buttons('https://www.tiktok.com/@a'), ['Connect TikTok', 'Use my Firefox login', 'Import cookies.txt']);
assert.deepEqual(buttons('https://youtu.be/y'), ['Use my Firefox login', 'Import cookies.txt']);
options = ['none', 'safari', 'cookies.txt'];
assert.deepEqual(buttons('https://www.tiktok.com/@a'), ['Import cookies.txt'], 'a computer without the login window');
// What the row on the Download screen shows, and what a refused login says.
options = ['none', 'connected', 'firefox', 'cookies.txt'];
const make = () => ({ kids: [], textContent: '', hidden: false, setAttribute() {}, append(...kids) { this.kids.push(...kids); }, prepend(...kids) { this.kids.unshift(...kids); },
  replaceChildren(...kids) { this.kids = kids; }, classList: { toggle(name, on) { this.on = on; } } });
const parts = {};
let choice = 'firefox';
globalThis.document = { createElement: make, getElementById: id => (id === 'browser' ? { value: choice, options: options.map(value => ({ value })) } : parts[id] ??= make()) };
const words = node => (typeof node === 'string' ? node : [node.textContent, ...node.kids.map(words)].join(' ')).replace(/\s+/g, ' ').trim();
const state = (instagram, more = {}) => ({ available: true, waiting: null, last: null, ...more, sites: { instagram: { name: 'Instagram', connected: instagram }, tiktok: { name: 'TikTok', connected: false } } });
const rows = () => parts.loginSites.kids.map(words);

show(state(false));
assert.deepEqual(rows(), ['Connect Instagram', 'Connect TikTok'], 'there without opening the list');
assert.deepEqual([parts.loginShort.classList.on, parts.loginHelp.classList.on], [false, true]);
show(state(true));
assert.deepEqual(rows(), ['Instagram Connected, not in use Use Disconnect', 'Connect TikTok'], 'Firefox stays chosen');
assert.doesNotMatch(loginActionsHtml('https://www.instagram.com/p/abc/'), /didn't accept/);
choice = 'connected';
show(state(true));
assert.deepEqual(rows(), ['Instagram Connected Disconnect', 'Connect TikTok']);
assert.match(loginActionsHtml('https://www.instagram.com/p/abc/'), /didn't accept the connected login/);
assert.doesNotMatch(loginActionsHtml('https://www.tiktok.com/@a'), /didn't accept/);
show(state(false));
assert.equal(parts.loginHelp.classList.on, false, 'the long text only when it is chosen');
show(state(false, { available: false }));
assert.equal(parts.loginMissing.classList.on, false);
choice = 'none';
show(state(false, { available: false }));
assert.deepEqual([parts.loginMissing.classList.on, parts.loginShort.classList.on], [false, true], 'says why the buttons are grey, also before the list is opened');
show(state(false));
assert.equal(parts.loginMissing.classList.on, true);
globalThis.setInterval = () => 1;
show(state(false, { waiting: 'instagram' }));
assert.match(rows()[0], /^Instagram Sign in/);
console.log('Login button checks passed.');
