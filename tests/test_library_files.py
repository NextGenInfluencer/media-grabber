"""What a person does with files of the Library: delete, take off the list and move. Only made-up files, never the real Recycle Bin."""
import tests._isolation  # Must precede application imports.
import errno
import json
import os
from pathlib import Path
import shutil
import sys
import time
import unittest
from unittest.mock import patch

from PIL import Image

import app_local
import creators
import download_support as ds
import library_files
import saved_work
from storage_utils import backup_path

CODE, PK = 'DDoYz5oxABC', creators._instagram_id('DDoYz5oxABC')


class LibraryFilesTestCase(unittest.TestCase):
    def setUp(self):
        self.root = Path(app_local.DEFAULT_SAVE_DIR)
        tests._isolation.assert_isolated(self.root)
        self.client = app_local.app.test_client()
        self.client.get('/')
        with self.client.session_transaction() as session:
            self.headers = {'X-Media-Token': session['api_token']}
        beside = self.root.with_name(self.root.name + '-beside')  # Not in the Library.
        self.addCleanup(shutil.rmtree, beside, True)
        self.outside, self.bin = beside / 'outside', beside / 'recycle bin'
        self.clear()
        self.addCleanup(self.clear)
        self.bin.mkdir(parents=True)
        self.outside.mkdir()
        for replacement in (patch('send2trash.send2trash', self.to_bin), patch.object(library_files, 'LET_GO_SECONDS', 0)):
            replacement.start()
            self.addCleanup(replacement.stop)

    def clear(self):
        for folder in (*(self.root / name for name in ('Instagram', 'TikTok', 'YouTube', 'Exports', 'My picks')), self.outside, self.bin):
            shutil.rmtree(folder, ignore_errors=True)
        for name in (library_files.LIST_FILE, library_files.MOVES_FILE, 'creators.json', 'downloaded_posts.json', 'favorites.json'):
            for file in (self.root / name, backup_path(self.root / name)):
                file.unlink(missing_ok=True)
        app_local.save_history([])
        app_local.invalidate_gallery_cache()

    def to_bin(self, paths):
        for path in [paths] if isinstance(paths, str) else paths:
            shutil.move(path, self.bin / os.path.basename(path))

    def picture(self, *parts, content=b'x'):
        file = self.root.joinpath(*parts)
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(content)
        app_local.invalidate_gallery_cache()
        return str(file)

    def gallery(self, removed=False):
        return {item['full_path']: item for item in self.client.get('/api/gallery' + ('?removed=1' if removed else '')).json}

    def post(self, url, **data):
        return self.client.post(url, json=data, headers=self.headers)


class DeleteTests(LibraryFilesTestCase):
    def test_many_files_go_together_with_their_likes(self):
        paths = [self.picture('Instagram', 'anna', 'Photos', f'{n}.jpg') for n in range(3)]
        self.post('/api/gallery/like', path=paths[0], liked=True)
        answer = self.post('/api/gallery/delete', paths=paths[:2]).json
        self.assertEqual(answer, {'gone': paths[:2], 'stayed': []})
        self.assertEqual(sorted(os.listdir(self.bin)), ['0.jpg', '1.jpg'])
        self.assertEqual(list(self.gallery()), [paths[2]])
        self.assertEqual(app_local.load_favorites(), set())

    @unittest.skipUnless(sys.platform == 'win32', 'Windows locks open files')
    def test_a_file_in_use_stays_and_the_others_go(self):
        paths = [self.picture('Instagram', 'anna', f'{n}.jpg') for n in range(3)]
        with open(paths[1], 'rb'):
            answer = self.post('/api/gallery/delete', paths=paths).json
        self.assertEqual(answer['gone'], [paths[0], paths[2]])
        self.assertEqual(answer['stayed'], [{'path': paths[1], 'error': library_files.IN_USE}])
        self.assertTrue(os.path.isfile(paths[1]))

    def test_one_by_one_when_windows_refuses_them_together(self):
        paths = [self.picture('Instagram', 'anna', f'{n}.jpg') for n in range(3)]

        def fussy(chosen):
            if not isinstance(chosen, str) or chosen == paths[1]:
                raise OSError('refused')
            self.to_bin(chosen)
        with patch('send2trash.send2trash', fussy):
            answer = self.post('/api/gallery/delete', paths=paths).json
        self.assertEqual(answer['stayed'], [{'path': paths[1], 'error': library_files.FAILED}])
        self.assertEqual([os.path.exists(path) for path in paths], [False, True, False])

    def test_nothing_is_deleted_for_good_where_there_is_no_bin(self):
        path = self.picture('Instagram', 'anna', '1.jpg', content=b'x' * 50)
        for found, why in (((library_files.NO_BIN, None), library_files.NO_BIN), ((None, 49), library_files.TOO_LARGE)):
            with self.subTest(why=why), patch.object(library_files, '_bin_of', return_value=found), patch.object(sys, 'platform', 'win32'):
                self.assertEqual(self.post('/api/gallery/delete', paths=[path]).json['stayed'], [{'path': path, 'error': why}])
            self.assertTrue(os.path.isfile(path))

    @unittest.skipUnless(sys.platform == 'win32', 'asks Windows')
    def test_the_bin_of_this_drive(self):
        problem, largest = library_files._bin_of(os.path.splitdrive(self.root)[0] + '\\')
        self.assertIn(problem, (None, library_files.BIN_OFF))
        self.assertTrue(largest is None or largest >= 0)
        self.assertEqual(library_files._bin_of('\\\\nobody\\nothing\\')[0], library_files.NO_BIN)

    @unittest.skipUnless(sys.platform == 'win32', 'Windows only')
    def test_a_path_too_long_for_the_bin_stays(self):
        """Windows deletes these for good and says nothing. A letter such as an emoji counts twice."""
        folder = str(self.root / 'x')
        for name, stays in (('a' * (258 - len(folder)), False), ('a' * (259 - len(folder)), True), ('😀' * ((259 - len(folder)) // 2 + 1), True)):
            with patch.object(library_files, '_bin_of', return_value=(None, None)), patch('os.path.getsize', return_value=1):
                problem = library_files._bin_problem(os.path.join(folder, name), {})
            self.assertEqual(problem, library_files.TOO_LONG if stays else None, len(folder) + 1 + len(name))

    def test_link_and_first_frame_go_with_their_video(self):
        video, twin, liked = (self.picture('YouTube', 'anna', name) for name in ('clip.mp4', 'Song.mp4', 'liked.mp4'))
        song = self.picture('YouTube', 'anna', 'Song.mp3')
        for name in ('clip.url', 'clip_first_frame.png', 'clip_caption.txt', 'clip two.url', 'Song.url', 'Song_first_frame.png', 'liked_first_frame.png'):
            self.picture('YouTube', 'anna', 'Details', name)
        details = Path(video).parent / 'Details'
        self.post('/api/gallery/like', path=str(details / 'liked_first_frame.png'), liked=True)
        answer = self.post('/api/gallery/delete', paths=[video, twin, liked]).json
        self.assertEqual(answer, {'gone': [video, twin, liked], 'stayed': []})
        # What another file still needs, what someone likes and texts stay.
        self.assertEqual(sorted(os.listdir(details)), ['Song.url', 'Song_first_frame.png', 'clip two.url', 'clip_caption.txt', 'liked_first_frame.png'])
        self.assertEqual(sorted(os.listdir(self.bin)), ['Song.mp4', 'clip.mp4', 'clip.url', 'clip_first_frame.png', 'liked.mp4'])
        self.post('/api/gallery/delete', paths=[song])
        self.assertFalse((details / 'Song.url').exists())

    def test_a_deleted_carousel_leaves_no_empty_folder(self):
        slides = [self.picture('Instagram', 'anna', 'Carousels', 'post', f'0{n}.jpg') for n in (1, 2)]
        self.picture('Instagram', 'anna', 'Carousels', 'post', 'Details', '01.url')
        self.post('/api/gallery/delete', paths=slides)
        self.assertFalse(Path(slides[0]).parent.exists())

    def test_only_files_of_the_library(self):
        mine = self.picture('Instagram', 'anna', '1.jpg')
        other = self.outside / 'private.jpg'
        other.write_bytes(b'x')
        settings = self.root / 'app_settings.json'
        for paths in ([str(other)], [str(settings)], [str(self.root / 'Instagram')], 'text', None, [5]):
            self.assertEqual(self.post('/api/gallery/delete', paths=paths).status_code, 403, paths)
        answer = self.post('/api/gallery/delete', paths=[mine, str(other)]).json
        self.assertEqual((answer['gone'], [one['path'] for one in answer['stayed']]), ([mine], [str(other)]))
        self.assertTrue(other.is_file())

    def test_a_deleted_post_is_not_offered_as_new(self):
        path = self.picture('Instagram', 'anna', 'Reels', f'Video by anna_{CODE}.mp4')
        self.post('/api/gallery/delete', paths=[path])
        self.assertIn(PK, creators.downloaded_posts('instagram', [self.root], []))


class RemoveTests(LibraryFilesTestCase):
    def test_removed_files_stay_on_disk_and_come_back(self):
        path, other = self.picture('TikTok', 'anna', 'clip.mp4'), self.picture('TikTok', 'anna', 'other.mp4')
        frame = self.picture('TikTok', 'anna', 'Details', 'clip_first_frame.png')
        self.assertEqual(self.post('/api/gallery/remove', paths=[path]).status_code, 200)
        self.assertTrue(os.path.isfile(path))
        self.assertEqual(list(self.gallery()), [other])
        self.assertEqual({path for path, item in self.gallery(removed=True).items() if item['removed']}, {path, frame})
        self.post('/api/gallery/remove', paths=[path], back=True)
        self.assertEqual(set(self.gallery()), {path, frame, other})

    def test_stays_removed_after_a_rename_or_a_move(self):
        path = self.picture('TikTok', 'anna', 'clip.mp4')
        self.post('/api/gallery/remove', paths=[path])
        os.rename(self.root / 'TikTok' / 'anna', self.root / 'TikTok' / 'anna new')
        os.rename(self.root / 'TikTok' / 'anna new' / 'clip.mp4', self.root / 'TikTok' / 'anna new' / 'renamed.mp4')
        app_local.invalidate_gallery_cache()
        self.assertEqual(self.gallery(), {})
        found = list(self.gallery(removed=True))
        self.post('/api/gallery/remove', paths=found, back=True)
        self.assertEqual(list(self.gallery()), found)
        self.assertEqual(json.loads((self.root / library_files.LIST_FILE).read_text()), [])

    def test_a_new_download_with_the_same_name_shows(self):
        path = self.picture('TikTok', 'anna', 'clip.mp4')
        self.post('/api/gallery/remove', paths=[path])
        app_local.add_history_entry('https://www.tiktok.com/@anna/video/1', 'clip', 'anna', path, 'TikTok')
        app_local.invalidate_gallery_cache()
        self.assertEqual(list(self.gallery()), [path])

    def test_a_hidden_video_leaves_nothing_under_hidden(self):
        video = Path(self.picture('Instagram', 'Ana', 'Reels', 'clip.mp4'))
        self.picture('Instagram', 'Ana', 'Reels', 'Details', 'clip_first_frame.png')
        self.client.post('/api/gallery/remove', json={'paths': [str(video)]}, headers=self.headers)
        self.assertEqual(len(library_files._load(str(self.root))), 2)
        self.client.post('/api/gallery/delete', json={'paths': [str(video)]}, headers=self.headers)
        self.assertEqual(library_files._load(str(self.root)), [])

    def test_a_file_moved_to_an_old_hidden_place_shows(self):
        place = Path(self.picture('Instagram', 'Ana', 'Photos', 'a.jpg'))
        self.client.post('/api/gallery/remove', json={'paths': [str(place)]}, headers=self.headers)
        kept = self.outside / 'still open.jpg'
        os.replace(place, kept)   # taken away outside the app; its file number stays in use
        other = Path(self.picture('Instagram', 'Ben', 'Photos', 'a.jpg', content=b'other'))
        answer = self.client.post('/api/gallery/move', json={'paths': [str(other)], 'folder': str(place.parents[1])}, headers=self.headers).json
        self.assertEqual(answer['moved'], [str(other)])
        self.assertTrue(place.exists())
        self.assertFalse(library_files.removed(str(self.root))(str(place), os.stat(place)))

    def test_creator_cards_leave_removed_files_out(self):
        creators.save_creator('https://www.tiktok.com/@anna')
        path = self.picture('TikTok', 'anna', 'clip.mp4')
        self.assertEqual(creators.cards(self.root, [])[0]['files'], 1)
        self.post('/api/gallery/remove', paths=[path])
        self.assertEqual(creators.cards(self.root, [])[0]['files'], 0)


class MoveTests(LibraryFilesTestCase):
    def test_everything_about_a_file_goes_with_it(self):
        path = self.picture('Instagram', 'anna', 'Reels', f'Video by anna_{CODE}.mp4')
        app_local.save_url_shortcut(path, f'https://www.instagram.com/reel/{CODE}/')
        frame = self.picture('Instagram', 'anna', 'Reels', 'Details', f'Video by anna_{CODE}_first_frame.png')
        stranger = self.picture('Instagram', 'anna', 'Reels', 'Details', f'Video by anna_{CODE}_2_first_frame.png')
        self.picture('Instagram', 'ben', 'Photos', '1.jpg')
        app_local.add_history_entry(f'https://www.instagram.com/reel/{CODE}/', 'Video by anna', 'anna', path, 'Instagram')
        self.post('/api/gallery/like', path=path, liked=True)
        answer = self.post('/api/gallery/move', paths=[path], folder=str(self.root / 'Instagram' / 'ben')).json
        self.assertEqual((answer['moved'], answer['stayed'], answer['shown']), ([path], [], True))
        new = str(self.root / 'Instagram' / 'ben' / 'Reels' / os.path.basename(path))
        item = self.gallery()[new]
        self.assertEqual((item['liked'], item['uploader'], item['post_type'], item['source_url']), (True, 'ben', 'reel', f'https://www.instagram.com/reel/{CODE}/'))
        self.assertEqual(app_local.load_history()[0]['file_path'], new)
        self.assertFalse(os.path.exists(frame))
        self.assertTrue(os.path.exists(stranger))
        self.assertTrue(os.path.isfile(os.path.join(os.path.dirname(new), 'Details', os.path.basename(frame))))
        self.assertIn(PK, creators.downloaded_posts('instagram', [self.root], []))
        self.assertEqual(creators.saved_copies(f'https://www.instagram.com/reel/{CODE}/', [self.root], app_local.load_history()), [new])
        self.assertEqual(library_files.where_now(str(self.root), path), new)

    def test_slides_stay_together_and_the_empty_folder_goes(self):
        post = f'2026-12-20 {CODE}'
        slides = [self.picture('Instagram', 'anna', 'Carousels', post, f'0{n}.jpg') for n in (1, 2)]
        self.post('/api/gallery/move', paths=slides, folder=str(self.outside))
        self.assertEqual(sorted(os.listdir(self.outside / post)), ['01.jpg', '02.jpg'])
        self.assertFalse((self.root / 'Instagram' / 'anna' / 'Carousels' / post).exists())

    def test_never_replaces_a_file(self):
        first, second = self.picture('TikTok', 'anna', 'clip.mp4', content=b'1'), self.picture('TikTok', 'ben', 'clip.mp4', content=b'2')
        self.post('/api/gallery/move', paths=[first], folder=str(self.root / 'TikTok' / 'ben'))
        self.assertEqual(Path(second).read_bytes(), b'2')
        self.assertEqual((self.root / 'TikTok' / 'ben' / 'clip (2).mp4').read_bytes(), b'1')
        answer = self.post('/api/gallery/move', paths=[second], folder=str(self.root / 'TikTok' / 'ben')).json
        self.assertEqual(answer['stayed'], [{'path': second, 'error': library_files.THERE}])

    def test_outside_the_library_history_still_finds_the_file(self):
        path = self.picture('TikTok', 'anna', 'clip.mp4')
        app_local.add_history_entry('https://www.tiktok.com/@anna/video/1', 'clip', 'anna', path, 'TikTok')
        self.assertFalse(self.post('/api/gallery/move', paths=[path], folder=str(self.outside)).json['shown'])
        self.assertEqual(self.gallery(), {})
        self.assertTrue(self.client.get('/api/history').json[0]['exists'])
        with patch.object(app_local.subprocess, 'Popen') as opened:
            self.assertEqual(self.post('/api/open_folder', path=path).status_code, 200)  # a project may still have the old place
        self.assertIn(str(self.outside / 'clip.mp4'), opened.call_args.args[0])
        secret = self.outside / 'secret.jpg'
        secret.write_bytes(b'x')
        self.assertEqual(self.post('/api/open_folder', path=str(secret)).status_code, 403)

    @staticmethod
    def fail_once(tries):
        for error in tries:
            raise error

    def test_to_another_drive(self):
        path, target = self.picture('TikTok', 'anna', 'clip.mp4'), self.outside / 'clip.mp4'
        real, tries = os.rename, iter([OSError(errno.EXDEV, 'other drive')])
        with patch.object(library_files.os, 'rename', side_effect=lambda old, new: self.fail_once(tries) or real(old, new)):
            library_files._carry(path, str(target))
        self.assertEqual((os.path.exists(path), target.read_bytes()), (False, b'x'))
        path = self.picture('TikTok', 'anna', 'two.mp4')
        with patch.object(library_files, '_in_use', return_value=False), \
                patch.object(library_files.os, 'rename', side_effect=OSError(errno.EXDEV, 'other drive')), \
                patch.object(library_files.shutil, 'copy2', side_effect=OSError(errno.ENOSPC, 'full')):
            self.assertEqual(library_files.move([(path, str(self.outside))]), ({}, {path: library_files.DRIVE_FULL}))
        self.assertTrue(os.path.isfile(path))
        self.assertEqual(os.listdir(self.outside), ['clip.mp4'])

    def test_a_read_only_file_to_another_drive(self):
        source = Path(self.picture('My picks', 'a.jpg', content=b'abc'))
        os.chmod(source, 0o444)
        target = self.outside / 'a.jpg'
        real = os.rename

        def other_drive(old, new):
            if str(old) == str(source) and str(new) != str(source):
                raise OSError(errno.EXDEV, 'another drive')
            real(old, new)

        with patch('os.rename', other_drive):
            library_files._carry(str(source), str(target))
        self.assertFalse(source.exists())
        self.assertEqual([file.name for file in self.outside.iterdir()], ['a.jpg'])
        os.chmod(target, 0o666)
        self.assertEqual(target.read_bytes(), b'abc')

    def test_half_a_copy_never_looks_like_the_file(self):
        source, seen = Path(self.picture('My picks', 'a.jpg', content=b'abc')), []

        def full(old, new):
            Path(new).write_bytes(b'a')
            seen.append(os.path.basename(new))
            raise OSError(errno.ENOSPC, 'full')

        with patch('os.rename', side_effect=OSError(errno.EXDEV, 'another drive')), patch('shutil.copy2', full), self.assertRaises(OSError):
            library_files._carry(str(source), str(self.outside / 'a.jpg'))
        self.assertEqual(seen, ['a.jpg.moving'])
        self.assertEqual(list(self.outside.iterdir()), [])
        self.assertTrue(source.exists())

    def test_a_song_leaves_the_video_its_link_and_first_frame(self):
        song, video = Path(self.picture('YouTube', 'Song.mp3')), Path(self.picture('YouTube', 'Song.mp4'))
        link, frame = Path(self.picture('YouTube', 'Details', 'Song.url')), Path(self.picture('YouTube', 'Details', 'Song_first_frame.png'))
        moved, stayed = library_files.move([(str(song), str(self.outside))])
        self.assertEqual((list(moved), stayed), ([str(song)], {}))
        self.assertTrue(video.exists() and link.exists() and frame.exists())
        self.assertEqual([file.name for file in (self.outside / 'Details').iterdir()], ['Song.url'])

    def test_same_names_that_move_together_leave_nothing(self):
        for order in (('Song.mp3', 'Song.mp4'), ('Song.mp4', 'Song.mp3')):
            with self.subTest(order=order):
                files = [self.picture('YouTube', name) for name in order]
                for name in ('Song.url', 'Song_first_frame.png'):
                    self.picture('YouTube', 'Details', name)
                target = self.outside / order[0]
                target.mkdir()
                moved, stayed = library_files.move([(file, str(target)) for file in files])
                self.assertEqual(stayed, {})
                self.assertEqual(sorted(os.listdir(target)), ['Details', 'Song.mp3', 'Song.mp4'])
                self.assertEqual(sorted(os.listdir(target / 'Details')), ['Song.url', 'Song_first_frame.png'])
                self.assertEqual(os.listdir(self.root / 'YouTube' / 'Details'), [])

    def test_a_file_does_not_take_over_the_link_of_another(self):
        clip = self.picture('TikTok', 'anna', 'pic.mp4')
        self.picture('TikTok', 'anna', 'Details', 'pic.url', content=b'mine')
        plain = self.picture('TikTok', 'anna', 'plain', 'pic.mov')
        there = Path(self.picture('TikTok', 'ben', 'pic.jpg')).parent
        self.picture('TikTok', 'ben', 'Details', 'pic.url', content=b'theirs')
        moved, _ = library_files.move([(clip, str(there)), (plain, str(there))])
        self.assertEqual(moved[clip], str(there / 'pic (2).mp4'))
        self.assertEqual((there / 'Details' / 'pic (2).url').read_bytes(), b'mine')
        self.assertEqual((there / 'Details' / 'pic.url').read_bytes(), b'theirs')
        self.assertEqual(moved[plain], str(there / 'pic (3).mov'))

    def test_a_move_reads_each_folder_once(self):
        files = [self.picture('Instagram', 'anna', 'Photos', f'{n}.jpg') for n in range(20)]
        real, read = os.listdir, []
        with patch.object(library_files.os, 'listdir', side_effect=lambda folder: (read.append(folder), real(folder))[1]):
            library_files.move([(file, str(self.outside)) for file in files])
        self.assertLessEqual(len(read), 4)

    def test_half_a_copy_goes_when_the_app_starts_again(self):
        source, copy = Path(self.picture('My picks', 'a.jpg')), self.outside / 'a.jpg.moving'

        def killed(old, new):
            Path(new).write_bytes(b'half')
            raise KeyboardInterrupt

        with patch('os.rename', side_effect=OSError(errno.EXDEV, 'another drive')), patch('shutil.copy2', killed), \
                patch.object(library_files, '_delete'), self.assertRaises(KeyboardInterrupt):
            library_files._carry(str(source), str(self.outside / 'a.jpg'), library_files._Copies(str(self.root)))
        self.assertTrue(copy.exists())
        library_files.clear_half_copies(str(self.root))
        self.assertFalse(copy.exists() or (self.root / library_files.COPIES_FILE).exists())
        self.assertTrue(source.exists())
        copy.write_bytes(b'x')   # not one of the app's own
        library_files.clear_half_copies(str(self.root))
        self.assertTrue(copy.exists())

    def test_notes_about_copies(self):
        files = [self.picture('My picks', f'{n}.jpg') for n in range(3)]
        notes, real = self.root / library_files.COPIES_FILE, os.rename
        stays = self.picture('My picks', 'stays.jpg')
        away = json.dumps([stays, str(self.outside / 'not there' / 'b.jpg.moving'), time.time()])   # a drive that is not connected
        self.addCleanup(Path(stays).unlink, True)
        notes.write_text(away + '\n{"old": 1}\n["cut o', encoding='utf-8')
        self.addCleanup(notes.unlink, True)

        def other_drive(old, new):
            if os.path.dirname(old) != os.path.dirname(new):
                raise OSError(errno.EXDEV, 'another drive')
            real(old, new)

        with patch('os.rename', other_drive), patch.object(library_files, 'atomic_write_text', wraps=library_files.atomic_write_text) as written:
            moved, stayed = library_files.move([(file, str(self.outside)) for file in files], str(self.root))
        self.assertEqual((len(moved), stayed, written.call_count), (3, {}, 1))
        self.assertEqual(notes.read_text(encoding='utf-8').splitlines(), [away])
        library_files.clear_half_copies(str(self.root))
        self.assertEqual(notes.read_text(encoding='utf-8').splitlines(), [away])

    def test_notes_that_are_of_no_use_go(self):
        here, notes = self.picture('My picks', 'a.jpg'), self.root / library_files.COPIES_FILE
        self.addCleanup(notes.unlink, True)
        far, now = str(self.outside / 'not there' / 'b.jpg.moving'), time.time()
        unplugged = next(f'{letter}:' for letter in 'ZYXWVUTSRQPONM' if not os.path.exists(f'{letter}:\\')) if os.name == 'nt' else None
        rows = {'the original is gone': ([here + 'x', far, now], False), 'old, and the drive is there': ([here, far, now - 31 * 86400], False),
                'not old': ([here, far, now - 29 * 86400], True), 'from an earlier version': ([here, far], True)}
        if unplugged:
            rows['old, but the drive is away'] = ([here, unplugged + '\\x\\b.jpg.moving', now - 99 * 86400], True)
            rows['the original is on a drive that is away'] = ([unplugged + '\\x\\b.jpg', far, now], True)
        for name, (row, stays) in rows.items():
            with self.subTest(name):
                notes.write_text(json.dumps(row), encoding='utf-8')
                library_files.clear_half_copies(str(self.root))
                self.assertEqual(notes.exists(), stays)
                if stays:
                    self.assertEqual(len(json.loads(notes.read_text(encoding='utf-8'))), 3, 'from now on it has a time')
                    notes.unlink()

    def test_half_copies_whose_note_was_lost(self):
        source = self.picture('My picks', 'a.jpg', content=b'abcdef')
        folder, made = str(self.outside), {}
        for name, content in {'a.jpg.moving': b'abc', 'a (2).jpg.moving': b'ab\0\0', 'own.jpg.moving': b'abc', 'a (3).jpg.moving': b'abx',
                              'a (4).jpg.moving': b'abcdefg', 'a (5).jpg.moving': b'a', 'a (6).jpg': b'abc', 'a (7).jpg.moving': b''}.items():
            made[name] = self.outside / name
            made[name].write_bytes(content)
        notes = self.root / library_files.COPIES_FILE
        self.addCleanup(notes.unlink, True)
        with patch.object(library_files.os.path, 'splitdrive', side_effect=lambda path: ('other:' if 'outside' in str(path) else 'this:', str(path))):
            self.assertEqual(library_files.clear_lost_copies(str(self.root)), {}, 'nothing was ever moved there')
            self.assertEqual(list(self.bin.iterdir()), [])
            notes.write_text(json.dumps([source, str(made['a (5).jpg.moving']), 1]), encoding='utf-8')  # its own note looks after it
            library_files.remember_moves(str(self.root), {str(Path(source).parent / 'moved before.jpg'): str(self.outside / 'moved before.jpg')})
            real, opened = library_files._begins_like, []
            with patch.object(library_files, '_bin_of', return_value=(None, None)), patch.object(library_files, '_begins_like', side_effect=lambda half, whole: opened.append(os.path.basename(half)) or real(half, whole)):
                library_files.clear_lost_copies(str(self.root))
        self.assertNotIn('a (5).jpg.moving', opened, 'a copy that is being made now is not even opened, or it could not get its name')
        self.assertEqual(sorted(path.name for path in self.bin.iterdir()), ['a (2).jpg.moving', 'a.jpg.moving'])
        self.assertEqual(sorted(path.name for path in self.outside.iterdir()), ['a (3).jpg.moving', 'a (4).jpg.moving', 'a (5).jpg.moving', 'a (6).jpg', 'a (7).jpg.moving', 'own.jpg.moving'])
        self.assertTrue(os.path.isfile(source))
        self.assertEqual(library_files.clear_lost_copies(str(self.root), {(folder, folder)}), {}, 'on one drive nothing is copied')

    def test_the_first_note_between_two_folders_is_on_the_disk_at_once(self):
        copies = library_files._Copies(str(self.root))
        self.addCleanup((self.root / library_files.COPIES_FILE).unlink, True)
        with patch.object(library_files.os, 'fsync') as written:
            for name in ('a', 'b', 'c'):
                copies.note(str(self.root / 'x' / name), str(self.outside / name))
            copies.note(str(self.root / 'y' / 'a'), str(self.outside / 'a (2)'))
        self.assertEqual(written.call_count, 2)

    def test_link_and_first_frame_in_both_places_go(self):
        for kept in (False, True):
            video = self.picture('TikTok', 'anna', 'clip.mp4')
            helpers = [self.picture('TikTok', 'anna', *place, 'clip' + end) for place in ((), ('Details',)) for end in ('.url', '_first_frame.png')]
            self.assertEqual(library_files.recycle([video], keep=lambda path: kept and path == helpers[3]), {})
            self.assertEqual([os.path.exists(path) for path in helpers], [kept, False, kept, kept], 'a first frame that stays keeps its link')
            for path in self.bin.iterdir():
                path.unlink()
        library_files.recycle([helpers[3]])
        self.assertEqual([os.path.exists(path) for path in helpers], [False] * 4)
        frames = [self.picture('TikTok', 'anna', *place, 'clip_first_frame.png') for place in ((), ('Details',))]
        library_files.recycle([frames[0]])
        self.assertEqual([os.path.exists(path) for path in frames], [False, True], 'only the one that was chosen')

    def test_a_first_frame_that_cannot_go_is_named(self):
        video = self.picture('TikTok', 'anna', 'clip.mp4')
        link, frame = (self.picture('TikTok', 'anna', 'Details', 'clip' + end) for end in ('.url', '_first_frame.png'))
        real = library_files._bin_problem
        with patch.object(library_files, '_bin_problem', side_effect=lambda path, bins: library_files.TOO_LONG if path == frame else real(path, bins)):
            answer = self.post('/api/gallery/delete', paths=[video]).json
        self.assertEqual(answer, {'gone': [video], 'stayed': [{'path': frame, 'error': library_files.TOO_LONG}]})
        self.assertEqual([os.path.exists(path) for path in (video, link, frame)], [False, False, True])

    def test_a_first_frame_that_stays_keeps_its_link(self):
        video = self.picture('TikTok', 'anna', 'clip.mp4')
        link = Path(self.picture('TikTok', 'anna', 'Details', 'clip.url'))
        frame = Path(self.picture('TikTok', 'anna', 'Details', 'clip_first_frame.png'))
        library_files.recycle([str(frame)])
        self.assertEqual((link.exists(), frame.exists()), (True, False), 'the video still needs its link')
        frame.write_bytes(b'x')
        self.assertEqual(library_files.recycle([video], keep=lambda path: path == str(frame)), {})
        self.assertEqual((link.exists(), frame.exists()), (True, True))
        library_files.recycle([str(frame)])
        self.assertEqual((link.exists(), frame.exists()), (False, False), 'nothing needs the link any more')

    @unittest.skipUnless(sys.platform == 'win32', 'Windows sees no difference between capital and small letters')
    def test_names_that_differ_only_in_capital_letters(self):
        song, video = self.picture('YouTube', 'song.mp3'), self.picture('YouTube', 'Song.mp4')
        link = Path(self.picture('YouTube', 'Details', 'Song.url'))
        library_files.recycle([video])
        self.assertTrue(link.exists())
        library_files.recycle([song])
        self.assertFalse(link.exists())

    def test_caption_projects_do_not_fill_the_library(self):
        project = self.root / saved_work.PROJECTS / 'limit-test'
        self.addCleanup(shutil.rmtree, project, True)
        for name in ('original.mp4', 'preview.mp4', 'captioned_1.mp4'):
            self.picture(saved_work.PROJECTS, 'limit-test', name)
        for n in range(3):
            self.picture('YouTube', f'{n}.mp4')
        for limit, full in ((3, None), (2, '2')):
            app_local.invalidate_gallery_cache()
            with self.subTest(limit=limit), patch.object(app_local, 'GALLERY_MAX_FILES', limit):
                self.assertEqual(self.client.get('/api/gallery').headers.get('X-Library-Full'), full)

    def test_first_frames_do_not_fill_the_library(self):
        for n in range(3):
            self.picture('YouTube', f'{n}.mp4')
            self.picture('YouTube', 'Details', f'{n}_first_frame.png')
        with patch.object(app_local, 'GALLERY_MAX_FILES', 4):
            answer = self.client.get('/api/gallery')
        self.assertEqual((len(answer.json), answer.headers.get('X-Library-Full')), (6, None))
        app_local.invalidate_gallery_cache()
        with patch.object(app_local, 'GALLERY_MAX_FILES', 2):
            for _ in range(2):   # the second answer is the kept one
                self.assertEqual(self.client.get('/api/gallery').headers.get('X-Library-Full'), '2')

    def test_folders_that_are_not_for_files(self):
        path = self.picture('TikTok', 'anna', 'clip.mp4')
        for folder, status in ((self.root, 400), (self.root / 'Caption Projects', 400), (self.root / 'nowhere', 404), ('relative', 404)):
            if status == 400:
                Path(folder).mkdir(exist_ok=True)
            self.assertEqual(self.post('/api/gallery/move', paths=[path], folder=str(folder)).status_code, status, folder)
        self.assertTrue(os.path.isfile(path))

    def test_choosing_a_folder(self):
        self.picture('TikTok', 'anna', 'clip.mp4')
        start = self.client.get('/api/folders').json
        self.assertEqual((start['path'], start['usable']), (os.path.normpath(self.root), False))
        self.assertIn('TikTok', [folder['name'] for folder in start['folders']])
        self.assertFalse({'Caption Projects', 'cache', 'creators'} & {folder['name'] for folder in start['folders']})
        made = self.post('/api/folders', path=str(self.root), name='My picks').json
        self.assertEqual((made['path'], made['usable'], made['shown']), (str(self.root / 'My picks'), True, True))
        self.assertEqual(self.client.get('/api/folders', query_string={'path': str(self.outside)}).json['shown'], False)
        self.assertEqual(self.post('/api/folders', path=str(self.outside), name=' ').status_code, 400)
        self.assertEqual(self.client.get('/api/folders', query_string={'path': str(self.outside / 'no')}).status_code, 404)


class SamePersonTests(LibraryFilesTestCase):
    def download(self, number, name, **options):
        """One Instagram photo of an account that calls itself ``name`` now, as a single post or from the profile's list."""
        info = {'id': f'DDoYz5oxA{number:02d}', 'title': 'Photo by airi.moves', 'uploader': name, 'channel': 'airi.moves',
                'thumbnails': [{'url': 'https://cdn.example/a.jpg'}]}

        def save(url, target):
            Image.new('RGB', (4, 4)).save(target)
            return target
        with patch.object(ds, '_instagram_extract', return_value=info), patch.object(ds, '_instagram_listed_post', return_value=info), \
                patch.object(ds, '_download_image', side_effect=save):
            entry = ds.instagram_download(f'https://www.instagram.com/p/DDoYz5oxA{number:02d}/', self.root / 'Instagram', None, lambda message: None, **options)['entries'][0]
        app_local.postprocess_download({**entry, 'channel': 'airi.moves'}, entry['webpage_url'], {}, lambda message: None)
        app_local.invalidate_gallery_cache()
        return entry['filepath']

    def test_single_posts_and_a_profile_land_in_one_folder(self):
        for name in ('Airi ♡ Moves', 'airi.moves', 'Airi: Dance/Art'):
            with self.subTest(name=name):
                self.clear()
                files = [self.download(1, name), self.download(2, name, post={'code': 'x'}, creator=name)]
                self.assertEqual(len({os.path.dirname(file) for file in files}), 1)
                self.assertEqual(len({item['uploader'] for item in self.gallery().values()}), 1)

    def test_a_new_display_name_is_still_the_same_person(self):
        first, second = self.download(1, 'Airi'), self.download(2, 'Airi ♡ Moves')
        self.assertNotEqual(os.path.dirname(first), os.path.dirname(second))
        self.assertEqual({self.gallery()[file]['uploader'] for file in (first, second)}, {'Airi ♡ Moves'})
        saved = creators.save_creator('https://www.instagram.com/airi.moves/', 'Airi M')
        app_local.invalidate_gallery_cache()
        self.assertEqual({(item['uploader'], item['creator_id']) for item in self.gallery().values()}, {('Airi M', saved['id'])})

    def test_two_people_stay_two(self):
        self.picture('Instagram', 'Mint', 'Photos', 'a.jpg')
        self.picture('Instagram', 'Rose', 'Photos', 'b.jpg')
        history = [{'file_path': str(self.root / 'Instagram' / name / 'Photos' / file), 'title': f'Photo by {handle}', 'timestamp': 1}
                   for name, file, handle in (('Mint', 'a.jpg', 'mint'), ('Rose', 'b.jpg', 'rose'), ('Rose', 'c.jpg', 'rose'), ('Rose', 'd.jpg', 'mint'))]
        app_local.save_history(history)
        self.assertEqual({item['uploader'] for item in self.gallery().values()}, {'Mint', 'Rose'})

    def test_folder_of_early_versions(self):
        self.assertEqual(saved_work.creator_home('Instagram', 'instagram/anna/a.jpg'), 'instagram/anna')
        self.assertEqual(saved_work.creator_home('Instagram', 'Instagram/Reels/a.mp4'), 'Instagram')
        for path in ('a.jpg', 'Details/a.jpg', 'Gallery-1/a.jpg'):
            self.assertIsNone(saved_work.creator_home('Instagram', path))


if __name__ == '__main__':
    unittest.main()
