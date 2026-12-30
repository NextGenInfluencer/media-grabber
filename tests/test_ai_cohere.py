"""Cohere Transcribe 2 next to Whisper: choosing it, its own process, and lines made from its words."""
import tests._isolation  # Must precede application imports.
import collections
import json
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

import routes_ai
from ai_core import asr, catalog, cohere, cohere_worker, models, settings
from ai_core.errors import AIUnavailable, ModelMissing
from tests._ai_support import IsolatedAIMixin


def words(*items):
    return [dict(word=text, start=start, end=end) for text, start, end in items]


class CohereTests(IsolatedAIMixin, unittest.TestCase):
    def use(self, *installed):
        for change in (patch.object(models, 'installed', side_effect=lambda item_id: item_id in installed),
                       patch.object(asr.hardware, 'current_profile', return_value='gpu_high')):
            change.start()
            self.addCleanup(change.stop)

    def test_whisper_stays_until_cohere_is_chosen_and_there(self):
        settings.save({'roles': {'speech': cohere.ITEM}})
        self.use('whisper-large-v3-turbo')
        self.assertEqual(asr.speech_item()['id'], 'whisper-large-v3-turbo')  # chosen, not downloaded yet
        self.use('whisper-large-v3-turbo', cohere.ITEM)
        self.assertEqual(asr.speech_item()['id'], 'whisper-large-v3-turbo')  # its libraries are missing
        self.use('whisper-large-v3-turbo', cohere.ITEM, cohere.LIBRARIES)
        self.assertEqual(asr.speech_item()['id'], cohere.ITEM)
        with patch('ai_core.models.status', return_value=collections.defaultdict(dict)):
            speech = routes_ai._speech_resolution('gpu_high')
        self.assertEqual((speech['model'], speech['backend']), ('Cohere Transcribe 2', 'cohere'))
        self.assertEqual((asr.speech_model_name(), asr.whisper_model_name()), ('Cohere Transcribe 2', 'large-v3-turbo'))  # Whisper still times words
        settings.save({'roles': {'speech': None}})
        self.assertEqual((asr.speech_item()['id'], asr.speech_model_name()), ('whisper-large-v3-turbo', 'Whisper large-v3-turbo'))

    def test_transcribing_goes_to_the_chosen_model(self):
        settings.save({'roles': {'speech': cohere.ITEM}})
        self.use('whisper-large-v3-turbo', cohere.ITEM, cohere.LIBRARIES)
        heard = {'segments': [dict(start=0, end=1, text='Hi', words=[]), dict(start=1, end=2, text='Untertitel im Auftrag des ZDF', words=[])], 'meta': {}}
        with patch.object(asr, '_device', return_value='cuda'), patch.object(cohere, 'transcribe', return_value=heard) as run, \
                patch.object(asr, 'get_model', side_effect=RuntimeError('whisper')):
            asr.transcribe(np.zeros(10, np.float32), language='el')
            self.assertEqual(run.call_args.args[1], 'el')
            with self.assertRaisesRegex(RuntimeError, 'whisper'):  # not one of its languages
                asr.transcribe(np.zeros(10, np.float32), language='tr')
        with patch.object(asr, '_device', return_value='cpu'), self.assertRaises(AIUnavailable) as raised:
            asr.transcribe(np.zeros(10, np.float32))
        self.assertEqual(raised.exception.setup_hint, 'ai_pack')
        self.use(cohere.ITEM, cohere.LIBRARIES)
        with self.assertRaisesRegex(AIUnavailable, 'does not know this language'):
            asr.transcribe(np.zeros(10, np.float32), language='tr')

    def run_worker(self, returncode=0, stderr=b'', result=None):
        requests = []

        def run(args, **kwargs):
            request = json.loads(Path(args[-1]).read_text(encoding='utf-8'))
            requests.append((request, np.load(request['audio']).size))
            if result is not None:
                Path(request['result']).write_text(json.dumps(result), encoding='utf-8')
            return subprocess.CompletedProcess(args, returncode, b'', stderr)
        with patch.object(cohere.models, 'ensure', side_effect=lambda item_id: Path('models') / item_id / 'model.safetensors'), \
                patch.object(cohere.job_process, 'run', side_effect=run):
            return cohere.transcribe(np.zeros(1600, np.float32), 'el'), requests

    def test_own_process_gets_the_sound_and_leaves_nothing_behind(self):
        data, requests = self.run_worker(result=words(('Γεια', .1, .4), (' ', .4, .5), ('σου.', .5, .9)))
        self.assertEqual([(s['text'], s['start'], s['end']) for s in data['segments']], [('Γεια σου.', .1, .9)])
        self.assertEqual(data['meta']['name'], 'Cohere Transcribe 2')
        self.assertEqual((requests[0][0]['language'], requests[0][1]), ('el', 1600))
        self.assertFalse(Path(requests[0][0]['audio']).parent.exists())

    def test_problems_say_what_to_do(self):
        for stderr, message in ((b'torch.OutOfMemoryError: CUDA out of memory.', 'no room'), (b"No module named 'torch'", 'needs the AI pack'),
                                (b'Traceback\nValueError: odd', 'stopped: ValueError: odd'), (b'', 'stopped: no message')):
            with self.subTest(message), self.assertRaisesRegex(AIUnavailable, message):
                self.run_worker(1, stderr)
        with patch.object(cohere.models, 'ensure', side_effect=ModelMissing('no')), self.assertRaises(ModelMissing):
            cohere.transcribe(np.zeros(10, np.float32))

    def test_lines_end_at_sentences_pauses_and_length(self):
        said = words(('One', 0, .2), ('two.', .2, .5), ('Three', .5, .8), ('four', 1.8, 2), ('five,', 2, 2.2), ('six', 2.2, 2.4))
        self.assertEqual([line['text'] for line in cohere.lines(said)], ['One two.', 'Three', 'four five, six'])
        long = words(*((f'word{n:02}', n * .3, n * .3 + .3) for n in range(20)))
        self.assertTrue(all(len(line['text']) <= cohere.LONGEST_LINE for line in cohere.lines(long)))
        self.assertEqual(cohere.lines(words(('東', 0, 1), ('京', 1, 2), ('Tokyo', 2, 3)))[0]['text'], '東京 Tokyo')
        korean = cohere.lines(words(*(('사랑해요', n * .3, n * .3 + .3) for n in range(12))))
        self.assertTrue(all(len(line['text']) <= 22 for line in korean), korean)
        self.assertEqual(cohere.lines([]), [])

    def test_long_recordings_are_cut_where_it_is_quiet(self):
        rate = cohere_worker.RATE
        sound = np.ones(500 * rate, np.float32)
        sound[230 * rate:231 * rate] = 0
        cuts = list(cohere_worker.parts(sound))
        self.assertEqual((cuts[0][0], cuts[-1][1]), (0, sound.size))
        self.assertTrue(230 * rate <= cuts[0][1] <= 231 * rate)
        self.assertTrue(all(a[1] == b[0] for a, b in zip(cuts, cuts[1:])))
        self.assertTrue(all(end - start <= cohere_worker.PART_SECONDS * rate for start, end in cuts))
        self.assertEqual(list(cohere_worker.parts(sound[:rate])), [(0, rate)])

    def test_long_stretches_without_words_are_heard_again(self):
        rate = cohere_worker.RATE
        sound = np.ones(100 * rate, np.float32)
        heard = words(('one', 1, 2), ('two', 8, 30), ('three', 45, 60))
        self.assertEqual(cohere_worker.gaps(heard, sound), [(30, 45), (60, 100)])
        sound[60 * rate:] = 0
        self.assertEqual(cohere_worker.gaps(heard, sound), [(30, 45)], 'silence is not listened to again')
        self.assertEqual(cohere_worker.gaps([], sound), [(0, 100)])
        self.assertEqual(cohere_worker.gaps(words(('all', 0, 95)), np.ones(100 * rate, np.float32)), [])
        self.assertEqual(list(cohere_worker.windows(60, 100)), [(52, 82), (82, 100)])
        self.assertEqual(list(cohere_worker.windows(3, 20)), [(0, 20)])

    def test_the_second_listening_adds_only_what_was_missing(self):
        heard = words(('till', 27, 28), ('the', 28, 29), ('end.', 29, 30))
        again = words(('till', 28, 29), ('the', 30.2, 30.5), ('End', 30.5, 31), ('New', 35, 36), ('late', 44, 46))
        self.assertEqual([w['word'] for w in cohere_worker.fresh(again, heard, 30, 45)], ['New'])
        chorus = words(('end', 38, 39), ('again', 40, 41))
        self.assertEqual([w['word'] for w in cohere_worker.fresh(chorus, heard, 30, 45)], ['end', 'again'])

    def test_catalog_shows_the_size_and_brings_the_libraries(self):
        item = catalog.get(cohere.ITEM)
        self.assertEqual((item['companions'], item['kind']), ([cohere.LIBRARIES], 'asr'))
        self.assertGreater(item['size_bytes'], 4_000_000_000)
        for ids in catalog.section('bundles').values():
            self.assertNotIn(cohere.ITEM, ids)  # only on request


if __name__ == '__main__':
    unittest.main()
