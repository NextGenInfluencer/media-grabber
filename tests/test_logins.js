// Which login buttons a message about a missing login gets (static/logins.js).
const assert = require('node:assert/strict');
Object.assign(globalThis, require('../static/i18n.js'));
let options = ['none', 'connected', 'firefox', 'cookies.txt'];
globalThis.document = { getElementById: () => ({ options: options.map(value => ({ value })) }) };
const { siteOf, loginActionsHtml } = require('../static/logins.js');

assert.equal(siteOf('https://www.instagram.com/p/abc/'), 'instagram');
assert.equal(siteOf(' https://vm.tiktok.com/x/ https://youtu.be/y'), 'tiktok');
assert.equal(siteOf('@someone'), 'instagram');
for (const link of ['https://instagram.com.example.com/', 'https://notinstagram.com/', 'https://youtu.be/y', '', undefined, 'words']) assert.equal(siteOf(link), null, String(link));

const buttons = link => [...loginActionsHtml(link).matchAll(/<button[^>]*>([^<]*)/g)].map(match => match[1]);
assert.deepEqual(buttons('https://www.tiktok.com/@a'), ['Connect TikTok', 'Use my Firefox login', 'Import cookies.txt']);
assert.deepEqual(buttons('https://youtu.be/y'), ['Use my Firefox login', 'Import cookies.txt']);
options = ['none', 'safari', 'cookies.txt'];
assert.deepEqual(buttons('https://www.tiktok.com/@a'), ['Import cookies.txt'], 'a computer without the login window');
console.log('Login button checks passed.');
