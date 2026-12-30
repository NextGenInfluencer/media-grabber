/* The language of the app's own screens. /texts.js brings the language and its texts, from static/languages.
 * languages.py says how it works and follows the same rules for the page templates and the Windows parts.
 *
 *   T('Saved to {place}', { place })                       a text of this page
 *   Tn(count, '{count} post', '{count} posts')             a text that depends on a number; the second is the one to translate
 *   translateMessage(data.error)                           a finished English text, such as an answer of the app
 */
(root => {
  'use strict';

  const { language = 'en', texts = {} } = root.APP_LANGUAGE || {};
  /** For dates and numbers. English follows the settings of Windows. */
  const locale = language === 'en' ? undefined : language;
  const PLACE = /\{(\w+)\}/g;
  const NUMBERS = ['count', 'percent'];
  const NEXT_SENTENCE = /[.!?…]\s+[A-Z"\d]|\n/;
  const LONG = ['message', 'messages', 'details'];  // at the end of a text these can hold several sentences
  const forms = new Intl.PluralRules(language);

  const fill = (translation, values) => {
    const text = typeof translation === 'string' ? translation : translation[forms.select(Number(values.count))] ?? translation.other;
    return text.replace(PLACE, (place, name) => String(values[name] ?? place));
  };

  const T = (text, values = {}) => fill(texts[text] ?? text, values);

  const Tn = (count, one, other, values = {}) => {
    const written = { count: count.toLocaleString(locale), ...values };
    const known = texts[other];
    if (known === undefined) return fill(count === 1 ? one : other, written);
    return fill(typeof known === 'string' ? known : known[forms.select(count)] ?? known.other, written);
  };

  // ─── Finished English texts ───
  let patterns = null;
  const known = new Map();
  const readable = text => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

  /** The texts with places for values, the most specific first. Short ones such as "{start} to {end}" are left out:
   *  they would find themselves in sentences of other programs. */
  function allPatterns() {
    const isMessage = text => text.startsWith('{message}')
      || text.replace(PLACE, '').replace(/\P{L}/gu, '').length >= (text.startsWith('{') ? 7 : 5);
    return patterns ??= Object.keys(texts).filter(text => text.search(PLACE) >= 0 && isMessage(text)).map(text => {
      const parts = text.split(PLACE);
      const expression = parts.map((part, number) => (number % 2 === 0 ? readable(part) : NUMBERS.includes(part) ? '([\\d.,]+)' : '([^]*?)')).join('');
      return { text, places: parts.filter((_, number) => number % 2), length: parts.filter((_, number) => number % 2 === 0).join('').length,
        expression: new RegExp(`^${expression}$`) };
    }).sort((a, b) => b.length - a.length);
  }

  /** Several texts of the app in one, with commas, or with semicolons where they are sentences. */
  function list(value) {
    if (value.includes('; ')) return value.split('; ').map(translateMessage).join('; ');
    const found = translateMessage(value);
    return found === value ? value.split(', ').map(translateMessage).join(', ') : found;
  }

  /** The translation of a text the language file has, or null. `strict`: no value may run on into the next sentence. */
  function whole(text, strict = true) {
    if (Object.hasOwn(texts, text)) return fill(texts[text], {});
    for (const { text: key, places, expression } of allPatterns()) {
      const match = expression.exec(text);
      if (!match) continue;
      const values = Object.fromEntries(places.map((place, number) => [place, match[number + 1]]));
      const mayRunOn = LONG.includes(places.at(-1)) && key.endsWith('}') ? places.at(-1) : null;
      if (strict && Object.entries(values).some(([place, value]) => place !== mayRunOn && NEXT_SENTENCE.test(value))) continue;
      if (values.message) values.message = translateMessage(values.message);
      if (values.messages) values.messages = list(values.messages);
      return fill(texts[key], values);
    }
    return null;
  }

  function translated(text) {
    const step = /^\[\d+\/\d+\] /.exec(text)?.[0];  // "[2/5] " in front of the state of one file of several
    if (step) return step + translateMessage(text.slice(step.length));
    const found = whole(text);
    if (found !== null) return found;
    // Several sentences that were put together: translate the longest runs that are known.
    const parts = text.split(/((?<=[.!?…])\s+|\n+)/);
    let result = '', at = 0;
    while (parts.length > 1 && at < parts.length) {
      let run = null, end = parts.length + 2;
      do {
        end -= 2;
        if (at > 0 || end < parts.length) run = whole(parts.slice(at, end).join(''));
      } while (run === null && end > at + 1);
      result += (run ?? parts[at]) + (parts[end] ?? '');
      at = end + 1;
    }
    return result && result !== text ? result : whole(text, false) ?? text;
  }

  function translateMessage(text) {
    if (language === 'en' || typeof text !== 'string' || !text) return text;
    if (!known.has(text)) {
      if (known.size > 2000) known.clear();
      known.set(text, translated(text));
    }
    return known.get(text);
  }

  Object.assign(root, { APP_LOCALE: locale, T, Tn, translateMessage });
  if (typeof module !== 'undefined') module.exports = { T, Tn, translateMessage };
})(globalThis);
