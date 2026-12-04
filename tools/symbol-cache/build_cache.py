"""Builds Windhawk online symbol cache files for Chrome builds.

For each Chrome build that is being served or was served in the last few
days (or the one given with --version), downloads the official installer,
takes chrome.dll out of it, downloads the matching PDB from Chromium's symbol
server, finds the mod's symbols and writes
`<out>/<namespace>/pdb_<PDB ID>.txt` in the format that Windhawk's engine
reads. Builds whose file already exists are skipped.

Usage:
    python build_cache.py --mod chrome-acrylic-titlebar.wh.cpp \\
        --namespace s1 --out <cache checkout> [--version 158.0.8127.37 \\
        --channel stable] [--symbol-store DIR] [--work DIR] [--keep]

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
import urllib.request
import xml.etree.ElementTree as ElementTree
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO, Iterable

sys.path.insert(0, str(Path(__file__).resolve().parent))

import sevenzip  # noqa: E402
from mod_symbols import symbols_from_mod_source  # noqa: E402
from pdb_publics import Pdb, PdbError, find_publics, read_pe_info  # noqa: E402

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
USER_AGENT = 'wh-chrome-acrylic-titlebar-symbol-cache'

VERSION_PATTERN = re.compile(r'\d{1,5}(\.\d{1,5}){3}')
CACHE_SEPARATOR = '#'
TIMEOUT = 60
COPY_CHUNK = 1 << 20


class BuildError(Exception):
    pass


class NotOffered(BuildError):
    """Omaha doesn't hand out this build. Version History also lists builds
    served only to some update cohorts, which a plain request can't get."""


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


def download_pdb(pdb_id: str, path: Path) -> None:
    # The PDB is stored gzip-encoded. Asking for gzip transfers about a
    # fifth of the bytes; without it, the server decompresses on the fly.
    url = f'{SYMBOL_SERVER}/chrome.dll.pdb/{pdb_id}/chrome.dll.pdb'
    with _request(url, headers={'Accept-Encoding': 'gzip'}) as response, \
            path.open('wb') as out:
        if response.headers.get('Content-Encoding', '').lower() == 'gzip':
            copy_gunzip(response, out)
        else:
            shutil.copyfileobj(response, out, COPY_CHUNK)


# Cache content


def symbols_sha256(names: Iterable[str]) -> str:
    return hashlib.sha256('\n'.join(names).encode('utf-8')).hexdigest()


@dataclass
class Check:
    # Symbol name to RVA; None for a symbol that doesn't exist.
    addresses: dict[str, int | None] = field(default_factory=dict)
    # Problems that make the file unsafe to publish.
    errors: list[str] = field(default_factory=list)
    # Problems that still allow publishing but need a look.
    warnings: list[str] = field(default_factory=list)


def check_symbols(names: list[str], results: dict, pdb: Pdb,
                  size_of_image: int, required: Iterable[str]) -> Check:
    check = Check()
    for name in names:
        result = results[name]
        if not result.rvas:
            check.addresses[name] = None
            if name in required:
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
            check.errors.append(f'{name} at {rva:#x} shares its address '
                                f'with {result.aliases[rva]} (ICF)')
            continue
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


def build_one(target: Target, ap: str, names: list[str], namespace: str,
              required: list[str], out: Path, index: dict, work: Path,
              symbol_store: Path | None, comment2: str, log) -> bool:
    """Returns False if the build has a problem."""
    known = index['builds'].get(target.version)
    if known and (out / namespace / f'pdb_{known["pdbId"]}.txt').exists():
        log(f'{target.channel} {target.version}: already done')
        record_build(index, target.version, target.channel, known['pdbId'],
                     namespace, known['added'])
        return True

    log(f'{target.channel} {target.version}: looking up the installer')
    installer = find_installer(ap, target.version)
    installer_path = work / f'{target.version}_installer.exe'
    log(f'{target.version}: downloading {installer.size} bytes')
    download(installer.url, installer_path, installer.sha256, installer.size)

    dll_path = work / f'{target.version}_chrome.dll'
    with installer_path.open('rb') as f:
        archive = sevenzip.Archive(f, sevenzip.find_archive(f))
        entry = archive.find(f'Chrome-bin/{target.version}/chrome.dll')
        with dll_path.open('wb') as dll_out:
            archive.extract(entry, dll_out)
    installer_path.unlink()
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
        download_pdb(pe.pdb_id, pdb_path)

    try:
        with pdb_path.open('rb') as f:
            pdb = Pdb(f)
            if pdb.pdb_id != pe.pdb_id:
                raise BuildError(f'PDB is {pdb.pdb_id}, expected {pe.pdb_id}')
            results = find_publics(pdb, names)
            check = check_symbols(names, results, pdb, pe.size_of_image,
                                  required)
    finally:
        if downloaded:
            pdb_path.unlink(missing_ok=True)

    for warning in check.warnings:
        log(f'{target.version}: warning: {warning}')
    for error in check.errors:
        log(f'{target.version}: error: {error}')
    if check.errors:
        return False

    write_atomic(cache_path,
                 cache_content(f'chrome-{target.version}', comment2,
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

    channels = args.channel or list(config['channels'])
    unknown = [c for c in channels if c not in config['channels']]
    if unknown:
        log(f'Unknown channels: {unknown}')
        return 1
    if args.version:
        if not VERSION_PATTERN.fullmatch(args.version):
            log(f'Not a Chrome version: {args.version}')
            return 1
        if len(channels) != 1:
            log('--version needs exactly one --channel')
            return 1
        targets = [Target(channels[0], args.version)]
    else:
        targets = [Target(c, v) for c in channels for v in serving_versions(c)]

    commit = os.environ.get('GITHUB_SHA', '')[:7] or 'local'
    index_path = args.out / 'index.json'
    index = load_index(index_path)
    ok = True
    with tempfile.TemporaryDirectory(dir=args.work) as work:
        for target in targets:
            try:
                ok &= build_one(target, config['channels'][target.channel],
                                names, args.namespace, required, args.out,
                                index, Path(work), args.symbol_store,
                                f'gen-{commit}', log)
            except NotOffered as e:
                # Expected for cohort-only builds; only an explicit
                # request for the build counts as a failure.
                log(f'{target.channel} {target.version}: skipped: {e}')
                if args.version:
                    ok = False
            except (BuildError, sevenzip.SevenZipError, PdbError, OSError,
                    ElementTree.ParseError, ValueError) as e:
                log(f'{target.channel} {target.version}: failed: {e}')
                ok = False
            save_index(index_path, index)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
