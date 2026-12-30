"""Instagram stories and highlights, with made-up answers: nothing here talks to Instagram."""
import tests._isolation  # Must precede application imports.
import io
import json
from contextlib import redirect_stdout
from pathlib import Path
import shutil
import time
import unittest
from unittest.mock import MagicMock, patch

import app_local
import download_support as ds
import ig_gallery_dl
import instagram_stories as stories

USER = {'pk': '7', 'username': 'ana', 'full_name': 'Ana Sea'}


def item(pk, video=False, **more):
    media = {'pk': str(pk), 'media_type': 2 if video else 1, 'taken_at': 1798500000 + pk, 'user': USER,
             'image_versions2': {'candidates': [{'url': f'https://cdn/{pk}.jpg', 'width': 10, 'height': 10}]}}
    if video:
        media['video_versions'] = [{'url': f'https://cdn/{pk}.mp4', 'width': 10, 'height': 10, 'type': 101}]
    return {**media, 'code': stories.profiles.yt_dlp.extractor.instagram._pk_to_id(str(pk)), **more}


HIGHLIGHT = {'id': '99', 'title': 'Trips / 2026', 'cover': 'https://cdn/c.jpg', 'count': 2}


def printed(*items, highlights=()):
    return 0, ['[noise]', *(ig_gallery_dl.INSTAGRAM_POST_MARK + json.dumps(one) for one in items),
               *(ig_gallery_dl.HIGHLIGHT_MARK + json.dumps(one) for one in highlights)], 0


class StoriesTestCase(unittest.TestCase):
    def setUp(self):
        stories._kept.clear()
        self.asked = []
        self.answer = printed(item(1001), item(1002, video=True), highlights=[HIGHLIGHT])

        def run(command, report, until=None):
            self.asked.append(command)
            return self.answer
        for target, name, value in ((ds, '_run_gallery_dl', run), (ds, 'cookie_options', lambda browser: ({}, ['--cookies-from-browser', browser])),
                                    (ds, '_missing_instagram_login', lambda browser: None)):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.library = Path(app_local.DEFAULT_SAVE_DIR) / 'Instagram'


class LookTests(StoriesTestCase):
    def test_links(self):
        for link, known in (('https://www.instagram.com/stories/ana/', True), ('https://instagram.com/stories/ana/123/', True),
                            ('https://www.instagram.com/stories/highlights/99/', True), ('https://www.instagram.com/ana/', False),
                            ('https://www.instagram.com/p/C1/', False), ('https://evil.com/stories/ana/', False)):
            self.assertEqual(stories.is_link(link), known, link)

    def test_what_the_page_shows(self):
        shown = stories.look('ana', 'firefox')
        self.assertEqual([(one['type'], one['url']) for one in shown['stories']],
                         [('photo', 'https://www.instagram.com/stories/ana/1001/'), ('video', 'https://www.instagram.com/stories/ana/1002/')])
        self.assertEqual(shown['highlights'], [{'url': 'https://www.instagram.com/stories/highlights/99/', 'title': 'Trips / 2026', 'thumbnail': 'https://cdn/c.jpg', 'count': 2}])
        self.assertEqual(len(self.asked), 1, 'one run looks up both')
        self.assertIn('extractor.instagram.sleep-request=3-6', self.asked[0])

    def test_refusals(self):
        with self.assertRaisesRegex(ds.LoginRequiredError, 'logged in'):
            stories.look('ana', 'none')
        with self.assertRaisesRegex(RuntimeError, 'not the name'):
            stories.look('../ana', 'firefox')
        self.assertEqual(self.asked, [], 'Instagram is not asked for these')
        for said, error in (("HttpError: '429 Too Many Requests' for 'x'", ds.InstagramPauseError), ('HTTP redirect to challenge page', ds.InstagramPauseError),
                            ('HTTP redirect to login page (https://www.instagram.com/accounts/login/)', ds.LoginRequiredError), ('odd', RuntimeError)):
            self.answer = (4, [said], 0)
            with self.assertRaises(error):
                stories.look('ana', 'firefox')
        self.answer = printed()
        self.assertEqual(stories.look('ana', 'firefox')['stories'], [])

    def test_what_gallery_dl_prints(self):
        import gallery_dl.extractor.instagram as instagram
        names = ('InstagramStoriesExtractor', 'InstagramHighlightsExtractor')
        for name in names:
            self.addCleanup(setattr, getattr(instagram, name), 'items', getattr(instagram, name).items)
        ig_gallery_dl.patch_gallery_dl_stories()
        raw = {'pk': 5, 'media_type': 1, 'image_versions2': {'candidates': [{'url': 'u'}]}, 'secret': 1}
        account = {'id': '7', **USER}
        api = MagicMock()
        api.user.return_value = account
        api.reels_media.return_value = [{'id': '7', 'items': [raw]}]
        api.highlights_tray.return_value = [{'id': 'highlight:99', 'title': 'Trips', 'media_count': 3, 'cover_media': {'cropped_image_version': {'url': 'c'}}}]
        page = MagicMock(item='ana', api=api, _user=None, config=lambda name: name == 'stories-and-highlights')
        said = io.StringIO()
        with redirect_stdout(said):
            self.assertEqual(list(instagram.InstagramHighlightsExtractor.items(page)), [])
        first, second = said.getvalue().splitlines()
        self.assertEqual(json.loads(first.split(' ', 1)[1]), {'pk': '5', 'media_type': 1, 'image_versions2': raw['image_versions2'], 'user': USER})
        self.assertEqual(json.loads(second.split(' ', 1)[1]), {'id': '99', 'title': 'Trips', 'cover': 'c', 'count': 3})
        page = MagicMock(posts=lambda: [{'title': 'Trips', 'user': USER, 'items': [raw]}], _user=None, config=lambda name: name == 'list-only')
        said = io.StringIO()
        with redirect_stdout(said):
            list(instagram.InstagramStoriesExtractor.items(page))
        self.assertEqual(json.loads(said.getvalue().split(' ', 1)[1])['highlight'], 'Trips')


class DownloadTests(StoriesTestCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(shutil.rmtree, self.library / 'Ana Sea', ignore_errors=True)
        self.addCleanup(setattr, app_local, '_instagram_ready_at', 0.0)
        for target, name, value in ((app_local, 'INSTAGRAM_LOGIN_PAUSE', (0, 0)), (app_local, 'cookie_options', lambda browser: ({'cookiefile': 'x'}, []))):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def download(self, link, **more):
        def picture(url, target):
            target.write_bytes(b'jpg')
            return target

        def video(entry, url, browser, stem, options):
            Path(f'{stem}.mp4').write_bytes(b'mp4')
            return Path(f'{stem}.mp4')
        with patch.object(ds, '_download_image', side_effect=picture), patch.object(ds, '_download_video_entry', side_effect=video):
            messages = list(app_local.download_messages({'url': link, 'browser': 'firefox', 'processing_options': {'extractFrame': False}, **more}))
        return messages[-1]

    def saved(self):
        return sorted(path.relative_to(self.library).as_posix() for path in self.library.glob('Ana Sea/**/*') if path.suffix in ('.jpg', '.mp4'))

    def test_picked_stories_go_into_a_folder_of_their_own_without_asking_again(self):
        page = stories.look('ana', 'firefox')
        result = self.download('https://www.instagram.com/stories/ana/', selected_urls=[page['stories'][1]['url']], story_creator='Ana Sea')
        self.assertEqual((result['saved_count'], result['already_saved']), (1, 0), result)
        file, = self.saved()
        self.assertRegex(file, r'^Ana Sea/Stories/Video by ana_\w+\.mp4$')
        self.assertEqual(result['posted_by']['label'], '@ana')
        self.assertEqual(len(self.asked), 1)
        result = self.download('https://www.instagram.com/stories/ana/', story_creator='Ana Sea')
        self.assertEqual((result['saved_count'], result['already_saved']), (1, 1), 'only the new one')
        self.assertEqual(len(self.saved()), 2)
        self.assertTrue(any('/Stories/Photo by ana_' in name for name in self.saved()))

    def test_a_highlight(self):
        self.answer = printed(item(1, highlight='Trips / 2026'), item(2, True, highlight='Trips / 2026'))
        result = self.download('https://www.instagram.com/stories/highlights/99/')
        self.assertEqual(result['saved_count'], 2, result)
        self.assertEqual({Path(name).parent.as_posix() for name in self.saved()}, {'Ana Sea/Highlights/Trips - 2026'})

    def test_what_can_go_wrong(self):
        self.answer = (4, ["'429 Too Many Requests'"], 0)
        result = self.download('https://www.instagram.com/stories/ana/')
        self.assertEqual(result['instagram_pause'], ds.INSTAGRAM_SLOW_DOWN)
        self.answer = printed(item(1))
        self.assertIn('disappear after a day', self.download('https://www.instagram.com/stories/ana/555/')['error'])
        result = self.download('https://www.instagram.com/stories/ana/', browser='none')
        self.assertTrue(result['login_required'])


class RouteTests(StoriesTestCase):
    def test_only_a_click_asks_instagram(self):
        client = app_local.app.test_client()
        client.get('/')
        with client.session_transaction() as session:
            headers = {'X-Media-Token': session['api_token']}
        self.addCleanup(setattr, app_local, '_instagram_ready_at', 0.0)
        preview = client.post('/api/preview', json={'url': 'https://www.instagram.com/stories/ana/', 'browser': 'none'}, headers=headers)
        self.assertEqual(preview.get_json()['title'], 'Instagram stories')
        self.assertEqual(self.asked, [])
        ask = lambda browser: client.post('/api/instagram/stories', json={'username': 'ana', 'browser': browser}, headers=headers)
        self.assertEqual((ask('none').status_code, ask('none').get_json()['login_required']), (401, True))
        app_local._instagram_ready_at = 0.0
        self.assertEqual(len(ask('firefox').get_json()['stories']), 2)
        self.assertGreater(app_local._instagram_ready_at, time.monotonic(), 'the next question waits')
        with app_local._stories_lock:
            self.assertEqual(ask('firefox').status_code, 409)


if __name__ == '__main__':
    unittest.main()
