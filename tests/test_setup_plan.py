"""What the setup screen says this PC needs: the goals, what is missing for each, and what one download brings."""
import tests._isolation  # noqa: F401  (must precede application imports)
import unittest
from unittest.mock import patch

from flask import Flask

import cutout
import routes_ai
from ai_core import catalog, engines, hardware, models, settings, setup_plan
from assets import ai_setup
from tests._ai_support import HIGH_INFO, LAPTOP_INFO, IsolatedAIMixin

MID_INFO = {**HIGH_INFO, 'vram_gb': 6.0, 'ram_gb': 16.0}
BASICS = {'engine-ollama', 'gemma4:12b', 'whisper-large-v3-turbo', 'uvr-kim-vocal-2'}


class SetupPlanTests(IsolatedAIMixin, unittest.TestCase):
    def plan(self, have=(), hint=None, info=HIGH_INFO, pack=True, driver=591):
        """The plan of a made-up PC that has the items ``have``."""
        nvidia = info['gpu_vendor'] == 'nvidia'
        card = {'vendor': info['gpu_vendor'], 'name': info['gpu_name'], 'vram_gb': info['vram_gb'], **({'driver': driver, 'capability': 8.6} if nvidia else {})}
        tags = [{'name': i, 'size': 1, 'capabilities': catalog.get(i)['capabilities'] if catalog.exists(i) else ['completion']}
                for i in have if not catalog.exists(i) or catalog.get(i).get('backend') == 'ollama']
        with patch.object(hardware, 'detect', return_value={**info, 'ai_pack': pack}), \
                patch.object(ai_setup, 'detect_gpu', return_value=card), \
                patch.object(ai_setup, 'installed_features', return_value=dict.fromkeys(ai_setup.MODULES, pack)), \
                patch.object(engines.ollama, 'tags', return_value=tags), patch.object(engines.ollama, 'version', return_value=None), \
                patch.object(engines.BuiltinEngine, 'available', return_value=pack), \
                patch.object(models, '_item_state', side_effect=lambda item, names=None: (item['id'] in have, item['id'] in have, None)):
            result = setup_plan.plan(hint)
        self.goals = {goal['id']: goal for goal in result['goals']}
        return result

    def test_new_pc_needs_only_the_words(self):
        plan = self.plan(pack=False)
        self.assertEqual(plan['profile'], 'gpu_high')  # what it will be with the pack, not "essentials"
        self.assertEqual([name for name, goal in self.goals.items() if goal['needed']], ['words'])
        self.assertEqual(self.goals['words']['missing'], ['whisper-large-v3-turbo', 'uvr-kim-vocal-2'])
        self.assertEqual(self.goals['translate']['missing'], ['engine-ollama', 'gemma4:12b'])
        self.assertFalse(self.goals['translate']['pack'])
        self.assertEqual(self.goals['second']['missing'], ['engine-ollama', 'qwen3:14b'])
        self.assertTrue(plan['pack']['download_bytes'] > 1024 ** 3)
        self.assertFalse(any(goal['ready'] for goal in self.goals.values()))
        for goal in self.goals.values():
            for item in goal['items']:
                self.assertTrue(item['license']['name'] and item['source']['publisher'], item['id'])

    def test_everything_there_is_ready(self):
        plan = self.plan(BASICS)
        self.assertTrue(self.goals['words']['ready'] and self.goals['translate']['ready'])
        self.assertEqual((self.goals['words']['download_bytes'], plan['pack']['download_bytes'], plan['pack']['blocked']), (0, 0, None))
        self.assertFalse(self.goals['person']['ready'])

    def test_models_without_the_pack_are_not_ready(self):
        self.plan(BASICS, pack=False)
        self.assertEqual((self.goals['words']['missing'], self.goals['words']['ready']), ([], False))
        self.assertTrue(self.goals['translate']['ready'])

    def test_another_model_that_does_the_job_counts(self):
        self.plan({'engine-ollama', 'whisper-large-v3', 'uvr-kim-vocal-2', 'translategemma:12b', 'qwen3:14b'})
        self.assertTrue(self.goals['words']['ready'])
        self.assertTrue(self.goals['translate']['ready'])
        self.assertEqual([item['id'] for item in self.goals['translate']['items']], ['engine-ollama', 'translategemma:12b', 'qwen3:14b'])
        self.plan({'my-own-model:latest', 'engine-ollama'})
        self.assertNotIn('gemma4:12b', self.goals['translate']['missing'])

    def test_lines_that_mix_languages_need_the_helper(self):
        self.plan(info=MID_INFO)
        self.assertEqual(self.goals['translate']['missing'], ['engine-ollama', 'translategemma:4b', 'qwen3:8b'])
        self.assertNotIn('second', self.goals)

    def test_weak_pc_gets_the_small_models(self):
        plan = self.plan(info=LAPTOP_INFO, pack=False)
        self.assertEqual((plan['profile'], plan['pack']['id']), ('laptop', 'directml' if setup_plan.os.name == 'nt' else 'cpu'))
        self.assertEqual(self.goals['words']['missing'], ['whisper-base'])
        self.assertEqual(self.goals['translate']['missing'], ['qwen3-1.7b'])
        self.assertTrue(self.goals['translate']['pack'])
        self.assertEqual(self.goals['background']['missing'], [cutout.ANY])
        self.plan(info={**LAPTOP_INFO, 'ram_gb': 16.0})
        self.assertEqual((self.goals['words']['missing'], self.goals['translate']['missing']), (['whisper-small'], ['qwen3-4b']))

    def test_old_driver_is_said_before_the_download(self):
        self.assertIn('nvidia.com/drivers', self.plan(pack=False, driver=552.22)['pack']['blocked'])

    def test_hint_leads_to_its_goal(self):
        for hint, goal in ((None, None), ('ai_setup', None), ('nonsense', None), ('inswapper-128', None), ('ai_pack', 'words'),
                           ('whisper-large-v3-turbo', 'words'), ('gemma4:12b', 'translate'), ('engine-ollama', 'translate'), ('rvm-person', 'person')):
            with self.subTest(hint=hint):
                self.assertEqual(self.plan(hint=hint)['focus'], goal)
                self.assertNotIn('item', self.goals)

    def test_model_outside_the_goals_becomes_one(self):
        self.assertEqual(self.plan(BASICS, 'cohere-transcribe-2')['focus'], 'item')
        self.assertEqual(self.goals['item']['missing'], ['engine-transformers', 'cohere-transcribe-2'])
        self.assertEqual((self.goals['item']['title'], self.goals['item']['pack']), ('Cohere Transcribe 2', True))

    def test_pc_without_ai_by_choice(self):
        settings.update(lambda data: data.__setitem__('profile_override', 'essentials'))
        plan = self.plan(hint='ai_pack')
        self.assertFalse({'words', 'translate'} & set(self.goals))
        self.assertEqual((plan['focus'], plan['detected_profile']), (None, 'gpu_high'))

    def test_route(self):
        app = Flask(__name__)
        routes_ai.register_ai_routes(app)
        with patch.object(setup_plan, 'plan', side_effect=lambda hint: {'goals': [], 'focus': hint}):
            self.assertEqual(app.test_client().get('/api/ai/setup?hint=qwen3:14b').get_json(), {'goals': [], 'focus': 'qwen3:14b'})


if __name__ == '__main__':
    unittest.main()
