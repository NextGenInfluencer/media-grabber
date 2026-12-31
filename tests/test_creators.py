"""Saved creators and the record of downloaded posts (no network)."""
import tests._isolation
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from PIL import Image

import app_local
import creator_watch
import creators
import download_support as ds
import job_process
import profile_download as pd

CODE, PK = 'DDoYz5oxABC', creators._instagram_id('DDoYz5oxABC')


def tiktok(post_id):
    return {'id': str(post_id), 'url': f'https://www.tiktok.com/@anna/video/{post_id}', 'title': '', 'thumbnail': '', 'type': 'video'}


def lists(find):
    """Stands in for list_collection: passes on each post of ``find(url)``, up to the limit or until enough was seen."""
    def listing(url, browser, limit, enough=lambda url: False):
        found = find(url)
        found = found if isinstance(found, dict) else {'items': found}
        items = []
        for post in found['items'][:limit]:
            items.append(post)
            if enough(post['url']):
                break
        return {**found, 'items': items}
    return listing


class CreatorTestCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=tests._isolation.DATA_ROOT)
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)
        patcher = patch.object(ds, 'data_dir', return_value=self.tmp)
        patcher.start()
        self.addCleanup(patcher.stop)

    def media(self, *parts):
        file = self.tmp.joinpath(*parts)
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(b'x')
        return file


class PostIdTests(unittest.TestCase):
    def test_instagram_code_and_number_are_the_same_post(self):
        from gallery_dl.extractor.instagram import shortcode_from_id
        self.assertEqual(shortcode_from_id(PK), CODE)
        self.assertEqual(creators._instagram_id(CODE + 'privateSuffix'), PK)
        for url, path in ((f'https://www.instagram.com/p/{CODE}/?img_index=1', ''),
                          (f'https://www.instagram.com/anna/reel/{CODE}/', ''),
                          ('', f'Instagram/anna/Carousels/2026-12-20 {CODE}/02 - Hi_DDoYz5oxABD.jpg'),
                          ('', f'Instagram/anna/{PK}_{int(PK) + 1}.jpg'),
                          ('', f'Instagram\\anna\\Reels\\Video by anna_{CODE} (1).mp4'),
                          ('', f'Instagram/anna/Carousels/2026-12-20 {CODE}/01.jpg')):
            self.assertIn(PK, creators.post_ids('instagram', url, path), (url, path))

    def test_tiktok_and_youtube_ids(self):
        post = '7300000000000000001'
        for url, path in ((f'https://www.tiktok.com/@anna/video/{post}', ''), ('', f'TikTok/anna/Hi_{post}.mp4'),
                          ('', f'TikTok/anna/{post}_01 Hi.jpg')):
            self.assertEqual(creators.post_ids('tiktok', url, path), {post})
        for url, path in (('https://www.youtube.com/watch?v=a_b-c123456&t=3', ''), ('https://youtu.be/a_b-c123456', ''),
                          ('https://www.youtube.com/shorts/a_b-c123456', ''), ('', 'YouTube/Anna/Song_a_b-c123456 (2).mp4')):
            self.assertEqual(creators.post_ids('youtube', url, path), {'a_b-c123456'}, (url, path))


class PosterTests(CreatorTestCase):
    """Saving whoever posted a single file: the right profile, or none."""

    def setUp(self):
        super().setUp()
        creators._looked_up.clear()
        self.addCleanup(creators._looked_up.clear)
        patcher = patch.object(app_local, 'DEFAULT_SAVE_DIR', str(self.tmp))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.history = []
        patcher = patch.object(app_local, 'load_history', side_effect=lambda: self.history)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client = app_local.app.test_client()
        with self.client.session_transaction() as session:
            session.update(authorized=True, api_token='token')

    def known(self, file):
        return self.client.get('/api/creators/of_file', query_string={'path': str(file)}).get_json()

    def save(self, file):
        return self.client.post('/api/creators/of_file', json={'path': str(file), 'browser': 'none'}, headers={'X-Media-Token': 'token'})

    def test_the_site_names_the_profile(self):
        instagram = f'https://www.instagram.com/p/{CODE}/'
        self.assertEqual(creators.poster(instagram, {'channel': 'anna.b', 'uploader': 'Anna \u2728'}),
                         {'url': 'https://www.instagram.com/anna.b/', 'name': 'Anna \u2728'})
        self.assertIsNone(creators.poster(instagram, {'uploader': 'Anna'}))  # a display name is not a username
        self.assertEqual(creators.poster('https://vm.tiktok.com/ZM1/', {'uploader': 'anna.b', 'channel': 'Anna'})['url'],
                         'https://www.tiktok.com/@anna.b')
        self.assertEqual(creators.poster('https://www.tiktok.com/@anna/photo/7300000000000000001', {})['name'], 'anna')
        self.assertIsNone(creators.poster('https://vm.tiktok.com/ZM1/', {}))
        self.assertIsNone(creators.poster('https://x.com/anna/status/1', {'uploader': 'anna'}))

    def test_a_youtube_channel_saved_under_its_other_address_counts_as_saved(self):
        creators.save_creator('https://www.youtube.com/channel/UCaB', 'Anna')
        profile = creators.poster('https://youtu.be/a_b-c123456', {
            'uploader': 'Anna', 'uploader_url': 'https://www.youtube.com/@AnnaB', 'channel_url': 'https://www.youtube.com/channel/UCaB'})
        self.assertEqual(profile['url'], 'https://www.youtube.com/@annab')
        self.assertTrue(creators.describe(profile)['saved'])
        self.assertEqual(creators.describe(profile)['label'], 'Anna')
        self.assertFalse(creators.describe({'url': 'https://www.youtube.com/@other', 'name': ''})['saved'])

    def test_a_new_download_remembers_who_posted_it(self):
        file = self.media('Instagram', 'Anna', 'Photos', f'Photo by anna_{CODE}.jpg')
        with patch.object(app_local, 'save_history', side_effect=lambda rows: self.history.__setitem__(slice(None), rows)):
            app_local.postprocess_download({'filepath': str(file), 'title': 'Photo by anna.b', 'uploader': 'Anna', 'channel': 'anna.b',
                                            'extractor_key': 'Instagram'}, f'https://www.instagram.com/p/{CODE}/', {}, lambda message: None)
        self.assertEqual((self.known(file)['label'], self.known(file)['saved']), ('@anna.b', False))
        with patch.object(creators, 'look_up_poster', side_effect=AssertionError('no request is needed')):
            saved = self.save(file).get_json()
        self.assertEqual((saved['creator']['handle'], saved['creator']['name']), ('anna.b', 'Anna'))
        self.assertTrue(self.known(file)['saved'])
        self.assertTrue(self.save(file).get_json()['already'])
        self.assertEqual(len(creators._load()), 1)

    def test_an_older_download_is_looked_up_and_the_file_name_is_not_trusted(self):
        file = self.media('Instagram', 'Anna old', f'Video by anna_{CODE}.mp4')
        self.history = [{'url': '', 'uploader': 'Anna old', 'file_path': str(file)}]
        self.assertEqual(self.known(file), {'saved': False, 'look_up': True, 'unknown': False})
        with patch.object(ds, '_instagram_extract', return_value={'channel': 'anna.b', 'uploader': 'Anna new'}) as asked:
            saved = self.save(file).get_json()
        asked.assert_called_once_with(f'https://www.instagram.com/p/{CODE}/', 'none')
        self.assertEqual((saved['label'], saved['creator']['old_names']), ('@anna.b', ['Anna old']))
        self.assertEqual(creators.cards(self.tmp, [])[0]['files'], 1)  # still finds the folder of the old name
        self.assertTrue(self.known(file)['saved'])

    def test_a_failed_look_up_saves_nobody(self):
        file = self.media('Instagram', 'Anna', f'Video by anna_{CODE}.mp4')
        with patch.object(ds, '_instagram_extract', side_effect=ds.LoginRequiredError()):
            self.assertEqual(self.save(file).status_code, 401)
        with patch.object(ds, '_instagram_extract', return_value={'uploader': 'Anna'}):
            self.assertIn("didn't say who posted", self.save(file).get_json()['error'])
        with patch.object(ds, '_instagram_extract', side_effect=RuntimeError('ERROR: [InstagramMedia] not available')):
            self.assertIn('without a login', self.save(file).get_json()['error'])
        video = self.media('YouTube', 'Anna', 'Song_a_b-c123456.mp4')
        for reason, message in (('Private video', 'private or deleted'), ("[youtube] Sign in to confirm you're not a bot", 'checking for bots')):
            with patch.object(creators.yt_dlp, 'YoutubeDL') as ydl:
                ydl.return_value.__enter__.return_value.extract_info.side_effect = RuntimeError(reason)
                self.assertIn(message, self.save(video).get_json()['error'])
        self.assertEqual(creators._load(), [])

    def test_other_sites_are_asked_through_yt_dlp(self):
        file = self.media('TikTok', 'Some name', 'Hi_7300000000000000001.mp4')
        with patch.object(creators.yt_dlp, 'YoutubeDL') as ydl:
            ydl.return_value.__enter__.return_value.extract_info.return_value = {'uploader': 'anna'}
            self.assertEqual(self.save(file).get_json()['creator']['url'], 'https://www.tiktok.com/@anna')
            ydl.return_value.__enter__.return_value.extract_info.assert_called_once_with(
                'https://www.tiktok.com/@_/video/7300000000000000001', download=False)

    def test_unknown_posters_are_reported_not_guessed(self):
        for parts in (('Instagram', 'Anna', 'photo1.jpg'), ('Instagram', 'Anna', f'01 - Video by anna_{CODE}.jpg'),
                      ('TikTok', 'anna', '1.mp4'), ('YouTube', 'Anna', 'Song.mp4')):
            file = self.media(*parts)
            self.assertTrue(self.known(file)['unknown'], parts)
            self.assertIn("can't tell", self.save(file).get_json()['error'])
        self.assertEqual(self.known(self.media('Twitter', 'anna', '1.mp4')), {'saved': False, 'look_up': False, 'unknown': False})
        self.assertEqual(self.client.get('/api/creators/of_file', query_string={'path': 'C:/Windows/win.ini'}).status_code, 400)

    def test_links_of_older_files(self):
        self.assertEqual(creators._instagram_code(PK), CODE)
        instagram = f'https://www.instagram.com/p/{CODE}/'
        for site, path, link in (('instagram', f'Instagram/Anna/Carousels/2026-12-20 {CODE}/02 - Hi_DDoYz5oxABD.jpg', instagram),
                                 ('instagram', f'Instagram/Anna/{PK}_{int(PK) + 1}.jpg', instagram),
                                 ('youtube', 'YouTube/Anna/Song_a_b-c123456 (2).mp4', 'https://www.youtube.com/watch?v=a_b-c123456')):
            self.assertEqual(creators._post_link(site, path), link)
        file = self.media('Instagram', 'Anna', 'clip.mp4')
        self.media('Instagram', 'Anna', 'Details', 'clip.url').write_text(f'[InternetShortcut]\nURL={instagram}?x=1\n', encoding='utf-8')
        self.assertEqual(creators.who_posted(str(file), [])['link'], instagram + '?x=1')

    def test_a_download_from_a_profile_link_already_names_the_profile(self):
        file = self.media('Instagram', 'anna', f'{PK}.mp4')
        self.history = [{'url': 'https://www.instagram.com/anna/reels/', 'uploader': 'anna', 'file_path': str(file)}]
        self.assertEqual(self.known(file)['label'], '@anna')

    def test_a_file_in_the_folder_of_a_saved_creator_is_not_offered(self):
        creators.save_creator('https://www.instagram.com/anna.b/', 'Anna')
        self.assertTrue(self.known(self.media('Instagram', 'Anna', 'Reels', f'Video by anna_{CODE}.mp4'))['saved'])


class ListTests(CreatorTestCase):
    def test_one_entry_per_profile(self):
        first = creators.save_creator('https://www.instagram.com/Anna/reels/', 'Anna')
        self.assertEqual(creators.save_creator('https://instagram.com/anna')['id'], first['id'])
        self.assertEqual(first['url'], 'https://www.instagram.com/anna/')
        self.assertEqual(creators.identify('https://www.youtube.com/@Anna/shorts')[2], 'https://www.youtube.com/@anna')
        self.assertEqual(creators.identify('https://www.youtube.com/channel/UCaB')[2], 'https://www.youtube.com/channel/UCaB')
        for url in (f'https://www.instagram.com/p/{CODE}/', 'https://www.youtube.com/playlist?list=PL1', 'https://x.com/anna', None):
            with self.assertRaises(creators.CreatorError):
                creators.identify(url)

    def test_card_shows_files_and_one_picture_per_post(self):
        creators.save_creator('https://www.instagram.com/anna/')
        for number in (1, 2):
            self.media('Instagram', 'anna', 'Carousels', f'2026-12-20 {CODE}', f'0{number}.jpg')
        reel = self.media('Instagram', 'anna', 'Reels', f'{int(PK) + 9}.mp4')
        frame = self.media('Instagram', 'anna', 'Reels', 'Details', f'{int(PK) + 9}_first_frame.png')
        self.media('Instagram', 'someone else', '1.jpg')
        os.utime(reel, (1, 1))
        card, = creators.cards(self.tmp, [])
        self.assertEqual(card['files'], 3)
        self.assertEqual([Path(shot['path']).name for shot in card['thumbnails']][1:], [frame.name])
        self.assertEqual(len(card['thumbnails']), 2)
        elsewhere = self.tmp / 'other disk'
        file = self.media('other disk', 'Instagram', 'anna', 'b.jpg')
        self.assertIn(file, creators.creator_files(creators.get(card['id']), elsewhere / 'none', [{'file_path': str(file)}]))

    def test_downloads_are_found_under_the_display_name(self):
        creator = creators.save_creator('https://www.instagram.com/anna.films/')
        listing = {'items': [{'url': f'https://www.instagram.com/p/{CODE}/'}], 'creator': 'Anna | Films ✨', 'avatar': ''}
        self.media('Instagram', ds.safe_media_name('Anna | Films ✨'), 'Reels', f'Hi_{CODE}.mp4')
        self.assertEqual(creators.cards(self.tmp, [])[0]['files'], 0)
        with patch.object(pd, 'list_collection', side_effect=lists(lambda url: listing)):
            creators.new_posts(creator['id'], set())
        self.assertEqual(creators.cards(self.tmp, [])[0]['files'], 1)
        # After a change of name both folders count, and "Dr. Anna" is saved in "Dr".
        creators.learn_profile_name('https://www.instagram.com/anna.films/reels/', 'Dr. Anna')
        self.media('Instagram', 'Dr', 'Photos', 'b.jpg')
        self.assertEqual(creators.cards(self.tmp, [])[0]['files'], 2)
        creators.learn_profile_name('https://www.instagram.com/someone/', 'Someone')
        self.assertEqual(len(creators.cards(self.tmp, [])), 1)

    def test_removing_keeps_downloads(self):
        creator = creators.save_creator('https://www.tiktok.com/@anna')
        file = self.media('TikTok', 'anna', 'a_7300000000000000001.mp4')
        creators.remember_download('https://www.tiktok.com/@anna/video/7300000000000000001', str(file))
        creators.remove(creator['id'])
        self.assertTrue(file.exists())
        self.assertEqual(creators.cards(self.tmp, []), [])
        self.assertIn('7300000000000000001', creators.downloaded_posts('tiktok', [], []))

    def test_picture_is_copied_and_survives_a_failed_refresh(self):
        creator = creators.save_creator('https://www.tiktok.com/@anna')
        data = io.BytesIO()
        Image.new('RGBA', (900, 600), 'red').save(data, 'PNG')

        def run(command, report):
            self.assertEqual(command[-1], 'https://www.tiktok.com/@anna/avatar')
            Path(command[command.index('-D') + 1], 'a.png').write_bytes(data.getvalue())
            return 0, [], 0
        with patch.object(ds, '_run_gallery_dl', side_effect=run):
            creators.fetch_picture(creator['id'])
        with Image.open(creators.picture_path(creator['id'])) as picture:
            self.assertEqual((picture.format, picture.size), ('JPEG', (320, 320)))
        with patch.object(ds, '_run_gallery_dl', return_value=(4, ['error'], 0)), self.assertRaises(creators.CreatorError):
            creators.fetch_picture(creator['id'])
        self.assertTrue(creators.picture_path(creator['id']).exists())


class NewPostTests(CreatorTestCase):
    def setUp(self):
        super().setUp()
        self.creator = creators.save_creator('https://www.tiktok.com/@anna')
        self.posts = [tiktok(7300000000000000000 + n) for n in range(300, 0, -1)]
        self.reports = []

    def check(self, known, **listing):
        with patch.object(pd, 'list_collection', side_effect=lists(lambda url: {'items': self.posts, **listing})) as listed:
            found = creators.new_posts(self.creator['id'], known, report=self.reports.append)
        self.assertEqual(listed.call_count, 1)  # never starts over
        self.more = found['more']
        return found['urls']

    def test_only_posts_not_downloaded_before(self):
        known = {post['id'] for post in self.posts[3:]}
        self.assertEqual(self.check(known), [post['url'] for post in self.posts[:3]])
        self.assertEqual([report['status'] for report in self.reports],
                         [f'Looking for new posts. {n} checked so far…' for n in (12, 24, 36, 48)])
        self.reports.clear()
        self.check(known)
        self.assertEqual(self.reports, [])  # later checks end at the first few posts they know
        self.assertFalse(self.more)
        self.assertIsNotNone(creators.get(self.creator['id'])['last_checked'])

    def test_a_known_pinned_post_does_not_end_the_listing(self):
        known = {self.posts[0]['id'], *(post['id'] for post in self.posts[120:])}
        self.assertEqual(len(self.check(known)), 119)
        self.assertFalse(self.more)

    def test_a_check_has_a_limit(self):
        single = {self.posts[60]['id'], self.posts[90]['id']}  # a few posts saved by their link
        self.posts = [tiktok(7300000000000000000 + n) for n in range(900, 0, -1)]
        self.assertEqual(len(self.check(single)), 300 - len(single & {post['id'] for post in self.posts[:300]}))
        self.assertTrue(self.more)
        self.posts = self.posts[:40]
        self.assertEqual(len(self.check(set())), 40 + 260)  # those of the first check are still waiting
        self.assertFalse(self.more)
        self.assertEqual(len(self.check(set(), partial=True)), 40 + 260)
        self.assertTrue(self.more)

    def test_posts_of_a_stopped_download_are_offered_again(self):
        found = self.check({post['id'] for post in self.posts[20:]})
        self.assertEqual(len(found), 20)
        known = {post['id'] for post in self.posts if post['url'] not in found[10:]}  # stopped halfway
        for _ in range(creators.MAX_OFFERS - 1):
            self.assertEqual(self.check(known), found[10:])
        self.assertEqual(self.check(known), [])  # one that never works is given up
        self.assertNotIn('waiting', creators.cards(self.tmp, [])[0])

    def test_deleted_files_stay_known(self):
        file = self.media('TikTok', 'anna', f'a_{self.posts[0]["id"]}.mp4')
        history = [{'url': self.posts[1]['url'], 'file_path': 'gone.mp4', 'kind': 'download'},
                   {'url': '', 'file_path': f'a_{self.posts[2]["id"]}.mp4', 'kind': 'export'}]
        creators.downloaded_posts('tiktok', [self.tmp], history)
        file.unlink()
        known = creators.downloaded_posts('tiktok', [self.tmp], [])
        self.assertEqual(known, {self.posts[0]['id'], self.posts[1]['id']})

    def test_skipped_posts_are_not_offered_again(self):
        creators.skip_posts(self.creator['id'], self.check(set()))
        self.assertEqual(self.check(creators.downloaded_posts('tiktok', [], [])), [])

    def test_instagram_reads_both_tabs_once_per_post(self):
        creator = creators.save_creator('https://www.instagram.com/anna/')
        reel, photo = {'url': f'https://www.instagram.com/reel/{CODE}/'}, {'url': 'https://www.instagram.com/p/DDoYz5oxABD/'}
        tabs = {'https://www.instagram.com/anna/posts': [{'url': f'https://www.instagram.com/p/{CODE}/'}, photo],
                'https://www.instagram.com/anna/reels': [reel]}

        def find(url):
            if not tabs[url]:
                raise RuntimeError('@anna has no public posts')
            return tabs[url]
        with patch.object(pd, 'list_collection', side_effect=lists(find)):
            self.assertEqual(creators.new_posts(creator['id'], set())['urls'], [f'https://www.instagram.com/p/{CODE}/', photo['url']])
            tabs['https://www.instagram.com/anna/reels'] = []
            self.assertEqual(len(creators.new_posts(creator['id'], set())['urls']), 2)

    def test_instagram_picture_comes_from_the_post_list(self):
        creator = creators.save_creator('https://www.instagram.com/anna/')
        data = io.BytesIO()
        Image.new('RGB', (150, 150), 'red').save(data, 'JPEG')
        with patch.object(pd, 'list_collection', return_value={'items': [], 'avatar': 'https://cdn/a.jpg'}), \
                patch.object(creators, '_read_picture', return_value=data.getvalue()) as read:
            creators.fetch_picture(creator['id'])
        read.assert_called_once_with('https://cdn/a.jpg')
        with Image.open(creators.picture_path(creator['id'])) as picture:
            self.assertEqual(picture.size, (150, 150))  # Small pictures are not blown up.
        with patch.object(pd, 'list_collection', return_value={'items': [], 'avatar': ''}), self.assertRaises(creators.CreatorError):
            creators.fetch_picture(creator['id'])

    def test_youtube_channel_without_shorts(self):
        creator = creators.save_creator('https://www.youtube.com/@anna')

        def find(url):
            if url.endswith('/videos'):
                return [{'url': 'https://www.youtube.com/watch?v=a_b-c123456'}]
            raise RuntimeError('This channel does not have a shorts tab' if 'shorts' in url else 'No public videos were found on this YouTube page')
        with patch.object(pd, 'list_collection', side_effect=lists(find)):
            self.assertEqual(len(creators.new_posts(creator['id'], set())['urls']), 1)
        with patch.object(pd, 'list_collection', side_effect=RuntimeError('HTTP Error 429')), self.assertRaises(RuntimeError):
            creators.new_posts(creator['id'], set())


class FoundTests(CreatorTestCase):
    """What a check found stays on the card until it is downloaded or skipped."""

    def setUp(self):
        super().setUp()
        self.creator = creators.save_creator('https://www.tiktok.com/@anna')
        self.media('TikTok', 'anna', 'clip_7300000000000000001.mp4')
        self.posts = [tiktok(7300000000000000000 + number) for number in (3, 2, 1)]

    def check(self, by_itself=False):
        known = creators.downloaded_posts('tiktok', [self.tmp], [])
        with patch.object(pd, 'list_collection', side_effect=lists(lambda url: self.posts)):
            return (creators.posts_since if by_itself else creators.new_posts)(self.creator['id'], known)

    def new(self, in_list=()):
        card, = creators.cards(self.tmp, [], in_list)
        self.assertFalse({'found', 'waiting', 'tried', 'seen'} & card.keys())
        return card['new'] and [url[-2:].lstrip('0') for url in card['new']['urls']]

    def test_found_posts_leave_the_card_one_by_one(self):
        self.assertIsNone(self.new())
        self.check()
        self.assertEqual(self.new(), ['3', '2'])
        self.assertEqual(self.new([self.posts[0]['url']]), ['2'], 'not offered while it is being downloaded')
        creators.remember_download(self.posts[0]['url'], 'x.mp4')
        self.assertEqual(self.new(), ['2'])
        creators.skip_posts(self.creator['id'], [self.posts[1]['url']])
        self.assertIsNone(self.new())

    def list_posts(self, *numbers):
        self.posts = [tiktok(7300000000000000000 + number) for number in numbers]

    def test_by_itself_only_what_came_after_the_newest_download(self):
        self.media('TikTok', 'anna', 'clip_7300000000000000020.mp4')
        self.list_posts(*range(25, 0, -1))
        self.assertEqual(self.check(by_itself=True), 5)
        self.assertEqual(self.new(), ['25', '24', '23', '22', '21'], 'the older ones were left out by choice')
        self.list_posts(*range(27, 0, -1))
        self.assertEqual(self.check(by_itself=True), 2, 'the others are not counted again')
        self.assertEqual(self.new(), ['27', '26', '25', '24', '23', '22', '21'])
        self.assertEqual(self.check(by_itself=True), 0)
        self.assertEqual(len(self.new()), 7, 'they wait until someone decides')

    def test_by_itself_an_old_pinned_post_is_not_new(self):
        self.media('TikTok', 'anna', 'clip_7300000000000000020.mp4')
        self.list_posts(5, 3, *range(22, 0, -1))
        self.assertEqual(self.check(by_itself=True), 2)
        self.assertEqual(self.new(), ['22', '21'], 'two old ones are pinned')
        self.posts.insert(0, tiktok(7200000000000000000))
        self.assertEqual(self.check(by_itself=True), 0, 'pinned later, and older than what was seen')

    def test_by_itself_nothing_is_new_when_the_newest_post_is_there(self):
        self.media('TikTok', 'anna', 'clip_7300000000000000040.mp4')
        self.media('TikTok', 'anna', 'clip_7300000000000000033.mp4')
        self.list_posts(*range(40, 20, -1))
        self.assertEqual(self.check(by_itself=True), 0)

    def test_by_itself_the_first_look_can_be_the_beginning(self):
        self.list_posts(*range(90, 30, -1))  # nothing downloaded is among the newest
        self.assertEqual(self.check(by_itself=True), 0)
        self.assertIsNone(self.new())
        self.list_posts(*range(92, 30, -1))
        self.assertEqual(self.check(by_itself=True), 2)
        self.assertEqual(self.new(), ['92', '91'])
        self.assertEqual(len(self.check()['urls']), 62, 'a click still offers everything')

    def test_a_card_knows_the_folder_of_the_creator(self):
        self.assertEqual(creators.cards(self.tmp, [])[0]['home'], str(self.tmp / 'TikTok' / 'anna'))

    def test_a_note_keeps_its_lines(self):
        self.assertEqual(creators.set_note(self.creator['id'], ' dances  a lot \n\n met in Athens ')['note'], 'dances a lot\n\nmet in Athens')


class WatchTests(CreatorTestCase):
    """Checks of the app's own."""

    def setUp(self):
        super().setUp()
        self.choice, self.free, self.checked, self.told, self.count = 'day', True, [], [], 0
        self.watch = creator_watch.CreatorWatch(lambda: self.choice, creators.saved, lambda creator: self.free, self.check, self.told.append)

    def check(self, creator):
        self.checked.append(creator['handle'])
        creators.update(creator['id'], last_checked=time.time())
        return self.count

    def add(self, *handles, site='https://www.tiktok.com/@'):
        return [creators.save_creator(site + handle) for handle in handles]

    def test_when_it_is_time(self):
        now, day = 1_800_000_000, 24 * 3600
        for creator, hours, due in (({}, 24, True), ({}, 0, False), ({'watch': False}, 24, False),
                                    ({'last_checked': now - day}, 24, True), ({'last_checked': now - day + 60}, 24, False),
                                    ({'last_checked': now - day}, 168, False), ({'tried': now - 3600}, 24, False),
                                    ({'tried': now - 7 * 3600}, 24, True)):
            self.assertEqual(creator_watch.is_due(creator, hours, now), due, (creator, hours))

    def test_one_creator_at_a_time_with_minutes_in_between(self):
        self.add('ana', 'ben')
        self.add('@cho', site='https://www.youtube.com/')
        self.count = 2
        self.assertTrue(self.watch.look())
        self.assertTrue(self.watch.look(), 'another site need not wait')
        self.assertFalse(self.watch.look(), 'the same site has its pause')
        self.assertEqual((len(self.checked), self.told), (2, []))
        self.assertGreater(self.watch._ready_at['youtube'] - time.monotonic(), 200)
        self.watch._ready_at.clear()
        self.assertTrue(self.watch.look())
        self.assertEqual(sorted(self.checked), ['ana', 'ben', 'cho'])
        self.assertEqual(self.told, [{'ana': 2, 'ben': 2, 'cho': 2}], 'one message for all of them')
        self.assertFalse(self.watch.look())

    def test_nothing_is_asked_when_it_is_off_or_the_site_is_in_use(self):
        creator, = self.add('ana')
        self.choice = 'never'
        self.assertFalse(self.watch.look())
        self.choice, self.free = 'day', False
        self.assertFalse(self.watch.look())
        self.free = True
        creators.set_watch(creator['id'], False)
        self.assertFalse(self.watch.look())
        self.assertEqual(self.checked, [])
        creators.set_watch(creator['id'], True)
        self.assertTrue(self.watch.look())

    def test_a_site_that_refuses_is_left_alone(self):
        one, two = self.add('ana', 'ben')
        other, = self.add('@cho', site='https://www.youtube.com/')
        creators.note_problem(one['id'], {'text': 'No', 'login': False}, whole_site=True)
        rows = {row['handle']: row for row in creators.saved()}
        self.assertEqual([bool(rows[name].get('tried')) for name in ('ana', 'ben', 'cho')], [True, True, False])
        self.assertEqual([bool(rows[name].get('problem')) for name in ('ana', 'ben', 'cho')], [True, False, False])
        creators.put_off('youtube')
        self.assertFalse(self.watch.look())
        for creator in (one, two):
            creators.update(creator['id'], tried=time.time() - creator_watch.RETRY_AFTER)
        creators.update(two['id'], last_checked=time.time() - 30 * 3600)
        self.assertTrue(self.watch.look())
        self.assertEqual(self.checked, ['ben'], 'the one that failed does not hold up the others')


class RouteTests(CreatorTestCase):
    def setUp(self):
        super().setUp()
        self.client = app_local.app.test_client()
        with self.client.session_transaction() as session:
            session['authorized'], session['api_token'] = True, 'token'
        self.headers = {'X-Media-Token': 'token'}
        for name, value in (('DEFAULT_SAVE_DIR', str(self.tmp)), ('HISTORY_FILE', str(self.tmp / 'history.json'))):
            patcher = patch.object(app_local, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def post(self, path, **body):
        return self.client.post(path, json=body, headers=self.headers)

    def last_message(self, answer):
        return json.loads(answer.get_data(as_text=True).strip().split('data: ')[-1])

    def test_save_note_check_and_remove(self):
        self.assertEqual(self.post('/api/creators', url='https://example.com/anna').status_code, 400)
        creator = self.post('/api/creators', url='https://www.tiktok.com/@anna', name='anna').json
        address = f'/api/creators/{creator["id"]}'
        note = self.client.patch(address, json={'note': '  good   transitions '}, headers=self.headers).json['note']
        self.assertEqual(note, 'good transitions')
        with patch.object(pd, 'list_collection', side_effect=lists(lambda url: [tiktok(7300000000000000001)])):
            answer = self.last_message(self.post(address + '/check'))
        self.assertEqual((len(answer['urls']), answer['more'], answer['done']), (1, False, True))
        with patch.object(pd, 'list_collection', side_effect=ds.LoginRequiredError('TikTok')):
            self.assertTrue(self.last_message(self.post(address + '/check'))['login_required'])
        self.assertEqual(self.client.get(address + '/picture').status_code, 404)
        self.assertEqual(self.client.delete(address, headers=self.headers).status_code, 200)
        self.assertEqual(self.client.get('/api/creators').json, [])
        self.assertEqual(self.post(address + '/check').status_code, 400)

    def test_choices_for_the_checks_of_the_apps_own(self):
        address = '/api/creators/checks'
        self.addCleanup(app_local.save_setting, app_local.APP_SETTINGS_FILE, 'creator_checks', 'day')
        self.assertEqual(self.client.get(address).json, {'choice': 'day'})
        self.assertEqual(self.post(address, choice='hourly').status_code, 400)
        self.assertEqual(self.post(address, choice='week').json, {'choice': 'week'})
        creator = creators.save_creator('https://www.tiktok.com/@anna')
        self.assertTrue(self.client.get('/api/creators').json[0]['watch'])
        self.assertFalse(self.client.patch(f'/api/creators/{creator["id"]}', json={'watch': False}, headers=self.headers).json['watch'])
        self.assertFalse(self.client.get('/api/creators').json[0]['watch'])

    def test_a_check_of_the_apps_own(self):
        creator = creators.save_creator('https://www.instagram.com/anna/')
        patches = {'INSTAGRAM_PAUSE': (0, 0), 'INSTAGRAM_LOGIN_PAUSE': (0, 0), '_instagram_ready_at': 0.0}
        for name, value in patches.items():
            patcher = patch.object(app_local, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        with patch.object(app_local.socket, 'create_connection') as connection:
            self.media('Instagram', 'anna', 'Photos', f'a_{CODE}.jpg')
            self.assertTrue(app_local._may_ask_about(creator))
            with patch.dict(app_local.running_links, {'t': ['https://www.instagram.com/p/x/']}):
                self.assertFalse(app_local._may_ask_about(creator))
            with patch.dict(app_local.running_links, {'t': ['https://youtu.be/x']}):
                self.assertTrue(app_local._may_ask_about(creator))
            connection.side_effect = OSError('offline')
            self.assertFalse(app_local._may_ask_about(creator))
        version, post = app_local._creators_version, 'https://www.instagram.com/p/DDoYz5oxABD/'
        known = f'https://www.instagram.com/p/{CODE}/'
        listed = [{'url': known}] * 4
        with patch.object(pd, 'list_collection', side_effect=lists(lambda url: listed)):
            self.assertEqual(app_local._check_by_itself(creators.get(creator['id'])), 0)
        listed.insert(0, {'url': post})
        with patch.object(pd, 'list_collection', side_effect=lists(lambda url: listed)):
            self.assertEqual(app_local._check_by_itself(creators.get(creator['id'])), 1)
            self.assertEqual(app_local._check_by_itself(creators.get(creator['id'])), 0, 'known since the first time')
        card, = self.client.get('/api/creators').json
        self.assertEqual(card['new']['urls'], [post])
        self.assertGreater(app_local._creators_version, version)
        self.assertNotIn('a check for new posts', app_local.running_work())
        with patch.object(pd, 'list_collection', side_effect=ds.LoginRequiredError()), patch('builtins.print'):
            self.assertEqual(app_local._check_by_itself(creators.get(creator['id'])), 0)
        self.assertTrue(self.client.get('/api/creators').json[0]['problem']['login'])
        self.assertTrue(creators.get(creator['id'])['tried'])

        def click(url, *rest, **more):
            app_local.creator_checks.add('click')
            try:
                job_process.check_cancelled()
            finally:
                app_local.creator_checks.discard('click')
        creators.set_watch(creator['id'], True)
        with patch.object(pd, 'list_collection', side_effect=click):
            self.assertEqual(app_local._check_by_itself(creators.get(creator['id'])), 0)
        self.assertIsNone(creators.get(creator['id'])['problem'], 'giving way to someone is no failure')

    def test_the_message_next_to_the_clock(self):
        with patch.object(app_local.exit_control, 'notify') as notify, patch.object(app_local.exit_control, 'app_windows', return_value=[]) as windows:
            app_local._tell_new_posts({'anna': 2, 'ben': 1})
            app_local._tell_new_posts(dict.fromkeys('abcd', 1))
            windows.return_value = [1]
            app_local._tell_new_posts({'anna': 2})
        self.assertEqual([call.args[1] for call in notify.call_args_list], ['New posts from anna, ben.', 'New posts from 4 creators.'])

    def start_endless_check(self, task_id):
        """A check whose listing program never ends by itself, and that program."""
        creator = creators.save_creator('https://www.tiktok.com/@anna')
        started, programs = threading.Event(), []

        def listing(url, browser, limit, enough):
            with job_process.Popen([sys.executable, '-c', 'import time; time.sleep(120)']) as program:
                programs.append(program)
                started.set()
                program.wait()
            job_process.check_cancelled()
        patcher = patch.object(pd, 'list_collection', side_effect=listing)
        patcher.start()
        self.addCleanup(patcher.stop)
        answer = self.client.post(f'/api/creators/{creator["id"]}/check', json={'task_id': task_id}, headers=self.headers, buffered=False)
        stream = iter(answer.response)
        waiting = threading.Thread(target=lambda: self.received.extend(stream), daemon=True)
        self.received = []
        waiting.start()
        self.assertTrue(started.wait(30))
        return answer, programs[0], waiting

    def test_stop_ends_a_running_check(self):
        for stop in ('/api/cancel/check1', '/api/cancel_all'):
            _, program, waiting = self.start_endless_check('check1')
            self.assertIn('a check for new posts', app_local.running_work())
            self.assertEqual(self.post(f'/api/creators/{creators._load()[0]["id"]}/check', task_id='check1').status_code, 409)
            self.post(stop)
            waiting.join(30)
            self.assertFalse(waiting.is_alive())
            self.assertIsNotNone(program.poll())
            self.assertEqual(json.loads(self.received[-1].decode().removeprefix('data: ')), {'done': True, 'stopped': True})
            for _ in range(100):
                if 'check1' not in app_local.cancel_flags and not app_local.creator_checks:
                    break
                time.sleep(0.05)
            self.assertNotIn('a check for new posts', app_local.running_work())
            self.assertIsNone(creators._load()[0]['last_checked'])

    def test_a_check_ends_when_the_page_is_gone(self):
        creator = creators.save_creator('https://www.tiktok.com/@anna')
        ended = threading.Event()

        def listing(url, browser, limit, enough):
            try:
                while True:
                    job_process.check_cancelled()
                    time.sleep(0.05)
            finally:
                ended.set()
        with patch.object(pd, 'list_collection', side_effect=listing):
            answer = self.client.post(f'/api/creators/{creator["id"]}/check', json={}, headers=self.headers, buffered=False)
            self.assertIn(b'working', next(iter(answer.response)))
            answer.close()
            self.assertTrue(ended.wait(30))

    def youtube_downloads(self, count, outcome, **body):
        """Download a few YouTube videos with a stand-in for yt-dlp. Returns the last message and when each was asked for."""
        asked = []

        class FakeYDL:
            def __init__(self, options): pass
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def extract_info(self, url, download=False):
                asked.append(time.monotonic())
                raise RuntimeError(outcome)
        links = '\n'.join(f'https://www.youtube.com/watch?v=a_b-c12345{n}' for n in range(count))
        with patch.object(app_local.yt_dlp, 'YoutubeDL', FakeYDL), patch.object(app_local, 'YOUTUBE_PAUSE', (0.5, 0.5)), \
                patch.object(app_local, '_youtube_ready_at', 0.0):
            text = self.post('/api/download', url=links, **body).get_data(as_text=True)
        return json.loads(text.strip().split('data: ')[-1]), asked, text

    def test_youtube_videos_are_asked_for_with_a_pause(self):
        _, asked, text = self.youtube_downloads(3, 'Video unavailable')
        self.assertEqual(len(asked), 3)
        self.assertTrue(all(later - earlier >= 0.45 for earlier, later in zip(asked, asked[1:])))
        self.assertEqual(text.count('Pausing a few seconds'), 2)  # not before the first

    def test_youtube_bot_check_is_explained_and_ends_the_list(self):
        blocked = 'ERROR: [youtube] abc: Sign in to confirm you\u2019re not a bot. Use --cookies-from-browser or --cookies'
        answer, asked, text = self.youtube_downloads(4, blocked)
        self.assertEqual(len(asked), 1)
        self.assertEqual(answer['error'], ds.YOUTUBE_BLOCKED + ' 4 videos were not downloaded.')
        self.assertNotIn('--cookies', text)
        self.assertEqual(self.youtube_downloads(1, blocked)[0]['error'], ds.YOUTUBE_BLOCKED)
        self.assertNotEqual(ds.friendly_download_error('[youtube] x: Sign in to confirm your age'), ds.YOUTUBE_BLOCKED)

    def test_try_again_fetches_only_missing_posts(self):
        done, missing = tiktok(7300000000000000001)['url'], tiktok(7300000000000000002)['url']
        creators.remember_download(done, 'x.mp4')
        fetched = []

        class FakeYDL:
            def __init__(self, options): pass
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def extract_info(self, url, download=False):
                fetched.append(url)
                raise RuntimeError('blocked')
        with patch.object(app_local.yt_dlp, 'YoutubeDL', FakeYDL):
            self.post('/api/download', url=f'{done}\n{missing}', skip_downloaded=True).get_data()
            self.assertEqual(fetched, [missing])
            answer = self.post('/api/download', url=done, skip_downloaded=True).get_data(as_text=True)
        self.assertIn('1 already in your library', json.loads(answer.strip().splitlines()[-1][6:])['status'])


if __name__ == '__main__':
    unittest.main()
