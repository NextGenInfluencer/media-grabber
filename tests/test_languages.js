// The languages of the app's screens: how static/i18n.js translates, and that no text of the scripts is missing.
// What to do when a text is missing is in docs/languages.md.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const acorn = require('acorn');

const root = path.join(__dirname, '..');
const read = file => fs.readFileSync(path.join(root, file), 'utf8');
const folder = path.join(root, 'static', 'languages');
const languages = Object.fromEntries(fs.readdirSync(folder).map(file => [path.basename(file, '.json'), JSON.parse(read(`static/languages/${file}`))]));

function load(language, texts) {
  const page = vm.createContext({ APP_LANGUAGE: { language, texts } });
  vm.runInContext(read('static/i18n.js'), page);
  return page;
}

// ─── The rules, the same examples as for languages.py ───
const examples = JSON.parse(read('tests/fixtures/language_examples.json'));
const example = load('el', examples.texts);
for (const [english, translated] of examples.messages) assert.equal(example.translateMessage(english), translated);
assert.equal(example.T('Saved to {place}', { place: 'C:/{name}/$&' }), 'Στο C:/{name}/$&');
assert.equal(example.T('Not in the file: {name}', { name: 'x' }), 'Not in the file: x');
assert.equal(example.Tn(1, '{count} post', '{count} posts'), '1 δημοσίευση');
assert.equal(example.Tn(1200, '{count} post', '{count} posts'), '1.200 δημοσιεύσεις');
for (const [language, count, form] of examples.counts) {
  const page = load(language, { '{count} files': { one: 'one', few: 'few', many: 'many', other: 'other' } });
  if (typeof count === 'number') assert.equal(page.Tn(count, '{count} file', '{count} files'), form, `${language} ${count}`);
}
const english = load('en', {});
assert.equal(english.Tn(1, '{count} post', '{count} posts'), '1 post');
assert.equal(english.Tn(0, '{count} post', '{count} posts'), '0 posts');
assert.equal(english.translateMessage('Saved.'), 'Saved.');

// ─── Every text of the scripts ───
const { scripts: kept, names } = JSON.parse(read('tests/fixtures/texts_not_translated.json'));
const notTexts = new Set([...kept, ...names]);
const HELPERS = { T: [0], Tn: [1, 2], translateMessage: [0] };
const CODE = /\w\(|\b(fa|is|mg)-|\{\}(px|em)\b|</;  // styles and the like
const NOT_SHOWN = /^(console\.\w+|Event|RegExp|(.*\.)?(querySelector|querySelectorAll|closest|matches|addEventListener|getElementById|startsWith|dispatchEvent|getContext|createElement))$/;

/** The scripts of the app, and those inside its page templates. */
const sources = fs.readdirSync(path.join(root, 'static')).filter(file => file.endsWith('.js') && file !== 'i18n.js').map(file => [`static/${file}`, read(`static/${file}`), 0]);
for (const file of fs.readdirSync(path.join(root, 'templates'))) {
  const page = read(`templates/${file}`);
  for (const { 1: code, index } of page.matchAll(/<script>([^]*?)<\/script>/g)) {
    sources.push([`templates/${file}`, code.replace(/\{\{.*?\}\}/g, found => '0'.repeat(found.length)), page.slice(0, index).split('\n').length - 1]);
  }
}

const used = [], unwrapped = [];
for (const [file, code, before] of sources) {
  const place = node => `${file}:${node.loc.start.line + before}`;
  const callee = node => (node?.type === 'CallExpression' || node?.type === 'NewExpression' ? code.slice(node.callee.start, node.callee.end) : '');
  const visit = (node, parent) => {
    const helper = HELPERS[callee(node)];
    if (helper) for (const number of helper) if (node.arguments[number]?.type === 'Literal') used.push([place(node), node.arguments[number].value, number]);
    const wrapped = HELPERS[callee(parent)]?.some(number => parent.arguments[number] === node);
    let text = null;
    if (node.type === 'Literal' && typeof node.value === 'string') text = node.value;
    if (node.type === 'TemplateLiteral') text = node.quasis.map(part => part.value.cooked).join('{}').replace(/<[^>]*>/g, ' ').trim();
    const isKey = parent?.type === 'Property' && parent.key === node || parent?.type === 'MemberExpression' && parent.property === node;
    const compared = parent?.type === 'BinaryExpression' && /==/.test(parent.operator) || parent?.type === 'SwitchCase';
    const styled = parent?.type === 'Property' && /^(class|style)$/.test(parent.key.name ?? parent.key.value)
      || parent?.type === 'AssignmentExpression' && /\.(className|style\.\w+|src|href|rel|innerHTML)$/.test(code.slice(parent.left.start, parent.left.end)) && node.type === 'Literal';
    if (text && !wrapped && !isKey && !compared && !styled && !NOT_SHOWN.test(callee(parent)) && !notTexts.has(text) && !CODE.test(text)
        && (/[A-Za-z]{2}[^<>]*\s[^<>]*[A-Za-z]{2}/.test(text) || /^[+(]?\s?[A-Z][a-z]+…?$/.test(text))) unwrapped.push([place(node), text]);
    for (const value of Object.values(node)) {
      for (const child of Array.isArray(value) ? value : [value]) if (typeof child?.type === 'string') visit(child, node);
    }
  };
  visit(acorn.parse(code, { ecmaVersion: 'latest', locations: true }), null);
}
assert(used.length > 500);
const problems = [];
for (const [code, { texts }] of Object.entries(languages)) {
  // A text without a helper is fine when it is translated later by translateMessage, as errors and notes in a project are.
  problems.push(...unwrapped.filter(([, text]) => !Object.hasOwn(texts, text)).map(([where, text]) => `not in T('…'): ${where}: ${JSON.stringify(text)}`));
  // Of a pair in Tn only the second, with {count}, is looked up.
  const missing = used.filter(([, text, number]) => number !== 1 && !Object.hasOwn(texts, text) && !names.includes(text));
  problems.push(...missing.map(([where, text]) => `not in static/languages/${code}.json: ${where}: ${JSON.stringify(text)}`));
}
assert.equal(problems.length, 0, `\n${[...new Set(problems)].join('\n')}`);
console.log(`Languages: ${used.length} texts of the scripts are in ${Object.keys(languages).join(', ')}.`);
