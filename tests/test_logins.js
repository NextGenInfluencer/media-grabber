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
// A refused login that is connected: say so, and offer to connect again.
options = ['none', 'connected', 'firefox', 'cookies.txt'];
const node = { classList: { toggle() {} }, replaceChildren() {}, append() {}, setAttribute() {} };
globalThis.document = { getElementById: () => ({ ...node, value: 'connected', options: options.map(value => ({ value })) }), createElement: () => ({ ...node }) };
show({ available: true, waiting: null, last: null, sites: { instagram: { name: 'Instagram', connected: true }, tiktok: { name: 'TikTok', connected: false } } });
assert.match(loginActionsHtml('https://www.instagram.com/p/abc/'), /didn't accept the connected login/);
assert.doesNotMatch(loginActionsHtml('https://www.tiktok.com/@a'), /didn't accept/);
console.log('Login button checks passed.');
