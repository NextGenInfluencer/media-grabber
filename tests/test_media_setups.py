"""Saved setups of Media Tools."""
import tests._isolation  # Must precede application imports.
from pathlib import Path
import unittest

import app_local
import media_setups


class SetupTests(unittest.TestCase):
    def setUp(self):
        self.client = app_local.app.test_client()
        self.client.get('/')
        with self.client.session_transaction() as session:
            self.headers = {'X-Media-Token': session['api_token']}
        self.file = Path(app_local.DEFAULT_SAVE_DIR) / 'media_tools_setups.json'
        self.addCleanup(self.file.unlink, missing_ok=True)

    def ask(self, method, **body):
        answer = self.client.open('/api/convert/setups', method=method, json=body, headers=self.headers)
        return answer.status_code, answer.get_json()

    def test_save_replace_and_delete(self):
        self.assertEqual(self.client.get('/api/convert/setups').get_json(), {'setups': {}})
        code, answer = self.ask('POST', name='  Vertical,   half ', values={'convResize': 'crop_9_16', 'convVignette': True, 'evil': 'x', 'convBad': 5})
        self.assertEqual((code, answer['name']), (200, 'Vertical, half'))
        self.assertEqual(answer['setups'], {'Vertical, half': {'convResize': 'crop_9_16', 'convVignette': True}})
        self.ask('POST', name='Vertical, half', values={'convFormat': 'gif'})
        self.assertEqual(media_setups.load(self.file), {'Vertical, half': {'convFormat': 'gif'}})
        self.assertEqual(self.ask('DELETE', name='unknown')[1]['setups'].keys(), {'Vertical, half'})
        self.assertEqual(self.ask('DELETE', name='Vertical, half')[1], {'setups': {}})

    def test_refusals_and_a_broken_file(self):
        for body in ({'name': ' ', 'values': {'convFormat': 'mp4'}}, {'name': 'a', 'values': 5}, {'name': 'a', 'values': {'x': 'y'}}):
            self.assertEqual(self.ask('POST', **body)[0], 400)
        for number in range(media_setups.MOST):
            self.ask('POST', name=str(number), values={'convFormat': 'mp4'})
        self.assertIn('Delete one first', self.ask('POST', name='one more', values={'convFormat': 'mp4'})[1]['error'])
        self.file.write_text('["not setups"]', encoding='utf-8')
        self.assertEqual(self.ask('POST', name='new', values={'convFormat': 'mp4'})[0], 200)


if __name__ == '__main__':
    unittest.main()
