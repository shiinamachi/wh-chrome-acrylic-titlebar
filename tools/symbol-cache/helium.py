"""Finds Helium for Windows builds and their chrome.dll and PDB on GitHub.

Helium (imputnet/helium-windows) ships chrome.exe and chrome.dll under the same
names as Chrome. Each release links the Actions run that built it in its
notes. chrome.dll comes from the release's x64 zip; the PDB comes from that
run's symbols artifact, which GitHub keeps for 4 days. Both are zip files
that are read with HTTP range requests, so only the two members are
downloaded (about 140 MB and 470 MB compressed). Downloading an artifact
needs a GitHub token, even for a public repository.
"""

from __future__ import annotations

import datetime
import io
import json
import re
import shutil
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

USER_AGENT = 'wh-chrome-acrylic-titlebar-symbol-cache'
API = 'https://api.github.com'
TIMEOUT = 60
COPY_CHUNK = 1 << 20
RANGE_BUFFER = 8 << 20
RANGE_ATTEMPTS = 3
VERSION_PATTERN = re.compile(r'\d{1,5}(\.\d{1,5}){3}')


class HeliumError(Exception):
    pass


class HeliumNotAvailable(HeliumError):
    """The build's files can't be downloaded (any more)."""


@dataclass(frozen=True)
class HeliumConfig:
    repo: str
    asset: str            # The x64 zip, with `{version}`.
    symbols_artifact: str
    dll_in_asset: str     # chrome.dll's path in the zip, with `{version}`.
    pdb_in_artifact: str

    @staticmethod
    def from_json(data: dict) -> 'HeliumConfig':
        return HeliumConfig(data['repo'], data['asset'],
                            data['symbolsArtifact'], data['dllInAsset'],
                            data['pdbInArtifact'])


@dataclass(frozen=True)
class HeliumRelease:
    version: str
    run_id: int
    asset_url: str


# Network


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _api(url: str, token: str):
    request = urllib.request.Request(url, headers={
        'User-Agent': USER_AGENT,
        'Accept': 'application/vnd.github+json',
        'Authorization': f'Bearer {token}',
        'X-GitHub-Api-Version': '2022-11-28',
    })
    return urllib.request.urlopen(request, timeout=TIMEOUT)


def _api_json(url: str, token: str):
    with _api(url, token) as response:
        return json.load(response)


def recent_releases(config: HeliumConfig, token: str,
                    since: datetime.datetime) -> list[HeliumRelease]:
    data = _api_json(f'{API}/repos/{config.repo}/releases?per_page=30', token)
    return parse_releases(data, config, since)


def release(config: HeliumConfig, token: str, version: str) -> HeliumRelease:
    try:
        data = _api_json(
            f'{API}/repos/{config.repo}/releases/tags/{version}', token)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise HeliumNotAvailable(f'Helium has no release {version}') from e
        raise
    found = parse_releases([data], config, None)
    if not found:
        raise HeliumError(f'Helium release {version} has no x64 zip or no '
                          f'link to its build run')
    return found[0]


def parse_releases(data: list, config: HeliumConfig,
                   since: datetime.datetime | None) -> list[HeliumRelease]:
    """Published releases (pre-releases too) since `since`, newest first.
    A release without the x64 zip or without a link to its build run raises
    HeliumError: the release format changed and needs a look."""
    run_link = re.compile(
        r'https://github\.com/' + re.escape(config.repo) +
        r'/actions/runs/(\d+)')
    releases = []
    for item in data:
        if item.get('draft'):
            continue
        version = item.get('tag_name', '')
        if not VERSION_PATTERN.fullmatch(version):
            continue
        published = item.get('published_at')
        if since is not None and (
                not published or datetime.datetime.fromisoformat(
                    published.replace('Z', '+00:00')) < since):
            continue
        asset_name = config.asset.format(version=version)
        urls = [a.get('browser_download_url', '')
                for a in item.get('assets', []) if a.get('name') == asset_name]
        runs = set(run_link.findall(item.get('body') or ''))
        if len(urls) != 1 or not urls[0].startswith('https://github.com/'):
            raise HeliumError(f'Helium {version} has no asset {asset_name}')
        if len(runs) != 1:
            raise HeliumError(f'Helium {version} links {len(runs)} build runs')
        releases.append(HeliumRelease(version, int(runs.pop()), urls[0]))
    return releases


def symbols_artifact_url(config: HeliumConfig, token: str,
                         run_id: int) -> str:
    data = _api_json(f'{API}/repos/{config.repo}/actions/runs/{run_id}/'
                     f'artifacts?per_page=100', token)
    return parse_symbols_artifact(data, config.symbols_artifact, run_id)


def parse_symbols_artifact(data: dict, name: str, run_id: int) -> str:
    for artifact in data.get('artifacts', []):
        if artifact.get('name') != name:
            continue
        if artifact.get('expired'):
            raise HeliumNotAvailable(f'the symbols of run {run_id} expired')
        url = artifact.get('archive_download_url', '')
        if not url.startswith(API + '/'):
            raise HeliumError(f'Unexpected artifact URL {url}')
        return url
    raise HeliumNotAvailable(f'run {run_id} has no artifact {name}')


def artifact_blob_url(archive_url: str, token: str) -> str:
    """The short-lived storage URL that the artifact download redirects to.
    The token must not go along to the storage server."""
    opener = urllib.request.build_opener(_NoRedirect)
    request = urllib.request.Request(archive_url, headers={
        'User-Agent': USER_AGENT,
        'Authorization': f'Bearer {token}',
    })
    try:
        with opener.open(request, timeout=TIMEOUT):
            pass
    except urllib.error.HTTPError as e:
        if e.code in (301, 302, 303, 307, 308) and e.headers.get('Location'):
            return e.headers['Location']
        if e.code == 410:
            raise HeliumNotAvailable('the symbols artifact expired') from e
        raise
    raise HeliumError(f'{archive_url} did not redirect')


class RangeFile(io.RawIOBase):
    """A read-only, seekable view of a remote file through Range requests.
    `resolve` returns the (signed, short-lived) URL; it is called again when
    the server refuses an expired one."""

    def __init__(self, resolve: Callable[[], str]):
        super().__init__()
        self.resolve = resolve
        self.url = resolve()
        self.pos = 0
        self.size = -1
        self.size = self._fetch(0, 0)[1]

    def _fetch(self, start: int, end: int) -> tuple[bytes, int]:
        renewed = False
        attempt = 0
        while True:
            request = urllib.request.Request(self.url, headers={
                'User-Agent': USER_AGENT,
                'Range': f'bytes={start}-{end}',
            })
            try:
                with urllib.request.urlopen(request,
                                            timeout=TIMEOUT) as response:
                    match = re.fullmatch(
                        r'bytes (\d+)-(\d+)/(\d+)',
                        response.headers.get('Content-Range', ''))
                    if response.status != 206 or not match or \
                            int(match.group(1)) != start:
                        raise HeliumError('the server ignored a range request')
                    size = int(match.group(3))
                    if self.size >= 0 and size != self.size:
                        raise HeliumError('the file changed size')
                    data = response.read()
                    if len(data) != int(match.group(2)) - start + 1:
                        raise HeliumError('short read')
                    return data, size
            except urllib.error.HTTPError as e:
                if e.code != 403 or renewed:
                    raise
                e.close()
                renewed = True
                self.url = self.resolve()
            except (urllib.error.URLError, TimeoutError, ConnectionError):
                attempt += 1
                if attempt == RANGE_ATTEMPTS:
                    raise

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.pos

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        if whence == io.SEEK_SET:
            self.pos = offset
        elif whence == io.SEEK_CUR:
            self.pos += offset
        else:
            self.pos = self.size + offset
        return self.pos

    def readinto(self, buffer) -> int:
        count = min(len(buffer), self.size - self.pos)
        if count <= 0:
            return 0
        data, _ = self._fetch(self.pos, self.pos + count - 1)
        buffer[:count] = data
        self.pos += count
        return count


def extract_member(archive: io.IOBase, name: str, path: Path) -> None:
    """Copies one zip member to `path`; zipfile checks its CRC-32."""
    with zipfile.ZipFile(archive) as z:
        try:
            info = z.getinfo(name)
        except KeyError:
            raise HeliumError(f'{name} is not in the zip') from None
        with z.open(info) as source, path.open('wb') as out:
            shutil.copyfileobj(source, out, COPY_CHUNK)


def release_asset_url(asset_url: str) -> str:
    """The storage URL that a release download redirects to."""
    request = urllib.request.Request(asset_url, method='HEAD',
                                     headers={'User-Agent': USER_AGENT})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return response.url


def download_dll(config: HeliumConfig, build: HeliumRelease,
                 path: Path) -> None:
    archive = io.BufferedReader(
        RangeFile(lambda: release_asset_url(build.asset_url)), RANGE_BUFFER)
    extract_member(archive, config.dll_in_asset.format(version=build.version),
                   path)


def download_pdb(config: HeliumConfig, token: str, build: HeliumRelease,
                 path: Path) -> None:
    archive_url = symbols_artifact_url(config, token, build.run_id)
    archive = io.BufferedReader(
        RangeFile(lambda: artifact_blob_url(archive_url, token)),
        RANGE_BUFFER)
    extract_member(archive, config.pdb_in_artifact, path)
