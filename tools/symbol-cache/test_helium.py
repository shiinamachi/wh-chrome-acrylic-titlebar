"""Tests for helium.py. Range requests go to a local HTTP server."""

from __future__ import annotations

import datetime
import http.server
import io
import re
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from helium import (HeliumConfig, HeliumError,  # noqa: E402
                    HeliumNotAvailable, RangeFile, extract_member,
                    parse_releases, parse_symbols_artifact)

CONFIG = HeliumConfig(
    repo='imputnet/helium-windows',
    asset='helium_{version}_x64-windows.zip',
    symbols_artifact='helium-windows-x86_64-symbols',
    dll_in_asset='helium_{version}_x64-windows/chrome.dll',
    pdb_in_artifact='chrome.dll.pdb')
SINCE = datetime.datetime(2026, 12, 1, tzinfo=datetime.timezone.utc)


def release_json(version: str, published: str = '2026-12-04T20:15:26Z',
                 run: str = '47399449666', draft: bool = False) -> dict:
    return {
        'tag_name': version,
        'draft': draft,
        'published_at': published,
        'body': ('Changes\r\n\r\nSee [this GitHub Actions Run]'
                 f'(https://github.com/imputnet/helium-windows/actions/runs/'
                 f'{run}) for the [Workflow file](https://github.com/imputnet/'
                 f'helium-windows/actions/runs/{run}/workflow) used'),
        'assets': [
            {'name': f'helium_{version}_arm64-windows.zip',
             'browser_download_url': 'https://github.com/arm64.zip'},
            {'name': f'helium_{version}_x64-windows.zip',
             'browser_download_url': f'https://github.com/imputnet/'
                                     f'helium-windows/releases/download/'
                                     f'{version}/helium_{version}_x64-'
                                     f'windows.zip'},
        ],
    }


class ParseTest(unittest.TestCase):

    def test_recent_releases(self):
        releases = parse_releases([
            release_json('0.22.7.1'),
            release_json('0.22.6.2', draft=True),
            release_json('0.22.6.1', published='2026-12-02T17:52:30Z',
                         run='46922695254'),
            release_json('0.22.5.1', published='2026-11-25T19:11:58Z'),
        ], CONFIG, SINCE)
        self.assertEqual(
            [(r.version, r.run_id) for r in releases],
            [('0.22.7.1', 47399449666), ('0.22.6.1', 46922695254)])
        self.assertTrue(releases[0].asset_url.endswith(
            '/0.22.7.1/helium_0.22.7.1_x64-windows.zip'))

    def test_release_without_run_link_needs_a_look(self):
        data = release_json('0.22.7.1')
        data['body'] = 'no link'
        with self.assertRaisesRegex(HeliumError, 'links 0 build runs'):
            parse_releases([data], CONFIG, SINCE)

    def test_run_link_of_another_repository_is_ignored(self):
        data = release_json('0.22.7.1')
        data['body'] = data['body'].replace('imputnet/helium-windows',
                                            'someone/helium-windows')
        with self.assertRaises(HeliumError):
            parse_releases([data], CONFIG, SINCE)

    def test_release_without_x64_zip_needs_a_look(self):
        data = release_json('0.22.7.1')
        data['assets'] = data['assets'][:1]
        with self.assertRaisesRegex(HeliumError, 'no asset'):
            parse_releases([data], CONFIG, SINCE)

    def test_symbols_artifact(self):
        url = ('https://api.github.com/repos/imputnet/helium-windows/actions/'
               'artifacts/15633769772/zip')
        data = {'artifacts': [
            {'name': 'helium-x86_64', 'expired': False,
             'archive_download_url': 'https://api.github.com/other'},
            {'name': 'helium-windows-x86_64-symbols', 'expired': False,
             'archive_download_url': url},
        ]}
        self.assertEqual(
            parse_symbols_artifact(data, CONFIG.symbols_artifact, 1), url)

    def test_expired_or_missing_symbols_artifact(self):
        expired = {'artifacts': [
            {'name': 'helium-windows-x86_64-symbols', 'expired': True,
             'archive_download_url': 'https://api.github.com/x'}]}
        with self.assertRaisesRegex(HeliumNotAvailable, 'expired'):
            parse_symbols_artifact(expired, CONFIG.symbols_artifact, 1)
        with self.assertRaisesRegex(HeliumNotAvailable, 'has no artifact'):
            parse_symbols_artifact({'artifacts': []},
                                   CONFIG.symbols_artifact, 1)


def zip_bytes(members: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as z:
        for name, data in members.items():
            z.writestr(name, data)
    return buffer.getvalue()


class RangeServer:
    """Serves one file with Range support. Paths other than the current one
    get 403, like an expired signed URL."""

    def __init__(self, data: bytes):
        self.data = data
        self.path = '/file?sig=1'
        self.requests = 0
        server = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                server.requests += 1
                if self.path != server.path:
                    self.send_error(403)
                    return
                match = re.fullmatch(r'bytes=(\d+)-(\d+)',
                                     self.headers.get('Range', ''))
                start, end = int(match.group(1)), int(match.group(2))
                end = min(end, len(server.data) - 1)
                self.send_response(206)
                self.send_header('Content-Range',
                                 f'bytes {start}-{end}/{len(server.data)}')
                self.send_header('Content-Length', str(end - start + 1))
                self.end_headers()
                self.wfile.write(server.data[start:end + 1])

            def log_message(self, *args):
                pass

        self.httpd = http.server.ThreadingHTTPServer(('127.0.0.1', 0),
                                                     Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever,
                                       daemon=True)
        self.thread.start()

    def url(self) -> str:
        return f'http://127.0.0.1:{self.httpd.server_port}{self.path}'

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class RangeFileTest(unittest.TestCase):

    def setUp(self):
        self.members = {
            'helium_1.0.0.1_x64-windows/chrome.dll': bytes(range(256)) * 4000,
            'helium_1.0.0.1_x64-windows/other.dll': b'x' * 100000,
        }
        self.server = RangeServer(zip_bytes(self.members))
        self.addCleanup(self.server.close)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def test_extracts_one_member(self):
        archive = io.BufferedReader(RangeFile(self.server.url), 4096)
        out = self.tmp / 'chrome.dll'
        extract_member(archive, 'helium_1.0.0.1_x64-windows/chrome.dll', out)
        self.assertEqual(
            out.read_bytes(),
            self.members['helium_1.0.0.1_x64-windows/chrome.dll'])

    def test_renews_an_expired_url(self):
        resolved = []

        def resolve():
            resolved.append(self.server.path)
            return self.server.url()

        archive = io.BufferedReader(RangeFile(resolve), 4096)
        self.server.path = '/file?sig=2'  # The first URL expires.
        out = self.tmp / 'chrome.dll'
        extract_member(archive, 'helium_1.0.0.1_x64-windows/chrome.dll', out)
        self.assertEqual(resolved, ['/file?sig=1', '/file?sig=2'])
        self.assertEqual(
            out.read_bytes(),
            self.members['helium_1.0.0.1_x64-windows/chrome.dll'])

    def test_missing_member(self):
        archive = io.BufferedReader(RangeFile(self.server.url), 4096)
        with self.assertRaisesRegex(HeliumError, 'not in the zip'):
            extract_member(archive, 'chrome.dll.pdb', self.tmp / 'x')


class ConfigTest(unittest.TestCase):

    def test_repository_config(self):
        import json
        config = json.loads(
            (Path(__file__).resolve().parent / 'config.json').read_text())
        parsed = HeliumConfig.from_json(config['helium'])
        self.assertEqual(parsed, CONFIG)


if __name__ == '__main__':
    unittest.main()
