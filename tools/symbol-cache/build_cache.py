"""Builds Windhawk online symbol cache files for Chrome builds.

For each Chrome build that is being served or was served in the last few
days (or the one given with --version), downloads the official installer and
takes chrome.dll out of it, downloads the matching PDB from Chromium's symbol
server, finds the mod's symbols and writes
`<out>/<namespace>/pdb_<PDB ID>.txt` in the format that Windhawk's engine
reads. Builds whose file already exists are skipped. For a build that the
update server doesn't hand out (a partial rollout), chrome.dll comes from
Chromium's symbol server instead.

Namespaces with `"helium": true` also get the Helium for Windows releases of
the last few days (channel `helium`; see helium.py). Those need a GitHub token
in GITHUB_TOKEN.

Usage:
    python build_cache.py --mod chrome-acrylic-titlebar.wh.cpp \\
        --namespace s1 --out <cache checkout> [--version 158.0.8127.37 \\
        --channel stable] [--symbol-store DIR] [--work DIR]

Exits with 1 if any build failed or has a problem that needs a look; the
files of the other builds are still written.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import urllib.error
import urllib.request
import xml.etree.ElementTree as ElementTree
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO, Iterable

sys.path.insert(0, str(Path(__file__).resolve().parent))

import helium  # noqa: E402
import sevenzip  # noqa: E402
from mod_symbols import symbols_from_mod_source  # noqa: E402
from pdb_publics import (IMAGE_FILE_MACHINE_AMD64, Pdb,  # noqa: E402
                         PdbError, find_publics, read_pe_header,
                         read_pe_info)

CONFIG_PATH = Path(__file__).resolve().parent / 'config.json'

VERSION_HISTORY_URL = (
    'https://versionhistory.googleapis.com/v1/chrome/platforms/win64/'
    'channels/{channel}/versions/all/releases?filter=endtime%3E{since}')
# Builds whose rollout ended this many days ago still get a file: Chrome
# keeps running the old build until it restarts.
RECENT_DAYS = 7
OMAHA_URL = 'https://tools.google.com/service/update2'
CHROME_APP_ID = '{8A69D345-D564-463C-AFF1-A69D9E530F96}'
SYMBOL_SERVER = 'https://chromium-browser-symsrv.commondatastorage.googleapis.com'
SYMBOL_SERVER_LIST_URL = (
    'https://storage.googleapis.com/storage/v1/b/chromium-browser-symsrv/o'
    '?prefix=chrome.dll/{timestamp:08X}&fields=items(name)')
GITILES_TAG_URL = ('https://chromium.googlesource.com/chromium/src/+/refs/'
                   'tags/{version}?format=JSON')
USER_AGENT = 'wh-chrome-acrylic-titlebar-symbol-cache'
HELIUM_CHANNEL = 'helium'

VERSION_PATTERN = re.compile(r'\d{1,5}(\.\d{1,5}){3}')
CACHE_SEPARATOR = '#'
TIMEOUT = 60
COPY_CHUNK = 1 << 20
# Enough of a chrome.dll for its PE headers.
PE_HEADER_SIZE = 4096
HEAD_CHUNK = 64 << 10


class BuildError(Exception):
    pass


class NotOffered(BuildError):
    """The build can't be found where it is looked for. Omaha doesn't hand
    out builds of a partial rollout; those are looked for on the symbol
    server, which may not have them yet."""


# Network


def _request(url: str, data: bytes | None = None,
             headers: dict[str, str] | None = None):
    request = urllib.request.Request(url, data=data, headers={
        'User-Agent': USER_AGENT,
        **(headers or {}),
    })
    return urllib.request.urlopen(request, timeout=TIMEOUT)


def serving_versions(channel: str) -> list[str]:
    """The versions that a channel is serving now (several while a rollout
    is in progress) or served in the last RECENT_DAYS days."""
    since = (datetime.datetime.now(datetime.timezone.utc) -
             datetime.timedelta(days=RECENT_DAYS))
    url = VERSION_HISTORY_URL.format(
        channel=channel, since=since.strftime('%Y-%m-%dT%H:%M:%SZ'))
    with _request(url) as response:
        return parse_serving_versions(json.load(response))


def parse_serving_versions(data: dict) -> list[str]:
    """Versions with a non-zero rollout fraction, in the listed order."""
    versions = []
    for release in data.get('releases', []):
        version = release.get('version')
        if not version or not VERSION_PATTERN.fullmatch(version):
            continue
        if release.get('fraction', 1) <= 0:
            continue
        if version not in versions:
            versions.append(version)
    return versions


def omaha_request_body(ap: str, version: str) -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<request protocol="3.0" updater="Omaha" ismachine="1">'
        '<os platform="win" version="10.0.22631" arch="x64"/>'
        f'<app appid="{CHROME_APP_ID}" version="" ap="{ap}" lang="en">'
        f'<updatecheck targetversionprefix="{version}"/>'
        '</app></request>').encode()


@dataclass(frozen=True)
class Installer:
    version: str
    url: str
    size: int
    sha256: str


def parse_omaha_response(body: bytes) -> Installer:
    root = ElementTree.fromstring(body)
    check = root.find('./app/updatecheck')
    if check is None or check.get('status') != 'ok':
        status = None if check is None else check.get('status')
        if status == 'noupdate':
            raise NotOffered('Omaha does not offer this build')
        raise BuildError(f'Omaha has no update (status {status})')
    codebases = [u.get('codebase', '') for u in check.findall('./urls/url')]
    https = [c for c in codebases if c.startswith('https://dl.google.com/')]
    if not https:
        https = [c for c in codebases if c.startswith('https://')]
    if not https:
        raise BuildError('Omaha returned no HTTPS download URL')
    manifest = check.find('./manifest')
    package = check.find('./manifest/packages/package')
    if manifest is None or package is None:
        raise BuildError('Omaha returned no package')
    return Installer(manifest.get('version', ''), https[0] + package.get('name'),
                     int(package.get('size')), package.get('hash_sha256'))


def find_installer(ap: str, version: str) -> Installer:
    with _request(OMAHA_URL, omaha_request_body(ap, version),
                  {'Content-Type': 'application/xml'}) as response:
        installer = parse_omaha_response(response.read())
    if installer.version != version:
        raise BuildError(f'Omaha offered {installer.version} instead of '
                         f'{version}')
    return installer


def download(url: str, path: Path, expected_sha256: str | None = None,
             expected_size: int | None = None) -> None:
    digest = hashlib.sha256()
    size = 0
    with _request(url) as response, path.open('wb') as out:
        while chunk := response.read(COPY_CHUNK):
            out.write(chunk)
            digest.update(chunk)
            size += len(chunk)
    if expected_size is not None and size != expected_size:
        raise BuildError(f'{url}: got {size} bytes, expected {expected_size}')
    if expected_sha256 and digest.hexdigest() != expected_sha256.lower():
        raise BuildError(f'{url}: SHA-256 mismatch')


def copy_gunzip(source: BinaryIO, out: BinaryIO) -> None:
    decompressor = zlib.decompressobj(16 + zlib.MAX_WBITS)
    while chunk := source.read(COPY_CHUNK):
        out.write(decompressor.decompress(chunk))
    out.write(decompressor.flush())
    if not decompressor.eof:
        raise BuildError('Truncated gzip stream')


def download_from_symbol_server(url: str, path: Path) -> None:
    # Files are stored gzip-encoded. Asking for gzip transfers about a
    # fifth to a half of the bytes; without it, the server decompresses on
    # the fly.
    with _request(url, headers={'Accept-Encoding': 'gzip'}) as response, \
            path.open('wb') as out:
        if response.headers.get('Content-Encoding', '').lower() == 'gzip':
            copy_gunzip(response, out)
        else:
            shutil.copyfileobj(response, out, COPY_CHUNK)


def read_gunzip_head(source: BinaryIO, size: int) -> bytes:
    """The first `size` bytes of a gzip stream, reading no more of the
    source than it takes."""
    decompressor = zlib.decompressobj(16 + zlib.MAX_WBITS)
    head = b''
    while len(head) < size and (chunk := source.read(HEAD_CHUNK)):
        head += decompressor.decompress(chunk, size - len(head))
    return head


def download_pdb(pdb_id: str, path: Path) -> None:
    download_from_symbol_server(
        f'{SYMBOL_SERVER}/chrome.dll.pdb/{pdb_id}/chrome.dll.pdb', path)


def download_binary(key: str, path: Path) -> None:
    download_from_symbol_server(
        f'{SYMBOL_SERVER}/chrome.dll/{key}/chrome.dll', path)


def binary_header(key: str) -> bytes:
    """The PE headers of a chrome.dll on the symbol server. Only the start of
    the file is read; the connection is closed before the rest comes."""
    url = f'{SYMBOL_SERVER}/chrome.dll/{key}/chrome.dll'
    with _request(url, headers={'Accept-Encoding': 'gzip'}) as response:
        if response.headers.get('Content-Encoding', '').lower() == 'gzip':
            return read_gunzip_head(response, PE_HEADER_SIZE)
        return response.read(PE_HEADER_SIZE)


# Builds that Omaha doesn't hand out
#
# The symbol server also keeps the chrome.dll of every official build, under
# `chrome.dll/<PE timestamp, 8 hex digits><SizeOfImage, hex>/`. Official
# builds set the PE timestamp to the commit time of the version's tag plus
# the patch number in seconds (158.0.8127.107: tag committed 23:13:45, PE
# timestamp 23:15:32), and the x86, arm64 and x64 builds share it.


def tag_commit_time(version: str) -> int:
    try:
        with _request(GITILES_TAG_URL.format(version=version)) as response:
            return parse_tag_commit_time(response.read())
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise NotOffered(f'Chromium has no tag {version}') from e
        raise


def parse_tag_commit_time(body: bytes) -> int:
    text = body.decode('utf-8')
    if text.startswith(")]}'"):
        text = text[4:]
    when = json.loads(text)['committer']['time']
    for pattern in ('%a %b %d %H:%M:%S %Y %z', '%a %b %d %H:%M:%S %Y'):
        try:
            parsed = datetime.datetime.strptime(when, pattern)
        except ValueError:
            continue
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=datetime.timezone.utc)
        return int(parsed.timestamp())
    raise BuildError(f'Unknown commit time format: {when!r}')


def binary_timestamp(version: str, commit_time: int) -> int:
    return commit_time + int(version.split('.')[3])


def symbol_server_binaries(timestamp: int) -> list[tuple[str, int]]:
    url = SYMBOL_SERVER_LIST_URL.format(timestamp=timestamp)
    with _request(url) as response:
        return parse_binary_list(json.load(response), timestamp)


def parse_binary_list(data: dict, timestamp: int) -> list[tuple[str, int]]:
    """The (key, SizeOfImage) of the chrome.dll files with this PE timestamp,
    largest image first: x64 is larger than x86 and arm64."""
    binaries = []
    for item in data.get('items', []):
        match = re.fullmatch(r'chrome\.dll/([0-9A-F]{8})([0-9a-f]{1,8})/'
                             r'chrome\.dll', item.get('name', ''))
        if match and int(match.group(1), 16) == timestamp:
            binaries.append((match.group(1) + match.group(2),
                             int(match.group(2), 16)))
    return sorted(binaries, key=lambda binary: binary[1], reverse=True)


# Cache content


def symbols_sha256(names: Iterable[str]) -> str:
    return hashlib.sha256('\n'.join(names).encode('utf-8')).hexdigest()


@dataclass(frozen=True)
class SymbolRules:
    # Symbols without which the mod leaves Chrome alone.
    required: frozenset[str] = frozenset()
    # Symbols that the mod calls or reads but never hooks. Identical code
    # folding (ICF) is harmless for these: the functions folded into one
    # address have the same machine code.
    call_only: frozenset[str] = frozenset()


@dataclass
class Check:
    # Symbol name to RVA; None for a symbol that doesn't exist.
    addresses: dict[str, int | None] = field(default_factory=dict)
    # Problems that make the file unsafe to publish.
    errors: list[str] = field(default_factory=list)
    # Problems that still allow publishing but need a look.
    warnings: list[str] = field(default_factory=list)
    # Facts worth logging that need no action.
    notes: list[str] = field(default_factory=list)


def check_symbols(names: list[str], results: dict, pdb: Pdb,
                  size_of_image: int, rules: SymbolRules) -> Check:
    check = Check()
    for name in names:
        result = results[name]
        if not result.rvas:
            check.addresses[name] = None
            if name in rules.required:
                check.warnings.append(f'Required symbol is missing: {name}')
            continue
        if len(result.rvas) > 1:
            check.errors.append(f'{name} has several addresses: '
                                f'{result.rvas}')
            continue
        rva = result.rvas[0]
        section = pdb.section_at(rva)
        if rva >= size_of_image or section is None or not section.executable:
            check.errors.append(f'{name} at {rva:#x} is not in executable '
                                f'code')
            continue
        if result.aliases[rva]:
            message = (f'{name} at {rva:#x} shares its address with '
                       f'{result.aliases[rva]} (ICF)')
            if name not in rules.call_only:
                check.errors.append(message)
                continue
            check.notes.append(f'{message}; allowed because the mod only '
                               f'calls it')
        check.addresses[name] = rva
    return check


def cache_content(comment1: str, comment2: str,
                  addresses: dict[str, int | None]) -> str:
    """The text Windhawk reads: `1#c1#c2#symbol#decimal RVA...`, where an
    empty RVA means that the symbol doesn't exist."""
    parts = ['1', comment1, comment2]
    for name, rva in addresses.items():
        parts += [name, '' if rva is None else str(rva)]
    for part in parts:
        if CACHE_SEPARATOR in part:
            raise BuildError(f'Separator in cache value: {part}')
    return CACHE_SEPARATOR.join(parts)


def write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(text, encoding='utf-8', newline='')
    os.replace(tmp, path)


def load_index(path: Path) -> dict:
    if path.exists():
        return json.loads(path.read_text(encoding='utf-8'))
    return {'builds': {}}


def record_build(index: dict, version: str, channel: str, pdb_id: str,
                 namespace: str, today: str) -> None:
    build = index['builds'].setdefault(version, {
        'pdbId': pdb_id,
        'channels': [],
        'namespaces': [],
        'added': today,
    })
    if build['pdbId'] != pdb_id:
        raise BuildError(f'{version} was recorded with PDB {build["pdbId"]}, '
                         f'now {pdb_id}')
    for key, value in (('channels', channel), ('namespaces', namespace)):
        if value not in build[key]:
            build[key] = sorted(build[key] + [value])


def save_index(path: Path, index: dict) -> None:
    index['builds'] = dict(
        sorted(index['builds'].items(),
               key=lambda item: [int(p) for p in item[0].split('.')]))
    write_atomic(path, json.dumps(index, indent=2) + '\n')


# Build


@dataclass
class Target:
    channel: str
    version: str


def find_local_pdb(store: Path | None, pdb_id: str) -> Path | None:
    if store is None:
        return None
    path = store / 'chrome.dll.pdb' / pdb_id / 'chrome.dll.pdb'
    return path if path.exists() else None


def dll_from_installer(version: str, ap: str, dll_path: Path, work: Path,
                       log) -> None:
    installer = find_installer(ap, version)
    installer_path = work / f'{version}_installer.exe'
    log(f'{version}: downloading {installer.size} bytes')
    download(installer.url, installer_path, installer.sha256, installer.size)
    try:
        with installer_path.open('rb') as f:
            archive = sevenzip.Archive(f, sevenzip.find_archive(f))
            entry = archive.find(f'Chrome-bin/{version}/chrome.dll')
            with dll_path.open('wb') as dll_out:
                archive.extract(entry, dll_out)
    finally:
        installer_path.unlink()


def dll_from_symbol_server(version: str, dll_path: Path, log) -> None:
    """Finds the x64 chrome.dll of the version among the files that share its
    PE timestamp, and checks it: there is no hash to compare it with."""
    timestamp = binary_timestamp(version, tag_commit_time(version))
    binaries = symbol_server_binaries(timestamp)
    if not binaries:
        raise NotOffered(f'the symbol server has no chrome.dll with PE '
                         f'timestamp {timestamp:08X}')
    for key, size_of_image in binaries:
        # The headers tell the architecture: the x86 and arm64 images, about
        # 130 MB each, are passed over without downloading them.
        header = read_pe_header(binary_header(key))
        if header.machine != IMAGE_FILE_MACHINE_AMD64:
            log(f'{version}: {key} is not an x64 image')
            continue
        if (header.timestamp != timestamp or
                header.size_of_image != size_of_image):
            raise BuildError(f'chrome.dll {key} has PE timestamp '
                             f'{header.timestamp:08X} and SizeOfImage '
                             f'{header.size_of_image:x}')
        log(f'{version}: downloading chrome.dll {key} from the symbol server')
        download_binary(key, dll_path)
        with dll_path.open('rb') as f:
            pe = read_pe_info(f)
        if (pe.machine, pe.timestamp, pe.size_of_image) != (
                header.machine, header.timestamp, header.size_of_image):
            dll_path.unlink(missing_ok=True)
            raise BuildError(f'chrome.dll {key} changed while downloading')
        if pe.file_version != version:
            raise BuildError(f'chrome.dll {key} is version '
                             f'{pe.file_version}, expected {version}')
        return
    dll_path.unlink(missing_ok=True)
    # The architectures are uploaded one by one, hours apart: arm64 can be
    # there while x64 is not yet (159.0.8154.107).
    raise NotOffered(f'the symbol server has no x64 chrome.dll with PE '
                     f'timestamp {timestamp:08X} yet')


def build_one(target: Target, ap: str, names: list[str], namespace: str,
              rules: SymbolRules, out: Path, index: dict, work: Path,
              symbol_store: Path | None, comment2: str, log) -> bool:
    """Returns False if the build has a problem."""
    if already_done(target, namespace, out, index, log):
        return True
    dll_path = work / f'{target.version}_chrome.dll'
    log(f'{target.channel} {target.version}: looking up the installer')
    try:
        dll_from_installer(target.version, ap, dll_path, work, log)
    except NotOffered as e:
        log(f'{target.version}: {e}; looking on the symbol server')
        dll_from_symbol_server(target.version, dll_path, log)
    return build_from_dll(target, 'chrome', dll_path, download_pdb, names,
                          namespace, rules, out, index, work, symbol_store,
                          comment2, log)


def build_helium(target: Target, config: helium.HeliumConfig, token: str,
                 release: helium.HeliumRelease | None, names: list[str],
                 namespace: str, rules: SymbolRules, out: Path, index: dict,
                 work: Path, symbol_store: Path | None, comment2: str,
                 log) -> bool:
    """Builds a Helium release: chrome.dll from the release's zip, the PDB
    from the symbols artifact of the run that built it."""
    if already_done(target, namespace, out, index, log):
        return True
    if release is None:
        release = helium.release(config, token, target.version)
    dll_path = work / f'helium-{target.version}_chrome.dll'
    log(f'helium {target.version}: downloading chrome.dll')
    helium.download_dll(config, release, dll_path)
    with dll_path.open('rb') as f:
        pe = read_pe_info(f)
    # Helium stamps its own version on chrome.dll.
    if pe.machine != IMAGE_FILE_MACHINE_AMD64 or \
            pe.file_version != target.version:
        dll_path.unlink()
        raise BuildError(f'Helium {target.version}: chrome.dll is not the x64 '
                         f'build of this version ({pe.file_version})')

    def fetch_pdb(pdb_id: str, path: Path) -> None:
        log(f'helium {target.version}: from run {release.run_id}')
        helium.download_pdb(config, token, release, path)

    return build_from_dll(target, 'helium', dll_path, fetch_pdb, names,
                          namespace, rules, out, index, work, symbol_store,
                          comment2, log)


def already_done(target: Target, namespace: str, out: Path, index: dict,
                 log) -> bool:
    known = index['builds'].get(target.version)
    if known and (out / namespace / f'pdb_{known["pdbId"]}.txt').exists():
        log(f'{target.channel} {target.version}: already done')
        record_build(index, target.version, target.channel, known['pdbId'],
                     namespace, known['added'])
        return True
    return False


def build_from_dll(target: Target, product: str, dll_path: Path, fetch_pdb,
                   names: list[str], namespace: str, rules: SymbolRules,
                   out: Path, index: dict, work: Path,
                   symbol_store: Path | None, comment2: str, log) -> bool:
    """Writes the cache file for a downloaded chrome.dll, which is removed.
    `fetch_pdb(pdb_id, path)` downloads the PDB unless the symbol store has
    it. Returns False if the build has a problem."""
    with dll_path.open('rb') as f:
        pe = read_pe_info(f)
    dll_path.unlink()
    log(f'{target.version}: PDB {pe.pdb_id}')

    cache_path = out / namespace / f'pdb_{pe.pdb_id}.txt'
    today = datetime.date.today().isoformat()
    if cache_path.exists():
        log(f'{target.version}: same build as an existing file')
        record_build(index, target.version, target.channel, pe.pdb_id,
                     namespace, today)
        return True

    pdb_path = find_local_pdb(symbol_store, pe.pdb_id)
    downloaded = pdb_path is None
    if downloaded:
        pdb_path = work / f'{pe.pdb_id}.pdb'
        log(f'{target.version}: downloading the PDB')
        fetch_pdb(pe.pdb_id, pdb_path)

    try:
        with pdb_path.open('rb') as f:
            pdb = Pdb(f)
            if pdb.pdb_id != pe.pdb_id:
                raise BuildError(f'PDB is {pdb.pdb_id}, expected {pe.pdb_id}')
            results = find_publics(pdb, names)
            check = check_symbols(names, results, pdb, pe.size_of_image,
                                  rules)
    finally:
        if downloaded:
            pdb_path.unlink(missing_ok=True)

    for note in check.notes:
        log(f'{target.version}: note: {note}')
    for warning in check.warnings:
        log(f'{target.version}: warning: {warning}')
    for error in check.errors:
        log(f'{target.version}: error: {error}')
    if check.errors:
        return False

    write_atomic(cache_path,
                 cache_content(f'{product}-{target.version}', comment2,
                               check.addresses))
    record_build(index, target.version, target.channel, pe.pdb_id, namespace,
                 today)
    log(f'{target.version}: wrote {cache_path.relative_to(out)}')
    return not check.warnings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--mod', type=Path, required=True)
    parser.add_argument('--namespace', required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--channel', action='append',
                        help='channels to look at (default: all configured)')
    parser.add_argument('--version', help='build only this version')
    parser.add_argument('--symbol-store', type=Path,
                        help='a symbol store to look in before downloading')
    parser.add_argument('--work', type=Path, help='directory for downloads')
    args = parser.parse_args(argv)

    def log(message: str) -> None:
        print(message, flush=True)

    config = json.loads(CONFIG_PATH.read_text(encoding='utf-8'))
    namespace_config = config['namespaces'].get(args.namespace)
    if namespace_config is None:
        log(f'Unknown namespace {args.namespace}')
        return 1
    names = symbols_from_mod_source(args.mod.read_text(encoding='utf-8'))
    if symbols_sha256(names) != namespace_config['symbolsSha256']:
        log(f'The symbol list of {args.mod} is not the one of namespace '
            f'{args.namespace}; add a new namespace to {CONFIG_PATH.name}')
        return 1
    required = namespace_config['required']
    missing_required = [n for n in required if n not in names]
    if missing_required:
        log(f'Required symbols are not in the mod: {missing_required}')
        return 1
    call_only = namespace_config.get('callOnly', [])
    unknown_call_only = [n for n in call_only if n not in names]
    if unknown_call_only:
        log(f'Call-only symbols are not in the mod: {unknown_call_only}')
        return 1
    rules = SymbolRules(frozenset(required), frozenset(call_only))

    helium_config = None
    if namespace_config.get('helium'):
        helium_config = helium.HeliumConfig.from_json(config['helium'])
    available = list(config['channels'])
    if helium_config:
        available.append(HELIUM_CHANNEL)
    channels = args.channel or available
    unknown = [c for c in channels if c not in available]
    if unknown:
        log(f'Unknown channels: {unknown}')
        return 1
    token = os.environ.get('GITHUB_TOKEN', '')
    if HELIUM_CHANNEL in channels and not token:
        log('Helium builds need a GitHub token in GITHUB_TOKEN')
        return 1

    ok = True
    # Helium releases by version; None for one that is looked up by version.
    helium_releases: dict[str, helium.HeliumRelease | None] = {}
    if args.version:
        if not VERSION_PATTERN.fullmatch(args.version):
            log(f'Not a Chrome version: {args.version}')
            return 1
        if len(channels) != 1:
            log('--version needs exactly one --channel')
            return 1
        targets = [Target(channels[0], args.version)]
        helium_releases[args.version] = None
    else:
        targets = [Target(c, v) for c in channels if c != HELIUM_CHANNEL
                   for v in serving_versions(c)]
        if HELIUM_CHANNEL in channels:
            since = (datetime.datetime.now(datetime.timezone.utc) -
                     datetime.timedelta(days=RECENT_DAYS))
            try:
                for release in helium.recent_releases(helium_config, token,
                                                      since):
                    helium_releases[release.version] = release
                    targets.append(Target(HELIUM_CHANNEL, release.version))
            except (helium.HeliumError, OSError, ValueError) as e:
                log(f'helium: could not list releases: {e}')
                ok = False

    commit = os.environ.get('GITHUB_SHA', '')[:7] or 'local'
    index_path = args.out / 'index.json'
    index = load_index(index_path)
    with tempfile.TemporaryDirectory(dir=args.work) as work:
        for target in targets:
            try:
                if target.channel == HELIUM_CHANNEL:
                    ok &= build_helium(target, helium_config, token,
                                       helium_releases[target.version], names,
                                       args.namespace, rules, args.out,
                                       index, Path(work), args.symbol_store,
                                       f'gen-{commit}', log)
                else:
                    ok &= build_one(target, config['channels'][target.channel],
                                    names, args.namespace, rules, args.out,
                                    index, Path(work), args.symbol_store,
                                    f'gen-{commit}', log)
            except (NotOffered, helium.HeliumNotAvailable) as e:
                # Expected for a partial rollout that the symbol server
                # doesn't have yet, or a Helium build whose symbols expired;
                # only an explicit request for the build counts as a failure.
                log(f'{target.channel} {target.version}: skipped: {e}')
                if args.version:
                    ok = False
            except (BuildError, helium.HeliumError, sevenzip.SevenZipError,
                    PdbError, OSError, ElementTree.ParseError, ValueError,
                    zipfile.BadZipFile) as e:
                log(f'{target.channel} {target.version}: failed: {e}')
                ok = False
            save_index(index_path, index)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
