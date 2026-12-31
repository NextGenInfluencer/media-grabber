/* Setups in Media Tools: every choice of the panel under one name. "Default" is always there and never changes.
 * The app keeps the saved ones (media_setups.py), so they are the same in every window. */
(root => {
  'use strict';

  /** The controls that belong to a setup. The picture that is open, its trim and who was clicked do not. */
  const FIELDS = ['convResize', 'convAutoCrop', 'convTrackingMode', 'convFormat', 'convPixels', 'convWidth', 'convHeight', 'convCompress', 'convVideoFilter', 'convFilmGrain',
    'convSharpen', 'convChromatic', 'convVignette', 'convMute', 'convVolume', 'convAudioEffect', 'convNoiseCancel', 'convVoiceIsolation', 'convBurnSubtitles', 'convCaptionLook', 'convCaptionPlace',
    'convExportSubtitles', 'convTranslateLang'];

  /** A setup with everything this version knows. What is missing, or no longer exists, is as in Default. */
  function complete(values, defaults, exists) {
    return Object.fromEntries(FIELDS.map(id => [id, values && id in values && exists(id, values[id]) ? values[id] : defaults[id]]));
  }
  const same = (one, other) => FIELDS.every(id => String(one[id]) === String(other[id]));
  if (typeof module !== 'undefined') module.exports = { FIELDS, complete, same };
  if (typeof document === 'undefined') return;

  const $ = id => document.getElementById(id);
  const list = $('setupList'), changed = $('setupChanged'), nameRow = $('setupNameRow'), nameField = $('setupName');
  const REMEMBERED = 'setting_convSetup';
  let saved = {}, chosen = '', applying = false;   // chosen: '' is Default

  const read = control => (control.type === 'checkbox' ? control.checked : control.value);
  const exists = (id, value) => (typeof value === 'boolean') === ($(id).type === 'checkbox')
    && ($(id).tagName !== 'SELECT' || [...$(id).options].some(option => option.value === value));
  const defaults = Object.fromEntries(FIELDS.map(id => {
    const control = $(id);
    if (control.tagName === 'SELECT') return [id, ([...control.options].find(option => option.defaultSelected) ?? control.options[0]).value];
    return [id, control.type === 'checkbox' ? control.defaultChecked : control.defaultValue];
  }));
  const now = () => Object.fromEntries(FIELDS.map(id => [id, id === 'convFormat' ? root.formatForMedia() : read($(id))]));
  const wanted = () => complete(saved[chosen], defaults, exists);

  async function api(method, body) {
    const response = await fetch('/api/convert/setups', { method, ...(body ? { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {}) });
    const answer = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(translateMessage(answer.error) || T('The app did not answer. Try again.'));
    return answer;
  }

  function show() {
    list.replaceChildren(new Option(T('Default'), ''), ...Object.keys(saved).map(name => new Option(name, name)));
    list.value = chosen;
    const differs = !same(now(), wanted());
    changed.classList.toggle('hidden', !differs);
    $('setupSave').classList.toggle('hidden', !differs || !nameRow.classList.contains('hidden'));
    $('setupDelete').classList.toggle('hidden', !chosen || differs);
  }

  function apply() {
    const values = wanted();
    applying = true;
    for (const id of FIELDS) {
      const control = $(id);
      if (id === 'convFormat') { root.setFormatForMedia(values[id]); continue; }
      if (control.type === 'checkbox') control.checked = values[id];
      else control.value = values[id];
      control.dispatchEvent(new Event('change', { bubbles: true }));
    }
    applying = false;
    show();
  }

  function choose(name) {
    chosen = name in saved ? name : '';
    localStorage.setItem(REMEMBERED, chosen);
    nameRow.classList.add('hidden');
    apply();
  }

  const failed = error => root.showToast(T('Not saved'), error.message);

  function askName() {
    nameRow.classList.remove('hidden');
    nameField.value = chosen;
    nameField.focus();
    nameField.select();
    sayReplaces();
    show();
  }
  function sayReplaces() {
    const name = nameField.value.trim();
    $('setupReplaces').textContent = name in saved ? T('This replaces "{name}".', { name }) : '';
  }
  async function save() {
    const name = nameField.value.trim();
    if (!name) { nameField.focus(); return; }
    try {
      const answer = await api('POST', { name, values: now() });
      saved = answer.setups;
      chosen = answer.name;
      localStorage.setItem(REMEMBERED, chosen);
      nameRow.classList.add('hidden');
      show();
      root.showToast(T('Setup saved'), chosen);
    } catch (error) { failed(error); }
  }
  async function remove() {
    if (!root.confirm(T('Delete the setup "{name}"?', { name: chosen }))) return;
    try {
      saved = (await api('DELETE', { name: chosen })).setups;
      choose('');
    } catch (error) { failed(error); }
  }

  list.addEventListener('change', event => { event.stopPropagation(); choose(list.value); });
  $('setupReset').onclick = () => { nameRow.classList.add('hidden'); apply(); };
  $('setupSave').onclick = askName;
  $('setupDelete').onclick = remove;
  $('setupNameSave').onclick = save;
  $('setupNameCancel').onclick = () => { nameRow.classList.add('hidden'); show(); };
  nameField.addEventListener('input', event => { event.stopPropagation(); sayReplaces(); });
  nameField.addEventListener('keydown', event => {
    if (event.key === 'Enter') { event.preventDefault(); save(); }
    if (event.key === 'Escape') { event.stopPropagation(); $('setupNameCancel').click(); }
  });
  for (const name of ['input', 'change']) $('converterForm').addEventListener(name, () => { if (!applying) show(); });
  root.showSetup = show;

  document.addEventListener('DOMContentLoaded', async () => {
    try { saved = (await api('GET')).setups; }
    catch (error) { console.warn('Could not read the saved setups', error); }
    choose(localStorage.getItem(REMEMBERED) || '');
  });
})(globalThis);
