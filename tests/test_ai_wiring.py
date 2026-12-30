"""v5 AI wiring: every AI feature goes through ai_core (no silent downloads), plus the setup UI hooks."""
import tests._isolation  # Must precede application imports.
import ast
import json
import re
import unittest
from pathlib import Path
from unittest.mock import patch

import ai_runtime
from ai_core import settings
from ai_core import translate as ai_translate
from ai_core.errors import AIUnavailable, InvalidAnswer, ModelMissing
from assets import lyric_tracks
from flask import Flask
from routes_ai import register_ai_routes
from tests import test_lyric_tracks
from tests._ai_support import IsolatedAIMixin

ROOT = Path(__file__).resolve().parents[1]
APP_SOURCES = [p for p in [*ROOT.glob('*.py'), *(ROOT / 'assets').glob('*.py'), *(ROOT / 'ai_core').glob('*.py')]]


def read(relative):
    return (ROOT / relative).read_text(encoding='utf-8')


def absent(test, needle, text, where):
    test.assertFalse(needle in text, f'{needle!r} must not appear in {where}')


def present(test, needle, text, where):
    test.assertTrue(needle in text, f'{needle!r} missing from {where}')


class NoSilentDownloadTests(unittest.TestCase):
    def test_legacy_download_paths_are_gone_from_app_code(self):
        patterns = {'whisper.load_model(': re.compile(r'(?<![\w.])whisper\.load_model\('),
                    'hf_hub_download(': re.compile(r'hf_hub_download\('),
                    'BLIP-large': re.compile(r'blip-image-captioning-large')}
        for source in APP_SOURCES:
            text = source.read_text(encoding='utf-8')
            for name, pattern in patterns.items():
                with self.subTest(file=source.name, pattern=name):
                    self.assertIsNone(pattern.search(text))

    def test_legacy_llama_stack_is_removed(self):
        app = read('app_local.py')
        for name in ('def get_llm', 'def llm_generate', 'def get_whisper', 'llama-3.2-1b', 'llama-3-8b', 'Llama('):
            absent(self, name, app, 'app')
        index = read('templates/index.html')
        absent(self, 'llama-3.2-1b', index, 'index')
        absent(self, 'llama-3-8b', index, 'index')
        absent(self, 'llmModelDownloader', index, 'index')

    def test_captions_use_ai_core_speech_and_translation(self):
        captions = read('captions.py')
        present(self, 'from ai_core import asr', captions, 'captions')
        absent(self, 'get_whisper', captions, 'captions')
        absent(self, 'lyric_translation', captions, 'captions')
        absent(self, 'translation-setup', captions, 'captions')


class HelperAndSubtitleTests(unittest.TestCase):
    def helper_generate(self):
        tree = ast.parse(read('app_local.py'))
        node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'helper_generate')
        namespace = {}
        exec(compile(ast.Module(body=[node], type_ignores=[]), 'app_local.py', 'exec'), namespace)
        return namespace['helper_generate']

    def test_translate_srt_keeps_cue_numbers_and_times_out_of_the_model(self):
        srt = '1\n00:00:00,000 --> 00:00:01,000\nΓεια σου\n\n2\n00:00:01,000 --> 00:00:02,000\nHello\n\n'
        def translate(lines, target, **options):
            self.assertEqual(target, 'English')
            self.assertNotIn('-->', json.dumps(lines))
            return {line['id']: {'text': f'T{line["id"]}', 'note': '', 'route': 'translator'} for line in lines}
        with patch.object(ai_translate, 'translate_lines', side_effect=translate):
            result = ai_runtime.translate_srt(srt, 'English')
        self.assertEqual(result, '1\n00:00:00,000 --> 00:00:01,000\nT0\n\n2\n00:00:01,000 --> 00:00:02,000\nT1\n\n')
        with patch.object(ai_translate, 'translate_lines', return_value={'0': {'text': '00:01 --> 00:02'}, '1': {'text': 'x'}}):
            with self.assertRaises(RuntimeError):
                ai_runtime.translate_srt(srt, 'English')

    def test_segments_to_srt(self):
        stamp = lambda s: f'{s:.1f}'
        text = ai_runtime.segments_to_srt([{'start': 0, 'end': 1, 'text': ' Hi '}, {'text': ' '}, 'bad'], stamp)
        self.assertEqual(text, '1\n0.0 --> 1.0\nHi\n\n')


class CompareLineTests(unittest.TestCase):
    def test_translator_and_helper_side_by_side(self):
        def resolve(role, model=None, target=None):
            return {'model': 'translategemma:12b' if role == 'translator' else 'qwen3:14b', 'backend': 'ollama',
                    'prompt_format': 'translategemma' if role == 'translator' else None}
        def chat(role, messages, **options):
            if role == 'translator':
                return {'content': 'Hello you', 'model': 'translategemma:12b'}
            return {'content': json.dumps({'lines': [{'id': '1', 'text': 'Hi there', 'note': ''}]}), 'model': 'qwen3:14b'}
        with patch.object(ai_translate.llm, 'resolve', side_effect=resolve), patch.object(ai_translate.llm, 'chat', side_effect=chat):
            result = ai_translate.compare_line('Γεια σου', 'en')
        self.assertEqual(result['translator']['text'], 'Hello you')
        self.assertEqual(result['helper']['text'], 'Hi there')
        self.assertEqual(result['source_language'], 'el')

    def test_another_version_comes_from_the_model_that_did_not_write_the_line(self):
        asked = []
        answers = {'translator': 'I miss you tonight', 'helper': 'Tonight I long for you'}

        def resolve(role, model=None, target=None):
            return {'model': 'big-one' if role == 'translator' else 'qwen3:14b', 'backend': 'ollama', 'prompt_format': None}

        def chat(role, messages, **options):
            asked.append(role)
            return {'content': json.dumps({'lines': [{'id': '1', 'text': answers[role], 'note': ''}]}), 'model': role}
        with patch.object(ai_translate.llm, 'resolve', side_effect=resolve), patch.object(ai_translate.llm, 'chat', side_effect=chat):
            self.assertEqual(ai_translate.another_version('보고 싶어', 'en', answers['translator']), {'text': answers['helper'], 'model': 'qwen3:14b'})
            self.assertEqual(asked, ['helper'])  # only one model is loaded
            self.assertEqual(ai_translate.another_version('보고 싶어 tonight', 'en', answers['helper'])['text'], answers['translator'])
            # After picking the other one, asking again offers the first model's.
            self.assertEqual(ai_translate.another_version('보고 싶어', 'en', 'tonight I long for you.')['model'], 'big-one')
            answers['helper'] = answers['translator']
            self.assertIsNone(ai_translate.another_version('보고 싶어', 'en', answers['translator'])['text'])
        with patch.object(ai_translate.llm, 'resolve', return_value={'model': 'only', 'backend': 'ollama', 'prompt_format': None}):
            self.assertIsNone(ai_translate.second_model())
            with self.assertRaises(AIUnavailable):
                ai_translate.another_version('보고 싶어', 'en', 'x')

    def test_another_version_in_greek_comes_from_the_other_translator(self):
        asked = []

        def resolve(role, model=None, target=None):
            name = model or ('qwen3:14b' if role == 'helper' else 'translategemma:12b' if target == 'el' else 'gemma4:12b')
            return {'model': name, 'backend': 'ollama', 'translates_mixed_lines': name == 'gemma4:12b',
                    'prompt_format': 'translategemma' if name.startswith('translategemma') else None}

        def chat(role, messages, model=None, schema=None, **options):
            asked.append(model)
            if schema:
                return {'content': json.dumps({'lines': [{'id': '1', 'text': 'Μου λείπεις', 'note': ''}]}), 'model': model}
            return {'content': 'Σε νοσταλγώ', 'model': model}
        with patch.object(ai_translate.llm, 'resolve', side_effect=resolve), patch.object(ai_translate.llm, 'chat', side_effect=chat):
            self.assertEqual(ai_translate.second_model(None, 'el'), 'gemma4:12b')
            self.assertEqual(ai_translate.second_model('gemma4:12b', 'el'), 'translategemma:12b')
            self.assertEqual(ai_translate.second_model(None, 'en'), 'qwen3:14b')
            for line in ('I miss you', 'I miss you, μωρό μου'):
                self.assertEqual(ai_translate.another_version(line, 'el', 'Σε νοσταλγώ'), {'text': 'Μου λείπεις', 'model': 'gemma4:12b'})
            self.assertEqual(asked, ['gemma4:12b'] * 2)
            self.assertEqual(ai_translate.another_version('I miss you', 'el', 'Μου λείπεις')['model'], 'translategemma:12b')
            side = ai_translate.compare_line('Bonjour', 'el', roles=('translator',))['translator']
            self.assertEqual((side['text'], side['model']), ('Σε νοσταλγώ', 'translategemma:12b'))

    def test_one_side_missing_is_reported_and_both_missing_raises(self):
        def resolve(role, model=None, target=None):
            if role == 'translator':
                raise ModelMissing('No translator', setup_hint='translategemma:12b')
            return {'model': 'qwen3:14b', 'backend': 'ollama', 'prompt_format': None}
        answer = {'content': json.dumps({'lines': [{'id': '1', 'text': 'Hi', 'note': ''}]}), 'model': 'qwen3:14b'}
        with patch.object(ai_translate.llm, 'resolve', side_effect=resolve), patch.object(ai_translate.llm, 'chat', return_value=answer):
            result = ai_translate.compare_line('Γεια', 'en')
        self.assertEqual(result['translator'], {'error': 'No translator', 'setup_hint': 'translategemma:12b'})
        with patch.object(ai_translate.llm, 'resolve', side_effect=ModelMissing('Nothing installed', setup_hint='qwen3-4b')):
            with self.assertRaises(AIUnavailable):
                ai_translate.compare_line('Γεια', 'en')


class CaptionsAIWorkflowTests(unittest.TestCase):
    setUp = test_lyric_tracks.TrackWorkflowTests.setUp
    tearDown = test_lyric_tracks.TrackWorkflowTests.tearDown
    wait = test_lyric_tracks.TrackWorkflowTests.wait
    j = test_lyric_tracks.TrackWorkflowTests.j
    karaoke_project = test_lyric_tracks.TrackWorkflowTests.karaoke_project

    def test_translation_models_list_roles_auto_choice_and_setup_item(self):
        models = [{'name': 'qwen3:14b', 'backend': 'ollama', 'item_id': 'qwen3:14b', 'capabilities': ['tools'], 'local': True},
                  {'name': 'custom:7b', 'backend': 'ollama', 'item_id': None, 'capabilities': ['completion', 'vision'], 'local': True}]
        with patch('captions.ai_llm.available_models', return_value=models), \
                patch('captions.ai_llm.resolve', return_value={'model': 'qwen3:14b', 'backend': 'ollama'}), \
                patch('captions.ai_hardware.current_profile', return_value='gpu_high'), \
                patch('captions.ai_hardware.detect', return_value={}):
            data = self.client.get('/api/captions/translation-models').json
        self.assertEqual(data['models'][0]['roles'], ['helper', 'translator'])
        self.assertEqual(data['models'][1]['roles'], ['translator'])
        auto = data['auto']
        self.assertEqual((auto['available'], auto['model'], auto['title']), (True, 'qwen3:14b', 'Qwen3 14B'))
        self.assertIn('Another version', auto['difference'])
        self.assertEqual(auto['suggestions'], [], 'Only a model that did well in a test is suggested')
        self.assertEqual(data['setup']['item_id'], 'gemma4:12b')
        with patch('captions.ai_llm.available_models', return_value=[{'name': 'gemma4:12b', 'backend': 'ollama', 'item_id': 'gemma4:12b', 'local': True}]), \
                patch('captions.ai_llm.resolve', return_value={'model': 'gemma4:12b', 'backend': 'ollama'}), \
                patch('captions.ai_hardware.current_profile', return_value='gpu_high'), \
                patch('captions.ai_hardware.detect', return_value={}):
            self.assertIsNone(self.client.get('/api/captions/translation-models').json['setup'], 'Nothing to set up when it is there')
        with patch('captions.ai_llm.available_models', return_value=models), \
                patch('captions.ai_llm.resolve', return_value={'model': 'translategemma:12b', 'backend': 'ollama'}) as resolve, \
                patch('captions.ai_hardware.current_profile', return_value='gpu_high'), \
                patch('captions.ai_hardware.detect', return_value={}):
            greek = self.client.get('/api/captions/translation-models?language=el').json
        resolve.assert_called_once_with('translator', model=None, target='el')
        self.assertEqual(greek['setup']['item_id'], 'translategemma:12b')

    def test_legacy_setup_route_is_gone_and_legacy_model_maps_to_catalog(self):
        pid, data = self.karaoke_project()
        self.assertEqual(self.client.post(f'/api/captions/{pid}/translation-setup', json={'revision': data['revision']}).status_code, 404)
        data['translation_settings'] = dict(model='qwen3-4b-local')
        data = self.client.put('/api/captions/' + pid, json=data).json
        with patch('captions.ai_translate.translate_lines',
                   side_effect=lambda lines, *a, **k: {l['id']: dict(text='x', note='', route='translator') for l in lines}) as model:
            self.client.post(f'/api/captions/{pid}/translate', json=dict(revision=data['revision'], language='en'))
            proposed = self.wait(pid)
        self.assertEqual(model.call_args.kwargs['model'], 'qwen3-4b')
        self.assertIn('Hello\nworld', model.call_args.kwargs['context'])  # whole song fits
        self.assertEqual(next(iter(proposed['translation_proposal']['lines'].values()))['route'], 'translator')

    def test_translate_ab_returns_both_sides_without_saving(self):
        pid, data = self.karaoke_project()
        cue = data['cues'][1]
        result = {'kind': 'single', 'source_language': 'el', 'translator': {'text': 'A'}, 'helper': {'text': 'B'}}
        with patch('captions.ai_translate.compare_line', return_value=result) as compare:
            response = self.client.post(f'/api/captions/{pid}/translate-ab', json={'cue_id': cue['id'], 'language': 'en'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual((response.json['translator']['text'], response.json['helper']['text']), ('A', 'B'))
        self.assertEqual(compare.call_args.kwargs['before'], data['cues'][0]['text'])
        self.assertEqual(self.client.get('/api/captions/' + pid).json['cues'], data['cues'])
        self.assertEqual(self.client.post(f'/api/captions/{pid}/translate-ab', json={'cue_id': 'nope'}).status_code, 400)
        with patch('captions.ai_translate.compare_line', side_effect=ModelMissing('No local model', setup_hint='qwen3-4b')):
            missing = self.client.post(f'/api/captions/{pid}/translate-ab', json={'cue_id': cue['id']})
        self.assertEqual((missing.status_code, missing.json['setup_hint']), (424, 'qwen3-4b'))

    def test_another_version_route_saves_nothing_and_names_the_model(self):
        pid, data = self.karaoke_project()
        cue = data['cues'][1]
        with patch('captions.ai_translate.another_version', return_value={'text': 'B', 'model': 'qwen3:14b'}) as other:
            response = self.client.post(f'/api/captions/{pid}/another-version', json={'cue_id': cue['id'], 'language': 'en', 'current': 'A'})
        self.assertEqual(response.json, {'text': 'B', 'model': 'Qwen3 14B'})
        self.assertEqual(other.call_args.args, (cue['text'], 'en', 'A'))
        self.assertEqual(self.client.get('/api/captions/' + pid).json['cues'], data['cues'])
        self.assertEqual(self.client.post(f'/api/captions/{pid}/another-version', json={'cue_id': 'nope'}).status_code, 400)
        with patch('captions.ai_translate.second_model', return_value='qwen3:14b'):
            self.assertEqual(self.client.get(f'/api/captions/{pid}/another-version').json, {'model': 'qwen3:14b'})
        with patch('captions.ai_translate.second_model', return_value='gemma4:12b') as second:
            self.client.get(f'/api/captions/{pid}/another-version?language=el')
        self.assertEqual(second.call_args.args, (None, 'el'))

    def check_chat(self, answers, asked):
        def chat(role, messages, model=None, schema=None, **options):
            asked.append(model)
            return {'content': answers.pop(0) if isinstance(answers[0], str) else json.dumps(answers.pop(0)), 'model': model}
        return patch.object(ai_translate.llm, 'chat', side_effect=chat)

    def test_check_models_need_the_pair_that_did_well(self):
        def plan(names, writer, target):
            with patch.object(ai_translate.llm, 'available_models', return_value=[{'name': n} for n in names]), \
                    patch.object(ai_translate.llm, 'resolve', return_value={'model': writer}):
                return ai_translate.check_models(target)
        both = ['gemma4:12b', 'translategemma:12b']
        self.assertEqual(plan(both, 'translategemma:12b', 'el'), {'writer': 'translategemma:12b', 'checker': 'gemma4:12b', 'other': None})
        self.assertEqual(plan(both, 'gemma4:12b', 'en')['other'], 'translategemma:12b')
        self.assertIsNone(plan(['gemma4:12b', 'qwen3:14b'], 'gemma4:12b', 'en'))  # nobody checks their own work
        self.assertIsNone(plan(['translategemma:12b', 'qwen3:14b'], 'translategemma:12b', 'el'))
        with patch.object(ai_translate.llm, 'resolve', side_effect=AIUnavailable('none')):
            self.assertIsNone(ai_translate.check_models('en'))

    def test_songs_in_other_alphabets_go_to_the_usual_translator_for_greek(self):
        with patch.object(ai_translate.llm, 'resolve', return_value={'model': 'gemma4:12b'}) as resolve:
            self.assertEqual(ai_translate.model_for_song(['보고 싶어', '사랑해 baby', '가지 마', 'Stay', 'Μείνε'], 'el'), 'gemma4:12b')
            self.assertIsNone(ai_translate.model_for_song(['보고 싶어', 'Stay with me', 'All night', 'Μείνε'], 'el'))
            self.assertIsNone(ai_translate.model_for_song(['보고 싶어'], 'en'))
            self.assertIsNone(ai_translate.model_for_song([], 'el'))
        self.assertEqual(resolve.call_args.args, ('translator',))
        with patch.object(ai_translate.llm, 'resolve', side_effect=AIUnavailable('none')):
            self.assertIsNone(ai_translate.model_for_song(['보고 싶어'], 'el'))

    def test_menu_names_the_translator_that_the_song_gets(self):
        pid, _ = self.karaoke_project()
        with patch('captions.ai_translate.model_for_song', return_value='gemma4:12b') as chosen, \
                patch('captions.ai_llm.resolve', side_effect=lambda role, model=None, target=None: {'model': model or 'translategemma:12b', 'backend': 'ollama'}):
            self.assertEqual(self.client.get(f'/api/captions/translation-models?language=el&project={pid}').json['auto']['model'], 'gemma4:12b')
        self.assertEqual(chosen.call_args.args, (['Hello\nworld', 'Γεια σου'], 'el'))

    def test_second_check_keeps_only_suggestions_that_win_twice(self):
        lines = [{'id': 'a', 'text': 'Bring your coat', 'now': 'Φέρτε το παλτό σας'}, {'id': 'b', 'text': 'All night', 'now': 'Όλη νύχτα'},
                 {'id': 'c', 'text': 'Hold me', 'now': 'Κράτα με'}]
        found = {'fixes': [{'id': '1', 'reason': 'The polite plural is wrong here.', 'mistake': 'grammar', 'text': 'Φέρε το παλτό σου'},
                           {'id': '2', 'reason': 'x', 'mistake': 'unnatural', 'text': 'Ολονυχτίς'},
                           {'id': '3', 'reason': 'x', 'mistake': 'grammar', 'text': 'κράτα με.'}]}  # the same words are no fix

        def pick(first, second):
            return {'lines': [{'id': '1', 'reason': '', 'mistake': 'grammar', 'better': first},
                              {'id': '2', 'reason': '', 'mistake': 'none', 'better': second}]}
        asked = []
        with self.check_chat([found, pick('B', 'B'), pick('A', 'B')], asked):
            fixes = ai_translate.second_check(lines, 'el', {'checker': 'gemma4:12b', 'other': None})
        self.assertEqual(fixes, {'a': {'text': 'Φέρε το παλτό σου', 'mistake': 'grammar', 'reason': 'The polite plural is wrong here.'}})
        self.assertEqual(asked, ['gemma4:12b'] * 3)
        with self.check_chat([{'fixes': []}], []):
            self.assertEqual(ai_translate.second_check(lines, 'el', {'checker': 'gemma4:12b', 'other': None}), {})
        with self.check_chat(['not json'], []), self.assertRaises(AIUnavailable):
            ai_translate.second_check(lines, 'el', {'checker': 'gemma4:12b', 'other': None})

    def test_second_check_compares_with_another_version_when_the_checker_wrote_the_first(self):
        lines = [{'id': 'a', 'text': 'Κλείσαμε το παράθυρο', 'now': 'We locked the window'}, {'id': 'b', 'text': 'Σε θυμάμαι', 'now': 'I remember you'}]
        versions = {'a': {'text': 'We closed the window', 'route': 'translator'}, 'b': {'text': 'I remember you', 'route': 'translator'}}
        stages, answer = [], {'id': '1', 'mistake': 'wrong_meaning'}
        with patch.object(ai_translate, 'translate_lines', return_value=versions) as other, \
                self.check_chat([{'lines': [{**answer, 'reason': 'Closed, not locked.', 'better': 'B'}]},
                                 {'lines': [{**answer, 'reason': 'B is wrong.', 'better': 'A'}]}], []):
            fixes = ai_translate.second_check(lines, 'en', {'checker': 'gemma4:12b', 'other': 'translategemma:12b'},
                                              progress=lambda *stage: stages.append(stage))
        self.assertEqual(other.call_args.kwargs['model'], 'translategemma:12b')
        self.assertEqual(fixes, {'a': {'text': 'We closed the window', 'mistake': 'wrong_meaning', 'reason': 'Closed, not locked.'}})
        self.assertEqual(stages, [('other', 0, 2), ('pick', 0, 1)])
        self.assertEqual(ai_translate._reason('A says more than B'), '')
        self.assertEqual(ai_translate._reason('The first option is stiff, the second option is not.'), 'The current line is stiff, the suggestion is not.')

    def test_second_check_asks_about_fewer_lines_when_the_answer_is_broken(self):
        lines = [{'id': str(n), 'text': f'line {n}', 'now': f'γραμμή {n}'} for n in range(3)]
        sizes = []

        def chat(role, messages, **options):
            sizes.append(len(json.loads(messages[1]['content'])['lines']))
            raise InvalidAnswer('broken')
        with patch.object(ai_translate.llm, 'chat', side_effect=chat):
            self.assertEqual(ai_translate.second_check(lines, 'el', {'checker': 'gemma4:12b', 'other': None}), {})
        self.assertEqual(sizes, [3, 1, 2, 1, 1])

    def test_second_check_route_changes_only_picked_lines(self):
        pid, data = self.karaoke_project()
        for cue, text, locked in ((data['cues'][0], 'Γεια κόσμε', False), (data['cues'][1], 'Mine', True)):
            cue['translations'] = {'el': lyric_tracks.make_translation(text, cue['text'], 'approved', locked)}
        data = self.client.put('/api/captions/' + pid, json=data).json
        first, plan = data['cues'][0]['id'], {'writer': 'w', 'checker': 'gemma4:12b', 'other': None}
        url = f'/api/captions/{pid}/translation-check'
        with patch('captions.ai_translate.check_models', return_value=None):
            self.assertEqual(self.client.get(url + '?language=el').json, {'model': None, 'helps': False})
            self.assertEqual(self.client.post(url, json={'revision': data['revision'], 'language': 'el'}).status_code, 424)

        def check(found):
            def run(lines, *args, progress=None, **kwargs):
                progress('find', 0, len(lines))
                return found
            with patch('captions.ai_translate.check_models', return_value=plan), \
                    patch('captions.ai_translate.second_check', side_effect=run) as model:
                self.assertEqual(self.client.get(url + '?language=el').json, {'model': 'Gemma 4 12B', 'helps': True})
                revision = self.client.get('/api/captions/' + pid).json['revision']
                self.assertEqual(self.client.post(url, json={'revision': revision, 'language': 'el'}).status_code, 202)
                return self.wait(pid), model
        checked, model = check({})
        self.assertNotIn('translation_check', checked)
        self.assertEqual(checked['status'], 'The second check found nothing to change.')
        self.assertEqual([line['now'] for line in model.call_args.args[0]], ['Γεια κόσμε'])  # a line written by hand is left alone
        fix = {'text': 'Γεια σου, κόσμε', 'mistake': 'unnatural', 'reason': 'r'}
        checked, _ = check({first: fix})
        self.assertEqual(checked['cues'], data['cues'])
        found = checked['translation_check']
        self.assertEqual(found['fixes'], [{'ids': [first], 'source': data['cues'][0]['text'], 'now': 'Γεια κόσμε', **fix}])
        body = {'id': found['id'], 'revision': checked['revision'], 'accept': [0]}
        self.assertEqual(self.client.post(url + '/finish', json={**body, 'revision': -1}).status_code, 409)
        self.assertEqual(self.client.post(url + '/finish', json={**body, 'accept': [1]}).status_code, 400)
        done = self.client.post(url + '/finish', json=body).json
        entry = done['cues'][0]['translations']['el']
        self.assertEqual((entry['text'], entry['status'], entry['locked']), ('Γεια σου, κόσμε', 'approved', True))
        self.assertEqual(done['cues'][1], data['cues'][1])
        self.assertNotIn('translation_check', done)
        self.assertEqual(self.client.post(url, json={'revision': done['revision'], 'language': 'xx'}).status_code, 400)
        self.assertEqual(self.client.post(url, json={'revision': -1, 'language': 'el'}).status_code, 409)
        with patch('captions.ai_translate.check_models', return_value=plan):
            self.client.post(url, json={'revision': done['revision'], 'language': 'el'})
            self.assertIn('no translation to check', self.wait(pid, 'error')['status'])

    def test_second_check_leaves_lines_that_changed_after_it(self):
        pid, data = self.karaoke_project()
        cue = data['cues'][0]
        cue['translations'] = {'el': lyric_tracks.make_translation('Γεια', cue['text'], 'approved', False)}
        data = self.client.put('/api/captions/' + pid, json=data).json
        plan, url = {'writer': 'w', 'checker': 'gemma4:12b', 'other': None}, f'/api/captions/{pid}/translation-check'
        with patch('captions.ai_translate.check_models', return_value=plan), \
                patch('captions.ai_translate.second_check', return_value={data['cues'][0]['id']: {'text': 'Χαίρε', 'mistake': '', 'reason': ''}}):
            self.client.post(url, json={'revision': data['revision'], 'language': 'el'})
            checked = self.wait(pid)
        checked['cues'][0]['translations']['el'] = lyric_tracks.make_translation('Δικό μου', cue['text'], 'approved', True)
        saved = self.client.put('/api/captions/' + pid, json=checked).json
        done = self.client.post(url + '/finish', json={'id': checked['translation_check']['id'], 'revision': saved['revision'], 'accept': [0]}).json
        self.assertEqual(done['cues'][0]['translations']['el']['text'], 'Δικό μου')

    def test_missing_speech_model_fails_job_with_setup_hint(self):
        pid, data = self.karaoke_project()
        with patch('captions.asr.align_words', side_effect=ModelMissing('No speech model is installed.', setup_hint='whisper-small')):
            self.client.post(f'/api/captions/{pid}/karaoke', json={'revision': data['revision'], 'language': 'en'})
            failed = self.wait(pid, 'error')
        self.assertIn('No speech model', failed['status'])
        self.assertEqual(failed['setup_hint'], 'whisper-small')
        self.assertEqual(failed['cues'], data['cues'])


class SettingsNoticeTests(IsolatedAIMixin, unittest.TestCase):
    def test_notices_persist(self):
        app = Flask('ai')
        register_ai_routes(app)
        client = app.test_client()
        response = client.post('/api/ai/settings', json={'notices': {'download_copyright': True}})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json['notices']['download_copyright'])
        self.assertTrue(settings.load()['notices']['download_copyright'])
        self.assertEqual(client.post('/api/ai/settings', json={'notices': {'other': True}}).status_code, 400)


class SetupUIStaticTests(unittest.TestCase):
    def test_setup_assets_are_included_on_every_page(self):
        for page in ('templates/index.html', 'templates/captions.html'):
            html = read(page)
            with self.subTest(page=page):
                present(self, '/static/ai_setup.js', html, 'html')
                present(self, '/static/ai_setup.css', html, 'html')

    def test_downloads_name_their_licenses_and_accept(self):
        script = read('static/ai_setup.js')
        for expected in ('/api/install_ai/notice', 'accept: true', '/api/ai/install', 'accept_license',
                         '/api/ai/setup', 'With the download you accept the licenses of its parts.', '/api/ai/storage', '/api/ai/remove', '/api/ai/engines',
                         'window.openAISetup', 'window.openAIStorage', 'window.openAIEngines', 'window.ensureNoticeAccepted',
                         'Personal / non-commercial use only'):
            present(self, expected, script, 'script')
        index = read('templates/index.html')
        trigger = index[index.index('function triggerAiInstall'):]
        present(self, 'openAISetup', trigger[:400], 'trigger[:400]')
        absent(self, "fetch('/api/install_ai', { method: 'POST' })", index, 'index')

    def test_sync_tracking_ui_is_hoisted(self):
        index = read('templates/index.html')
        absent(self, "typeof syncTrackingUI === 'function'", index, 'index')
        absent(self, 'Characters (@Airi)', index, 'index')

    def test_shell_assets_and_settings_section(self):
        for page in ('templates/index.html', 'templates/captions.html'):
            html = read(page)
            with self.subTest(page=page):
                present(self, '/static/app_shell.css', html, 'html')
                present(self, '/static/app_shell.js', html, 'html')
        index = read('templates/index.html')
        present(self, 'id="section-settings"', index, 'index')


if __name__ == '__main__':
    unittest.main()
