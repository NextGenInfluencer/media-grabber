"""The version has one home, and the installer only ever deletes program files it once shipped."""
import re
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import tests._isolation
import app_local
import build_staging
from safe_update import InstallerNeeded, _is_protected, release_files

ROOT = Path(__file__).resolve().parents[1]


class ReleaseTests(unittest.TestCase):
    def test_version_and_name_come_from_one_place(self):
        script = (ROOT / 'installer.iss').read_text(encoding='utf-8-sig')
        self.assertEqual(build_staging.APP_VERSION, app_local.APP_VERSION)
        self.assertIn('OutputBaseFilename=Media-Grabber-v{#MyAppVersion}-Setup', script)
        self.assertEqual(build_staging.INSTALLER_NAME, f'Media-Grabber-v{app_local.APP_VERSION}-Setup')
        self.assertNotIn('#define MyAppVersion', script)
        self.assertIn(f'[v{app_local.APP_VERSION}]', (ROOT / 'CHANGELOG.md').read_text(encoding='utf-8'))

    def test_every_style_sheet_closes_its_blocks(self):
        """One missing brace switches off every rule after it, without any error."""
        for sheet in (ROOT / 'static').glob('*.css'):
            with self.subTest(sheet=sheet.name):
                text = sheet.read_text(encoding='utf-8')
                self.assertEqual(text.count('{'), text.count('}'))

    def test_the_picture_beside_a_creators_name_is_not_cut_off(self):
        """The name hides what does not fit. The picture is taller than the text, so its line needs room above and below."""
        sheet = (ROOT / 'static' / 'library.css').read_text(encoding='utf-8')
        size, above, below = map(int, re.search(
            r'\.lib-name \.lib-face \{[^}]*height: (\d+)px; margin: -(\d+)px \d+px -(\d+)px 0;', sheet).groups())
        room = int(re.search(r'\.lib-name:has\(> \.lib-face\) \{[^}]*padding-block: (\d+)px;', sheet).group(1))
        font, line = map(float, re.search(r'\.lib-name \{[^}]*font-size: (\d+)px;[^}]*line-height: ([\d.]+);', sheet).groups())
        self.assertGreater(size, font * line)
        self.assertGreaterEqual(2 * room, size - font * line)
        self.assertGreaterEqual(room, max(above, below) / 2)

    def test_installer_deletes_only_retired_program_files(self):
        section = (ROOT / 'installer.iss').read_text(encoding='utf-8-sig').split('[InstallDelete]')[1].split('[Files]')[0]
        shipped = {name.lower() for name in release_files(ROOT)}
        retired = re.findall(r'Type: files; Name: "\{app\}\\([^"]+)"', section)
        self.assertTrue(retired)
        for name in retired:
            path = name.replace('\\', '/')
            self.assertNotIn('*', path)
            self.assertNotIn(path.lower(), shipped)
            self.assertFalse(_is_protected(path), path)
        for name in re.findall(r'Type: filesandordirs; Name: "\{app\}\\([^"]+)"', section):
            self.assertRegex(name, r'^python_runtime\\Lib\\site-packages\\(yt_dlp|yt_dlp_ejs|gallery_dl|imageio_ffmpeg|numpy|cv2|opencv_python_headless|curl_cffi|certifi)(\.libs|-\*\.dist-info)?$')

    def test_a_release_with_other_libraries_points_to_its_installer(self):
        assets = [{'name': 'SHA256SUMS.txt', 'browser_download_url': 'https://github.com/x'},
                  {'name': 'Media-Grabber-v99.0.0-Setup.exe', 'browser_download_url': None}]
        page = 'https://github.com/NextGenInfluencer/media-grabber/releases/tag/v99.0.0'
        for address, offered in (('https://github.com/NextGenInfluencer/media-grabber/releases/download/v99.0.0/Media-Grabber-v99.0.0-Setup.exe', None),
                                 ('https://evil.invalid/Media-Grabber-v99.0.0-Setup.exe', page)):
            assets[1]['browser_download_url'] = address
            answer = MagicMock(status_code=200, json=lambda: {'tag_name': 'v99.0.0', 'html_url': page, 'assets': assets})
            with patch('requests.get', return_value=answer), patch.dict(app_local.app_updater_state), patch.dict(app_local._update_check_cache):
                self.assertEqual(app_local.fetch_latest_release(force=True)['installer_url'], offered or address)
        release = {'has_update': True, 'latest_version': 'v99.0.0', 'zipball_url': 'https://api.github.com/repos/NextGenInfluencer/media-grabber/zipball/v99.0.0'}
        response = MagicMock()
        response.__enter__.return_value = response
        response.iter_content.return_value = [b'zip-bytes']
        for error, needed in ((InstallerNeeded('This update needs the installer, once.'), True), (ValueError('broken'), False)):
            with patch.dict(app_local.app_updater_state), patch.object(app_local, 'fetch_latest_release', return_value=release), \
                    patch('requests.get', return_value=response), patch('safe_update.stage_archive', side_effect=error):
                app_local.run_ota_update_worker()
                self.assertEqual((app_local.app_updater_state['needs_installer'], app_local.app_updater_state['status']), (needed, 'failed'))

    def test_updates_keep_working_after_the_repository_is_renamed(self):
        for repo, accepted in (('NextGenInfluencer/ai-influencer-media-grabber', True),
                               ('NextGenInfluencer/media-grabber', True), ('someone/media-grabber', False)):
            release = {'has_update': True, 'latest_version': 'v99.0.0', 'error': None,
                       'zipball_url': f'https://api.github.com/repos/{repo}/zipball/v99.0.0'}
            response = MagicMock()
            response.__enter__.return_value = response
            response.iter_content.return_value = [b'zip-bytes']
            with self.subTest(repo=repo), patch.dict(app_local.app_updater_state), \
                    patch.object(app_local, 'fetch_latest_release', return_value=release), \
                    patch('requests.get', return_value=response) as get, patch('safe_update.stage_archive') as stage:
                app_local.run_ota_update_worker()
                self.assertEqual(get.called, accepted)
                self.assertEqual(stage.called, accepted)


if __name__ == '__main__':
    unittest.main()
