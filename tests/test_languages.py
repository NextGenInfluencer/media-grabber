"""The languages of the app's screens: how texts are translated, and that no text is missing in any language."""
import ast
import json
import re
import unittest
from pathlib import Path
from unittest.mock import patch

import tests._isolation  # Must precede application imports.
import app_local
import languages

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'tests' / 'fixtures'
# Texts that stay the same in every language, and strings in the Python code that nobody reads on a screen.
KEPT = json.loads((FIXTURES / 'texts_not_translated.json').read_text(encoding='utf-8'))
LANGUAGES = [code for code in languages.available() if code != languages.ENGLISH]
NOT_MESSAGES = re.compile(r'(^|\.)(compile|route|get|post|delete|sub|match|search|findall|split|startswith|endswith|print|debug'
                          r'|info|warning|exception|strptime|strftime|add_argument|execute|Popen|getenv)$')

CODE = re.compile(r'\w=|\]\w|\\|^\S*$|^import ')  # filters of FFmpeg, file names, addresses and the like


def shape(text):
    """A text with its places for values left open, because the code and the language file name them differently.

    "[2/5] " in front of a state is no part of the text, and values that stand together are one place.
    """
    return re.sub(r'^\{\}(?=[A-Z])', '', re.sub(r'(\{\}){2,}', '{}', languages.PLACE.sub('{}', text)))


def python_messages(source):
    """``(line, text)`` for every string in Python code that reads like a message."""
    tree, skipped = ast.parse(source), set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and ast.get_docstring(node, clean=False):
            skipped.add(node.body[0].value)
        elif isinstance(node, ast.JoinedStr):
            skipped.update(part for part in ast.walk(node) if part is not node and not isinstance(part, ast.JoinedStr)
                           and part in node.values)
        elif isinstance(node, ast.Call) and NOT_MESSAGES.search(ast.unparse(node.func)):
            skipped.update(part for part in ast.walk(node) if isinstance(part, (ast.Constant, ast.JoinedStr)))
    for node in ast.walk(tree):
        if node in skipped:
            continue
        if isinstance(node, ast.JoinedStr):
            text = ''.join(part.value if isinstance(part, ast.Constant) else '{}' for part in node.values)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            text = node.value
        else:
            continue
        words = text.replace('{}', ' ')
        if not CODE.search(words.strip()) and re.search(r'[A-Za-z]{2}[^{}<>\\=]*\s[^<>\\=]*[A-Za-z(]|[A-Za-z]{3}(\.\.\.|…)$|^[A-Z][a-z]+ing\b', words):
            yield node.lineno, text


class TranslatingTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(languages.use, languages.current())

    def test_messages_follow_the_same_rules_as_the_scripts(self):
        examples = json.loads((FIXTURES / 'language_examples.json').read_text(encoding='utf-8'))
        languages.use('el')
        with patch.object(languages, '_file', lambda code: {'name': 'Example', 'texts': examples['texts']}):
            languages._patterns.cache_clear()
            languages._translate.cache_clear()
            self.addCleanup(languages._patterns.cache_clear)
            self.addCleanup(languages._translate.cache_clear)
            for english, translated in examples['messages']:
                self.assertEqual(languages.translate(english), translated)

    def test_english_and_unknown_languages_leave_texts_alone(self):
        for code in ('en', 'xx', None):
            languages.use(code)
            self.assertEqual((languages.current(), languages.translate('Exit'), languages.page('<p>Exit</p>')), ('en', 'Exit', '<p>Exit</p>'))

    def test_page_changes_only_what_people_read(self):
        languages.use('el')
        self.assertEqual(
            languages.page('<html lang="en"><title>Exit</title><p title="Exit" onclick="if (a > 1) go(\'Exit\')"> Exit </p>'
                           '<option value="Exit" translate="no">Exit</option><script>say("Exit")</script><b>Unknown &amp; new</b>'),
            '<html lang="el"><title>Exit</title><p title="Έξοδος" onclick="if (a > 1) go(\'Exit\')"> Έξοδος </p>'
            '<option value="Exit" translate="no">Exit</option><script>say("Exit")</script><b>Unknown &amp; new</b>')

    def test_every_message_finds_its_own_translation(self):
        """With values filled in, no other text of the file may take a message of the app for itself."""
        in_code = {shape(text.strip()) for folder in ('.', 'ai_core', 'assets') for path in (ROOT / folder).glob('*.py')
                   for _, text in python_messages(path.read_text(encoding='utf-8'))}
        for code in LANGUAGES:
            languages.use(code)
            for text, translation in languages._file(code)['texts'].items():
                if shape(text) not in in_code:
                    continue
                values = {place: '7' for place in languages.PLACE.findall(text)}
                self.assertEqual(languages.translate(languages._fill(text, values, code)), languages._fill(translation, values, code), text)

    def test_number_forms_follow_the_rules_of_each_language(self):
        """The same counts as in test_languages.js, where the browser knows the rules."""
        for code, count, expected in json.loads((FIXTURES / 'language_examples.json').read_text(encoding='utf-8'))['counts']:
            with self.subTest(language=code, count=count):
                forms = {form: form for form in ('one', 'few', 'many', 'other')}
                self.assertEqual(languages._form(forms, count, code), expected)

    def test_russian_has_every_number_form(self):
        for text, translation in languages._file('ru')['texts'].items():
            if isinstance(translation, dict):
                self.assertEqual(sorted(translation), ['few', 'many', 'one', 'other'], text)

    def test_sample_of_a_style_has_two_words(self):
        """captions.js lights up the second word of the sample."""
        for code in LANGUAGES:
            self.assertEqual(len(languages._file(code)['texts']['Say hello'].split(' ')), 2, code)

    def test_question_when_the_app_closes(self):
        import app_exit
        languages.use('el')
        text = languages.translate(app_exit.question_text(['a download', 'an update of the download tools'], 2, True))
        self.assertIn('Τρέχουν ακόμα: μια λήψη, μια ενημέρωση των εργαλείων λήψης.', text)
        self.assertNotRegex(text.replace('Captions Studio', ''), '[a-z]')

    def test_values_have_the_same_places_in_every_language(self):
        for code in LANGUAGES:
            for text, translation in languages._file(code)['texts'].items():
                for form in translation.values() if isinstance(translation, dict) else [translation]:
                    self.assertEqual(sorted(languages.PLACE.findall(form)), sorted(languages.PLACE.findall(text)), f'{code}: {text}')
                    self.assertTrue(form.strip(), f'{code}: {text}')


class ChoiceTests(unittest.TestCase):
    def setUp(self):
        self.client = app_local.app.test_client()
        self.client.get('/')
        with self.client.session_transaction() as session:
            self.headers = {'X-Media-Token': session['api_token']}
        self.addCleanup(languages.use, languages.current())

    def test_choice_is_kept_and_shown_on_both_screens(self):
        answer = self.client.post('/api/language', json={'language': 'el'}, headers=self.headers)
        self.assertEqual((answer.status_code, answer.get_json()), (200, {'language': 'el'}))
        self.assertEqual(app_local.load_settings(app_local.APP_SETTINGS_FILE)['language'], 'el')
        for address, text in (('/', 'Οι λήψεις σου'), ('/captions', 'Στιλ υποτίτλων')):
            page = self.client.get(address).get_data(as_text=True)
            self.assertIn('<html lang="el">', page)
            self.assertIn(text, page)
        self.assertIn('Ρυθμίσεις', self.client.get('/texts.js').get_data(as_text=True))
        self.assertEqual(self.client.post('/api/language', json={'language': 'xx'}, headers=self.headers).status_code, 400)
        self.assertEqual(languages.current(), 'el')
        self.client.post('/api/language', json={'language': 'en'}, headers=self.headers)
        self.assertIn('<html lang="en">', self.client.get('/').get_data(as_text=True))

    def test_new_install_follows_windows(self):
        import locale
        with patch.dict(locale.windows_locale, {code: 'el_GR' for code in locale.windows_locale}):
            self.assertEqual(languages.of_windows(), 'el' if app_local.os.name == 'nt' else 'en')


class MissingTextsTests(unittest.TestCase):
    """What to do when one of these fails is in docs/languages.md."""

    def missing(self, found, kept):
        for code in LANGUAGES:
            known = {shape(text) for text in languages._file(code)['texts']}
            lines = sorted({f'{place}: {text}' for place, text in found if shape(text) not in known and shape(text) not in kept})
            with self.subTest(language=code):
                self.assertEqual(lines, [], f'\n{len(lines)} texts are not in static/languages/{code}.json:\n' + '\n'.join(lines))

    def test_pages(self):
        found = [(path.name, text) for path in sorted((ROOT / 'templates').glob('*.html'))
                 for text in languages.page_texts(re.sub(r'\{%.*?%\}', '', path.read_text(encoding='utf-8'), flags=re.S).replace('{{ version }}', '{version}'))
                 if re.search(r'[A-Za-z]{2}', text) and not text.startswith('{{')]
        self.assertGreater(len(found), 400)
        self.missing(found, set(KEPT['names']))

    def test_styles_hold_no_texts(self):
        """A style shows a text with ``content: attr(...)``, so that the page can translate it."""
        for path in (ROOT / 'static').glob('*.css'):
            self.assertEqual(re.findall(r'content: ?["\'][^"\']*[A-Za-z]{2}[^"\']*["\']', path.read_text(encoding='utf-8')), [], path.name)

    def test_messages_of_the_app(self):
        files = [path for folder in ('.', 'ai_core', 'assets') for path in sorted((ROOT / folder).glob('*.py')) if path.name != 'build_staging.py']
        found = [(f'{path.relative_to(ROOT).as_posix()}:{line}', text.strip()) for path in files
                 for line, text in python_messages(path.read_text(encoding='utf-8'))]
        self.assertGreater(len(found), 500)
        self.missing(found, {*KEPT['names'], *KEPT['python']})

    def test_one_and_several_differ_where_the_language_does(self):
        """``Tn`` looks up the text for several, so that one holds both forms."""
        for code in LANGUAGES:
            texts = languages._file(code)['texts']
            for path in [*(ROOT / 'static').glob('*.js'), *(ROOT / 'templates').glob('*.html')]:
                for one, several in re.findall(r"Tn\([^'\"]*?,\s*'((?:[^'\\]|\\.)*)',\s*'((?:[^'\\]|\\.)*)'", path.read_text(encoding='utf-8')):
                    if isinstance(texts.get(several), str) and isinstance(texts.get(one), str):
                        self.assertEqual(texts[one], texts[several], f'{code}: {path.name}: {several}')

    def test_names_of_languages(self):
        import creator_composition
        self.missing([('languages', name) for name in creator_composition.LANGUAGES.values()], set())

    def test_texts_of_the_ai_downloads(self):
        catalog = json.loads((ROOT / 'ai_core' / 'catalog.json').read_text(encoding='utf-8'))
        packs = json.loads((ROOT / 'ai_packs.json').read_text(encoding='utf-8'))
        found = [('ai_packs.json', packs['note'])]
        found += [('ai_packs.json', pack[key]) for pack in packs['packs'].values() for key in ('label', 'summary')]
        found += [('ai_packs.json', item['purpose']) for item in packs['items']]
        for item in catalog['items']:
            found += [('catalog.json', text) for text in (item['purpose'], *([item['difference']] if 'difference' in item else []),
                                                     *(one['text'] for one in item.get('suggestions', [])), *item.get('features', []))]
        found += [('catalog.json', entry['reason']) for entry in catalog['obsolete_files']]
        self.missing(found, set())


if __name__ == '__main__':
    unittest.main()
