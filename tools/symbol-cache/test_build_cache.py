"""Tests for build_cache.py. The network calls are replaced with synthetic
installers and PDBs."""

from __future__ import annotations

import contextlib
import gzip
import hashlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_cache  # noqa: E402
import helium  # noqa: E402
from build_cache import (BuildError, Installer,  # noqa: E402
                         binary_timestamp, cache_content, copy_gunzip,
                         parse_binary_list, parse_omaha_response,
                         parse_serving_versions, parse_tag_commit_time,
                         read_gunzip_head, save_index, symbols_sha256)
from test_pdb_publics import (DBI_AGE, GUID, build_pdb, build_pe,  # noqa: E402
                              pub32)
from mod_symbols import (hooked_symbols_from_mod_source,  # noqa: E402
                         symbols_from_mod_source)
from test_sevenzip import build_7z  # noqa: E402

VERSION = '1.0.0.1'
PDB_ID = 'DE57ACB5DDEEFF094C4C44205044422E3'
NAMES = ['?A@@YAXXZ', '?B@@YAXXZ', '?C@@YAXXZ']

MOD_SOURCE = '''
    WindhawkUtils::SYMBOL_HOOK chromeDllHooks[] = {
        {{L"?A@@YAXXZ"}, &address[kA], nullptr, true},
        {{L"?B@@YAXXZ"}, &address[kB], nullptr, true},
        {{L"?C@@YAXXZ"}, &address[kC], nullptr, true},
    };
'''

OMAHA_RESPONSE = b'''<?xml version="1.0" encoding="UTF-8"?>
<response protocol="3.0" server="prod"><app appid="{8A69D345-D564-463C-AFF1-A69D9E530F96}" status="ok">
<updatecheck status="ok"><urls>
<url codebase="http://edgedl.me.gvt1.com/edgedl/release2/chrome/abc_158.0.8127.37/"/>
<url codebase="https://edgedl.me.gvt1.com/edgedl/release2/chrome/abc_158.0.8127.37/"/>
<url codebase="https://dl.google.com/release2/chrome/abc_158.0.8127.37/"/>
</urls><manifest version="158.0.8127.37"><packages>
<package hash_sha256="e642" name="158.0.8127.37_chrome_installer_uncompressed.exe" required="true" size="536480168"/>
</packages></manifest></updatecheck></app></response>'''


def installer_bytes(version: str = VERSION) -> bytes:
    return build_7z([('copy', [
        (f'Chrome-bin/{version}/chrome.dll', build_pe(GUID, DBI_AGE)),
        (f'Chrome-bin/{version}/other.dll', b'other'),
    ])], directories=['Chrome-bin'], prefix=b'MZ' + b'\x00' * 100)


CLEAN_RECORDS = pub32('?A@@YAXXZ', 1, 0x100) + pub32('?B@@YAXXZ', 1, 0x200)

# The PE timestamp and SizeOfImage that build_pe writes by default.
PE_TIMESTAMP = 0x6AF4D8FF
SIZE_OF_IMAGE = 0x12DC1000
X64_KEY = f'{PE_TIMESTAMP:08X}{SIZE_OF_IMAGE:x}'


class FakeNetwork:
    """Stands in for the network functions of build_cache."""

    def __init__(self, records: bytes = CLEAN_RECORDS):
        self.installer = installer_bytes()
        self.pdb = build_pdb(records)
        self.installer_downloads = 0
        self.pdb_downloads = 0
        # The symbol server's chrome.dll files with VERSION's PE timestamp.
        self.binaries = {
            X64_KEY: build_pe(GUID, DBI_AGE, version=VERSION),
        }
        self.binary_downloads: list[str] = []
        self.header_downloads: list[str] = []

    def serving_versions(self, channel: str) -> list[str]:
        return [VERSION]

    def find_installer(self, ap: str, version: str) -> Installer:
        return Installer(version, 'https://example.invalid/installer.exe',
                         len(self.installer),
                         hashlib.sha256(self.installer).hexdigest())

    def download(self, url, path, expected_sha256=None, expected_size=None):
        self.installer_downloads += 1
        path.write_bytes(self.installer)

    def download_pdb(self, pdb_id: str, path: Path) -> None:
        self.pdb_downloads += 1
        path.write_bytes(self.pdb)

    def tag_commit_time(self, version: str) -> int:
        return PE_TIMESTAMP - int(version.split('.')[3])

    def symbol_server_binaries(self, timestamp: int) -> list[tuple[str, int]]:
        return parse_binary_list(
            {'items': [{'name': f'chrome.dll/{key}/chrome.dll'}
                       for key in self.binaries]}, timestamp)

    def binary_header(self, key: str) -> bytes:
        self.header_downloads.append(key)
        return self.binaries[key][:build_cache.PE_HEADER_SIZE]

    def download_binary(self, key: str, path: Path) -> None:
        self.binary_downloads.append(key)
        path.write_bytes(self.binaries[key])

    @contextlib.contextmanager
    def patched(self):
        with mock.patch.multiple(
                build_cache,
                serving_versions=self.serving_versions,
                find_installer=self.find_installer,
                download=self.download,
                download_pdb=self.download_pdb,
                tag_commit_time=self.tag_commit_time,
                symbol_server_binaries=self.symbol_server_binaries,
                binary_header=self.binary_header,
                download_binary=self.download_binary):
            yield


def not_offered(ap, version):
    raise build_cache.NotOffered('Omaha does not offer this build')


class BuildTest(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.out = self.tmp / 'out'
        self.mod = self.tmp / 'mod.wh.cpp'
        self.mod.write_text(MOD_SOURCE, encoding='utf-8')
        self.write_config(['?A@@YAXXZ'])
        patcher = mock.patch.dict(os.environ, {'GITHUB_SHA': ''})
        patcher.start()
        self.addCleanup(patcher.stop)

    def write_config(self, required: list[str],
                     symbols_hash: str | None = None,
                     call_only: list[str] | None = None):
        namespace = {
            'symbolsSha256': symbols_hash or symbols_sha256(NAMES),
            'required': required,
        }
        if call_only is not None:
            namespace['callOnly'] = call_only
        config = self.tmp / 'config.json'
        config.write_text(json.dumps({
            'channels': {'stable': 'x64-stable-multi-chrome'},
            'namespaces': {'t1': namespace},
        }), encoding='utf-8')
        patcher = mock.patch.object(build_cache, 'CONFIG_PATH', config)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_main(self, network: FakeNetwork, *extra: str) -> tuple[int, str]:
        out = io.StringIO()
        with network.patched(), contextlib.redirect_stdout(out):
            code = build_cache.main([
                '--mod', str(self.mod), '--namespace', 't1', '--out',
                str(self.out), '--work', str(self.tmp), *extra
            ])
        return code, out.getvalue()

    def cache_file(self) -> Path:
        return self.out / 't1' / f'pdb_{PDB_ID}.txt'

    def test_builds_cache_file(self):
        network = FakeNetwork()
        code, log = self.run_main(network)
        self.assertEqual(code, 0, log)
        self.assertEqual(
            self.cache_file().read_text(encoding='utf-8'),
            f'1#chrome-{VERSION}#gen-local#?A@@YAXXZ#{0x1100}'
            f'#?B@@YAXXZ#{0x1200}#?C@@YAXXZ#')
        index = json.loads((self.out / 'index.json').read_text())
        self.assertEqual(index['builds'][VERSION]['pdbId'], PDB_ID)
        self.assertEqual(index['builds'][VERSION]['channels'], ['stable'])
        self.assertEqual(index['builds'][VERSION]['namespaces'], ['t1'])
        # Downloads are removed.
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()),
                         ['config.json', 'mod.wh.cpp', 'out'])

    def test_skips_known_build(self):
        self.run_main(FakeNetwork())
        network = FakeNetwork()
        code, log = self.run_main(network)
        self.assertEqual(code, 0, log)
        self.assertIn('already done', log)
        self.assertEqual(network.installer_downloads, 0)

    def test_uses_symbol_store(self):
        network = FakeNetwork()
        store = self.tmp / 'store'
        pdb_dir = store / 'chrome.dll.pdb' / PDB_ID
        pdb_dir.mkdir(parents=True)
        (pdb_dir / 'chrome.dll.pdb').write_bytes(network.pdb)
        code, log = self.run_main(network, '--symbol-store', str(store))
        self.assertEqual(code, 0, log)
        self.assertEqual(network.pdb_downloads, 0)
        self.assertTrue(self.cache_file().exists())

    def test_icf_alias_blocks_the_file(self):
        records = CLEAN_RECORDS + pub32('?Folded@@YAXXZ', 1, 0x200)
        code, log = self.run_main(FakeNetwork(records))
        self.assertEqual(code, 1)
        self.assertIn('ICF', log)
        self.assertFalse(self.cache_file().exists())

    def test_icf_alias_of_call_only_symbol_is_allowed(self):
        self.write_config(['?A@@YAXXZ'], call_only=['?B@@YAXXZ'])
        records = CLEAN_RECORDS + pub32('?Folded@@YAXXZ', 1, 0x200)
        code, log = self.run_main(FakeNetwork(records))
        self.assertEqual(code, 0, log)
        self.assertIn('allowed because the mod only calls it', log)
        self.assertEqual(
            self.cache_file().read_text(encoding='utf-8'),
            f'1#chrome-{VERSION}#gen-local#?A@@YAXXZ#{0x1100}'
            f'#?B@@YAXXZ#{0x1200}#?C@@YAXXZ#')

    def test_icf_alias_of_hooked_symbol_still_blocks(self):
        self.write_config(['?A@@YAXXZ'], call_only=['?B@@YAXXZ'])
        records = CLEAN_RECORDS + pub32('?Folded@@YAXXZ', 1, 0x100)
        code, log = self.run_main(FakeNetwork(records))
        self.assertEqual(code, 1)
        self.assertIn('?A@@YAXXZ at 0x1100 shares its address', log)
        self.assertFalse(self.cache_file().exists())

    def test_call_only_symbol_must_be_in_mod(self):
        self.write_config(['?A@@YAXXZ'], call_only=['?Z@@YAXXZ'])
        code, log = self.run_main(FakeNetwork())
        self.assertEqual(code, 1)
        self.assertIn('Call-only symbols are not in the mod', log)

    def test_symbol_outside_code_blocks_the_file(self):
        records = CLEAN_RECORDS + pub32('?C@@YAXXZ', 2, 0x10)
        code, log = self.run_main(FakeNetwork(records))
        self.assertEqual(code, 1)
        self.assertIn('not in executable code', log)
        self.assertFalse(self.cache_file().exists())

    def test_missing_required_symbol_is_written_but_fails(self):
        self.write_config(['?C@@YAXXZ'])
        code, log = self.run_main(FakeNetwork())
        self.assertEqual(code, 1)
        self.assertIn('Required symbol is missing', log)
        self.assertTrue(self.cache_file().exists())

    def test_symbol_list_must_match_namespace(self):
        self.write_config(['?A@@YAXXZ'], symbols_hash='0' * 64)
        code, log = self.run_main(FakeNetwork())
        self.assertEqual(code, 1)
        self.assertIn('add a new namespace', log)

    def test_partial_rollout_comes_from_symbol_server(self):
        network = FakeNetwork()
        # An arm64 image with the same timestamp and a larger SizeOfImage is
        # tried first and passed over without downloading it.
        arm64_key = f'{PE_TIMESTAMP:08X}{SIZE_OF_IMAGE + 0x1000:x}'
        network.binaries[arm64_key] = build_pe(
            GUID, DBI_AGE, machine=0xAA64, size_of_image=SIZE_OF_IMAGE + 0x1000,
            version=VERSION)
        with mock.patch.object(network, 'find_installer', not_offered):
            code, log = self.run_main(network)
        self.assertEqual(code, 0, log)
        self.assertEqual(network.header_downloads, [arm64_key, X64_KEY])
        self.assertEqual(network.binary_downloads, [X64_KEY])
        self.assertEqual(network.installer_downloads, 0)
        self.assertIn(f'{arm64_key} is not an x64 image', log)
        self.assertTrue(self.cache_file().exists())
        index = json.loads((self.out / 'index.json').read_text())
        self.assertEqual(index['builds'][VERSION]['pdbId'], PDB_ID)

    def test_symbol_server_binary_of_another_version_fails(self):
        network = FakeNetwork()
        network.binaries[X64_KEY] = build_pe(GUID, DBI_AGE, version='9.9.9.9')
        with mock.patch.object(network, 'find_installer', not_offered):
            code, log = self.run_main(network)
        self.assertEqual(code, 1)
        self.assertIn('is version 9.9.9.9, expected 1.0.0.1', log)
        self.assertFalse(self.cache_file().exists())

    def test_partial_rollout_without_x64_yet_is_skipped(self):
        network = FakeNetwork()
        # Only the arm64 image has been uploaded so far.
        arm64_key = f'{PE_TIMESTAMP:08X}{SIZE_OF_IMAGE + 0x1000:x}'
        network.binaries = {arm64_key: build_pe(
            GUID, DBI_AGE, machine=0xAA64, size_of_image=SIZE_OF_IMAGE + 0x1000,
            version=VERSION)}
        with mock.patch.object(network, 'find_installer', not_offered):
            code, log = self.run_main(network)
            self.assertEqual(code, 0, log)
            self.assertIn('skipped', log)
            self.assertIn('no x64 chrome.dll with PE timestamp', log)
            self.assertFalse(self.cache_file().exists())
            self.assertEqual(network.binary_downloads, [])
            # Asking for that build explicitly is a failure.
            code, _ = self.run_main(network, '--channel', 'stable',
                                    '--version', VERSION)
            self.assertEqual(code, 1)

    def test_x64_binary_with_other_size_fails(self):
        network = FakeNetwork()
        network.binaries[X64_KEY] = build_pe(
            GUID, DBI_AGE, size_of_image=SIZE_OF_IMAGE + 0x1000,
            version=VERSION)
        with mock.patch.object(network, 'find_installer', not_offered):
            code, log = self.run_main(network)
        self.assertEqual(code, 1)
        self.assertIn('failed', log)
        self.assertFalse(self.cache_file().exists())
        self.assertEqual(network.binary_downloads, [])

    def test_build_not_offered_is_skipped(self):
        network = FakeNetwork()
        network.binaries = {}
        with mock.patch.object(network, 'find_installer', not_offered):
            code, log = self.run_main(network)
            self.assertEqual(code, 0, log)
            self.assertIn('skipped', log)
            self.assertIn('no chrome.dll with PE timestamp', log)
            # Asking for that build explicitly is a failure.
            code, _ = self.run_main(network, '--channel', 'stable',
                                    '--version', VERSION)
            self.assertEqual(code, 1)

    def test_rejects_bad_version(self):
        code, log = self.run_main(FakeNetwork(), '--channel', 'stable',
                                  '--version', '1.0.0.1"/><x')
        self.assertEqual(code, 1)
        self.assertIn('Not a Chrome version', log)

    def test_single_version(self):
        code, log = self.run_main(FakeNetwork(), '--channel', 'stable',
                                  '--version', VERSION)
        self.assertEqual(code, 0, log)
        self.assertTrue(self.cache_file().exists())

    def test_installer_without_the_version_fails(self):
        network = FakeNetwork()
        network.installer = installer_bytes('9.9.9.9')
        code, log = self.run_main(network)
        self.assertEqual(code, 1)
        self.assertIn('not in the archive', log)


HELIUM_VERSION = '0.22.7.1'
HELIUM_GUID = uuid.UUID('11111111-2222-3333-4444-555555555555')
HELIUM_PDB_ID = '11111111222233334444555555555555' + format(DBI_AGE, 'X')
HELIUM_CONFIG = {
    'repo': 'imputnet/helium-windows',
    'asset': 'helium_{version}_x64-windows.zip',
    'dllInAsset': 'helium_{version}_x64-windows/chrome.dll',
    'symbolsArtifact': 'helium-windows-x86_64-symbols',
    'pdbInArtifact': 'chrome.dll.pdb',
}


class FakeHelium:
    """Stands in for the network functions of helium.py."""

    def __init__(self, network: FakeNetwork):
        self.network = network
        self.dll = build_pe(GUID, DBI_AGE, version=HELIUM_VERSION)
        self.releases = [helium.HeliumRelease(
            HELIUM_VERSION, 47399449666, 'https://github.com/x.zip')]
        self.pdb_downloads = 0
        self.expired = False

    def recent_releases(self, config, token, since):
        assert token == 'token'
        return self.releases

    def release(self, config, token, version):
        for release in self.releases:
            if release.version == version:
                return release
        raise helium.HeliumNotAvailable(f'Helium has no release {version}')

    def download_dll(self, config, release, path):
        path.write_bytes(self.dll)

    def download_pdb(self, config, token, release, path):
        if self.expired:
            raise helium.HeliumNotAvailable('the symbols artifact expired')
        self.pdb_downloads += 1
        path.write_bytes(self.network.pdb)

    @contextlib.contextmanager
    def patched(self):
        with mock.patch.multiple(
                helium,
                recent_releases=self.recent_releases,
                release=self.release,
                download_dll=self.download_dll,
                download_pdb=self.download_pdb):
            yield


class HeliumBuildTest(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.out = self.tmp / 'out'
        self.mod = self.tmp / 'mod.wh.cpp'
        self.mod.write_text(MOD_SOURCE, encoding='utf-8')
        self.write_config(helium_enabled=True)
        patcher = mock.patch.dict(os.environ, {'GITHUB_SHA': '',
                                               'GITHUB_TOKEN': 'token'})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.network = FakeNetwork()
        self.helium = FakeHelium(self.network)

    def write_config(self, helium_enabled: bool):
        namespace = {'symbolsSha256': symbols_sha256(NAMES),
                     'required': ['?A@@YAXXZ']}
        if helium_enabled:
            namespace['helium'] = True
        config = self.tmp / 'config.json'
        config.write_text(json.dumps({
            'channels': {'stable': 'x64-stable-multi-chrome'},
            'helium': HELIUM_CONFIG,
            'namespaces': {'t1': namespace},
        }), encoding='utf-8')
        patcher = mock.patch.object(build_cache, 'CONFIG_PATH', config)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_main(self, *extra: str) -> tuple[int, str]:
        out = io.StringIO()
        with self.network.patched(), self.helium.patched(), \
                contextlib.redirect_stdout(out):
            code = build_cache.main([
                '--mod', str(self.mod), '--namespace', 't1', '--out',
                str(self.out), '--work', str(self.tmp), *extra
            ])
        return code, out.getvalue()

    def test_builds_helium_release(self):
        # Chrome and Helium builds with different PDBs.
        self.helium.dll = build_pe(HELIUM_GUID, DBI_AGE,
                                   version=HELIUM_VERSION)
        self.network.pdb = build_pdb(CLEAN_RECORDS)
        helium_pdb = build_pdb(CLEAN_RECORDS, guid=HELIUM_GUID)

        def download_pdb(config, token, release, path):
            path.write_bytes(helium_pdb)

        self.helium.download_pdb = download_pdb
        code, log = self.run_main()
        self.assertEqual(code, 0, log)
        path = self.out / 't1' / f'pdb_{HELIUM_PDB_ID}.txt'
        self.assertTrue(path.read_text().startswith(
            f'1#helium-{HELIUM_VERSION}#gen-local#?A@@YAXXZ#'))
        index = json.loads((self.out / 'index.json').read_text())
        self.assertEqual(index['builds'][HELIUM_VERSION]['channels'],
                         ['helium'])
        self.assertEqual(index['builds'][VERSION]['channels'], ['stable'])

    def test_skips_known_release(self):
        self.run_main('--channel', 'helium')
        self.helium.pdb_downloads = 0
        code, log = self.run_main('--channel', 'helium')
        self.assertEqual(code, 0, log)
        self.assertIn('helium 0.22.7.1: already done', log)

    def test_expired_symbols_are_skipped(self):
        self.helium.expired = True
        code, log = self.run_main('--channel', 'helium')
        self.assertEqual(code, 0, log)
        self.assertIn('skipped: the symbols artifact expired', log)
        code, log = self.run_main('--channel', 'helium',
                                  '--version', HELIUM_VERSION)
        self.assertEqual(code, 1, log)

    def test_dll_of_another_version_fails(self):
        self.helium.dll = build_pe(GUID, DBI_AGE, version='158.0.8127.108')
        code, log = self.run_main('--channel', 'helium')
        self.assertEqual(code, 1)
        self.assertIn('not the x64 build of this version (158.0.8127.108)',
                      log)
        self.assertEqual(self.helium.pdb_downloads, 0)

    def test_single_release(self):
        self.helium.dll = build_pe(GUID, DBI_AGE, version='0.22.1.1')
        self.helium.releases.append(helium.HeliumRelease(
            '0.22.1.1', 1, 'https://github.com/old.zip'))
        code, log = self.run_main('--channel', 'helium',
                                  '--version', '0.22.1.1')
        self.assertEqual(code, 0, log)
        self.assertIn('helium 0.22.1.1: from run 1', log)

    def test_needs_token(self):
        with mock.patch.dict(os.environ, {'GITHUB_TOKEN': ''}):
            code, log = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn('GITHUB_TOKEN', log)

    def test_namespace_without_helium(self):
        self.write_config(helium_enabled=False)
        code, log = self.run_main()
        self.assertEqual(code, 0, log)
        self.assertNotIn('helium', log)
        code, log = self.run_main('--channel', 'helium')
        self.assertEqual(code, 1)
        self.assertIn('Unknown channels', log)


class ModTest(unittest.TestCase):
    """The mod in this repository and config.json agree."""

    def test_mod_uses_latest_namespace(self):
        repo = Path(__file__).resolve().parents[2]
        source = (repo / 'chrome-acrylic-titlebar.wh.cpp').read_text(
            encoding='utf-8')
        config = json.loads(build_cache.CONFIG_PATH.read_text(
            encoding='utf-8'))
        latest = list(config['namespaces'])[-1]

        url = ''.join(re.findall(
            r'L"([^"]*)"',
            re.search(r'kSymbolCacheUrl\[\]\s*=\s*((?:\s*L"[^"]*")+);',
                      source).group(1)))
        self.assertEqual(
            url, 'https://raw.githubusercontent.com/shiinamachi/'
            f'wh-chrome-acrylic-titlebar/symbol-cache/{latest}')
        self.assertEqual(
            symbols_sha256(symbols_from_mod_source(source)),
            config['namespaces'][latest]['symbolsSha256'])


    def test_call_only_symbols_are_not_hooked(self):
        repo = Path(__file__).resolve().parents[2]
        source = (repo / 'chrome-acrylic-titlebar.wh.cpp').read_text(
            encoding='utf-8')
        config = json.loads(build_cache.CONFIG_PATH.read_text(
            encoding='utf-8'))
        latest = config['namespaces'][list(config['namespaces'])[-1]]
        names = symbols_from_mod_source(source)
        hooked = hooked_symbols_from_mod_source(source)
        self.assertIn(
            '?ShouldWindowContentsBeTransparent@BrowserDesktopWindowTreeHostWin'
            '@@EEBA_NXZ', hooked)
        for name in latest.get('callOnly', []):
            self.assertIn(name, names)
            self.assertNotIn(name, hooked)
        # Every other hook is on a Windows function, so no chrome.dll hook
        # is passed over by hooked_symbols_from_mod_source.
        targets = re.findall(r'SetFunctionHook\(\s*(\w+)\s*,', source)
        self.assertEqual(
            set(targets),
            {'DwmSetWindowAttribute', 'GetWindowLongPtrW',
             'SetWindowLongPtrW', 'GetWindowLongW', 'SetWindowLongW',
             'loader'})
        self.assertEqual(
            len(re.findall(r'SetFunctionHook\(', source)),
            len(targets) + len(re.findall(
                r'SetFunctionHook\(\s*reinterpret_cast<[^>]*>\(\s*address\[',
                source)))


class ModSymbolsTest(unittest.TestCase):

    def test_hooked_symbols(self):
        source = MOD_SOURCE + '''
            WindhawkUtils::SetFunctionHook(
                reinterpret_cast<Paint_t>(address[kA]), A_Hook, &g_origA);
            // WindhawkUtils::SetFunctionHook(reinterpret_cast<T>(address[kC]),
            g_b = reinterpret_cast<B_t>(address[kB]);
        '''
        self.assertEqual(hooked_symbols_from_mod_source(source),
                         {'?A@@YAXXZ'})

    def test_hooked_slot_outside_table(self):
        source = MOD_SOURCE + '''
            SetFunctionHook(reinterpret_cast<T>(address[kD]), D_Hook, &g_d);
        '''
        with self.assertRaises(ValueError):
            hooked_symbols_from_mod_source(source)


class HelpersTest(unittest.TestCase):

    def test_parse_serving_versions(self):
        data = {'releases': [{'version': '158.0.8127.89', 'fraction': 1},
                             {'version': '158.0.8127.37', 'fraction': 0.495},
                             {'version': '157.0.8103.81', 'fraction': 0},
                             {'version': '158.0.8127.89', 'fraction': 1},
                             {'version': '159.0.8154.33'}]}
        self.assertEqual(parse_serving_versions(data),
                         ['158.0.8127.89', '158.0.8127.37', '159.0.8154.33'])
        self.assertEqual(parse_serving_versions({}), [])
        self.assertEqual(
            parse_serving_versions({'releases': [{'version': '1.2.3"/>'}]}),
            [])

    def test_parse_tag_commit_time(self):
        body = (b")]}'\n" + json.dumps({
            'committer': {'time': 'Mon Nov 30 23:13:45 2026'},
        }).encode())
        self.assertEqual(parse_tag_commit_time(body), 0x6B0E0394 - 107)
        body = json.dumps({
            'committer': {'time': 'Tue Dec 01 08:13:45 2026 +0900'},
        }).encode()
        self.assertEqual(parse_tag_commit_time(body), 0x6B0E0394 - 107)
        with self.assertRaises(BuildError):
            parse_tag_commit_time(b'{"committer": {"time": "yesterday"}}')

    def test_binary_timestamp(self):
        self.assertEqual(binary_timestamp('158.0.8127.107', 0x6B0E0394 - 107),
                         0x6B0E0394)

    def test_parse_binary_list(self):
        data = {'items': [
            {'name': 'chrome.dll/6B0E03941130e000/chrome.dll'},
            {'name': 'chrome.dll/6B0E039412fc0000/chrome.dll'},
            {'name': 'chrome.dll/6B0E039411b91000/chrome.dll'},
            {'name': 'chrome.dll/6B0E039512fc0000/chrome.dll'},
            {'name': 'chrome.dll/6B0E039412fc0000/other.dll'},
            {'name': 'chrome.dll/6b0e039412fc0000/chrome.dll'},
        ]}
        self.assertEqual(parse_binary_list(data, 0x6B0E0394), [
            ('6B0E039412fc0000', 0x12FC0000),
            ('6B0E039411b91000', 0x11B91000),
            ('6B0E03941130e000', 0x1130E000),
        ])
        self.assertEqual(parse_binary_list({}, 0x6B0E0394), [])

    def test_parse_omaha_response(self):
        installer = parse_omaha_response(OMAHA_RESPONSE)
        self.assertEqual(installer.version, '158.0.8127.37')
        self.assertEqual(
            installer.url, 'https://dl.google.com/release2/chrome/abc_158.0.'
            '8127.37/158.0.8127.37_chrome_installer_uncompressed.exe')
        self.assertEqual(installer.size, 536480168)

    def test_parse_omaha_noupdate(self):
        body = (b'<response><app status="ok"><updatecheck status="noupdate"/>'
                b'</app></response>')
        with self.assertRaises(build_cache.NotOffered):
            parse_omaha_response(body)
        body = body.replace(b'noupdate', b'error-internal')
        with self.assertRaisesRegex(BuildError, 'error-internal'):
            parse_omaha_response(body)

    def test_copy_gunzip(self):
        data = os.urandom(3 << 20)
        out = io.BytesIO()
        copy_gunzip(io.BytesIO(gzip.compress(data)), out)
        self.assertEqual(out.getvalue(), data)
        with self.assertRaises(BuildError):
            copy_gunzip(io.BytesIO(gzip.compress(data)[:-100]), io.BytesIO())

    def test_read_gunzip_head(self):
        data = os.urandom(3 << 20)
        source = io.BytesIO(gzip.compress(data))
        self.assertEqual(read_gunzip_head(source, 4096), data[:4096])
        self.assertLess(source.tell(), 1 << 20)
        self.assertEqual(read_gunzip_head(io.BytesIO(gzip.compress(b'ab')),
                                          4096), b'ab')

    def test_cache_content_rejects_separator(self):
        with self.assertRaises(BuildError):
            cache_content('a#b', 'c', {})

    def test_index_is_sorted_by_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, 'index.json')
            save_index(path, {'builds': {'10.0.0.0': {}, '9.0.0.0': {}}})
            index = json.loads(path.read_text())
            self.assertEqual(list(index['builds']), ['9.0.0.0', '10.0.0.0'])


if __name__ == '__main__':
    unittest.main()
