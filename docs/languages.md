# Languages of the app's screens

The code is written in English. A language is one file, `static/languages/<code>.json`, where `<code>` is the short code of the language, such as `el` or `ko`. `name` is what the language calls itself in Settings, and `texts` has every English text with its translation. A text that is missing in a file shows in English.

This is only about the screens. The languages for captions and translation are in `creator_composition.LANGUAGES` and `ai_core/translate.py`.

## Add a language

1. Copy `static/languages/el.json` to a file with the new code, and change `name`.
2. Translate the text after each colon. Keep the English text before it, and keep the names in braces.
3. Run the two tests below. Nothing else has to change: Settings offers every file in the folder.

A text with `{count}` can have one form for each kind of number: `{"one": "{count} αρχείο", "other": "{count} αρχεία"}`. Russian also has `few` and `many`. The scripts know the rules of every language from the browser. `languages.py`, for the Windows parts, knows them for the languages the app has: for a new language with other rules than "1 is one, the rest is other", add its rule to `_form` and its examples to `counts` in `tests/fixtures/language_examples.json`.

Chinese, Japanese and Korean share characters that each of them draws differently, so each has its own font of Windows in `static/app_shell.css`. A new language with its own letters may need a line there too.

## Write a new text

| Where | How |
| --- | --- |
| Page templates | Write it in English. `languages.page` translates texts and the attributes in `SHOWN_ATTRIBUTES`. Put `translate="no"` on an element whose text stays as it is. |
| Scripts | `T('Saved to {place}', { place })`, and `Tn(count, '{count} post', '{count} posts')` for a number. The second text of `Tn` is the one to translate. |
| Python | Write it in English as one whole sentence, with an f-string for values. It is translated where it is shown: by `translateMessage` in the scripts and by `win_desktop.py`. |
| Styles | No texts. Use `content: attr(data-…)`. |

Then add the text to every language file. In a language file `{message}` stands for another text of the app, which is translated too, and `{messages}` for a list of them.

Do not compare messages in the code after they were translated, and do not save a translated text in a project or in settings.

## Tests

```
python -m unittest discover -s tests -p "test_languages.py"
node tests/test_languages.js
```

They list each text that a language file does not have, with its place in the code. If nobody reads the string on a screen, add it to `tests/fixtures/texts_not_translated.json` instead: `names` for names that are the same everywhere, `python` and `scripts` for strings inside the code.
