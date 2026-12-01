"""Extracts a file from a 7z archive with the standard library only.

Supports what Chrome's installer archive needs: a header that may be LZMA
encoded, and folders made of Copy, LZMA, LZMA2 and x86 BCJ coders. Other
coders (BCJ2, for example) raise SevenZipError.

The archive may start at an offset inside a bigger file, which is the case
for the 7z data embedded in Chrome's installer executable.
"""

from __future__ import annotations

import lzma
import struct
import zlib
from dataclasses import dataclass, field
from typing import BinaryIO

SIGNATURE = b'7z\xbc\xaf\x27\x1c'

K_END = 0x00
K_HEADER = 0x01
K_ARCHIVE_PROPERTIES = 0x02
K_ADDITIONAL_STREAMS_INFO = 0x03
K_MAIN_STREAMS_INFO = 0x04
K_FILES_INFO = 0x05
K_PACK_INFO = 0x06
K_UNPACK_INFO = 0x07
K_SUBSTREAMS_INFO = 0x08
K_SIZE = 0x09
K_CRC = 0x0A
K_FOLDER = 0x0B
K_CODERS_UNPACK_SIZE = 0x0C
K_NUM_UNPACK_STREAM = 0x0D
K_EMPTY_STREAM = 0x0E
K_EMPTY_FILE = 0x0F
K_NAME = 0x11
K_DUMMY = 0x19
K_ENCODED_HEADER = 0x17

CODER_COPY = b'\x00'
CODER_LZMA2 = b'\x21'
CODER_LZMA = b'\x03\x01\x01'
CODER_BCJ_X86 = b'\x03\x03\x01\x03'

CHUNK_SIZE = 1 << 20


class SevenZipError(Exception):
    pass


class _Reader:

    def __init__(self, data: bytes):
        self.data = data
        self.pos = 0

    def byte(self) -> int:
        if self.pos >= len(self.data):
            raise SevenZipError('Truncated header')
        value = self.data[self.pos]
        self.pos += 1
        return value

    def bytes(self, size: int) -> bytes:
        if self.pos + size > len(self.data):
            raise SevenZipError('Truncated header')
        value = self.data[self.pos:self.pos + size]
        self.pos += size
        return value

    def number(self) -> int:
        """The 7z variable-length integer."""
        first = self.byte()
        mask = 0x80
        value = 0
        for i in range(8):
            if not first & mask:
                high = first & (mask - 1)
                return value | (high << (8 * i))
            value |= self.byte() << (8 * i)
            mask >>= 1
        return value

    def uint32(self) -> int:
        return struct.unpack('<I', self.bytes(4))[0]

    def bits(self, count: int) -> list[bool]:
        result = []
        mask = 0
        current = 0
        for _ in range(count):
            if mask == 0:
                current = self.byte()
                mask = 0x80
            result.append(bool(current & mask))
            mask >>= 1
        return result

    def defined_bits(self, count: int) -> list[bool]:
        all_defined = self.byte()
        return [True] * count if all_defined else self.bits(count)

    def digests(self, count: int) -> list[int | None]:
        defined = self.defined_bits(count)
        return [self.uint32() if d else None for d in defined]


@dataclass
class Coder:
    method: bytes
    num_in: int
    num_out: int
    properties: bytes


@dataclass
class Folder:
    coders: list[Coder]
    bind_pairs: list[tuple[int, int]]
    packed_streams: list[int]
    unpack_sizes: list[int] = field(default_factory=list)
    crc: int | None = None
    # Index of the folder's first pack stream in the archive.
    first_pack_stream: int = 0

    @property
    def unpack_size(self) -> int:
        # The final output is the one no bind pair consumes.
        bound = {out_index for _, out_index in self.bind_pairs}
        for i, size in enumerate(self.unpack_sizes):
            if i not in bound:
                return size
        raise SevenZipError('Folder has no main output')


@dataclass
class StreamsInfo:
    pack_pos: int = 0
    pack_sizes: list[int] = field(default_factory=list)
    folders: list[Folder] = field(default_factory=list)
    # For each folder, the sizes and CRCs of its substreams (files).
    substream_sizes: list[list[int]] = field(default_factory=list)
    substream_crcs: list[list[int | None]] = field(default_factory=list)


@dataclass
class Entry:
    name: str
    has_stream: bool
    folder: int = -1
    offset: int = 0  # Offset of the file in the folder's output.
    size: int = 0
    crc: int | None = None


def _lzma1_filter(properties: bytes) -> dict:
    if len(properties) != 5 or properties[0] >= 9 * 5 * 5:
        raise SevenZipError('Bad LZMA properties')
    value = properties[0]
    lc = value % 9
    lp = (value // 9) % 5
    pb = value // 45
    (dict_size, ) = struct.unpack_from('<I', properties, 1)
    return {
        'id': lzma.FILTER_LZMA1,
        'lc': lc,
        'lp': lp,
        'pb': pb,
        'dict_size': max(dict_size, 4096),
    }


def _lzma2_filter(properties: bytes) -> dict:
    if len(properties) != 1 or properties[0] > 40:
        raise SevenZipError('Bad LZMA2 properties')
    code = properties[0]
    dict_size = (0xFFFFFFFF if code == 40 else
                 (2 | (code & 1)) << (code // 2 + 11))
    return {'id': lzma.FILTER_LZMA2, 'dict_size': dict_size}


def _read_folder(r: _Reader) -> Folder:
    coders = []
    for _ in range(r.number()):
        flags = r.byte()
        method = r.bytes(flags & 0x0F)
        num_in = num_out = 1
        if flags & 0x10:
            num_in = r.number()
            num_out = r.number()
        properties = r.bytes(r.number()) if flags & 0x20 else b''
        if flags & 0x80:
            raise SevenZipError('Alternative coder methods are not supported')
        coders.append(Coder(method, num_in, num_out, properties))
    total_in = sum(c.num_in for c in coders)
    total_out = sum(c.num_out for c in coders)
    bind_pairs = [(r.number(), r.number()) for _ in range(total_out - 1)]
    num_packed = total_in - len(bind_pairs)
    if num_packed == 1:
        bound_in = {in_index for in_index, _ in bind_pairs}
        packed = [i for i in range(total_in) if i not in bound_in]
    else:
        packed = [r.number() for _ in range(num_packed)]
    return Folder(coders, bind_pairs, packed)


def _read_streams_info(r: _Reader) -> StreamsInfo:
    info = StreamsInfo()
    prop = r.byte()
    if prop == K_PACK_INFO:
        info.pack_pos = r.number()
        count = r.number()
        prop = r.byte()
        while prop != K_END:
            if prop == K_SIZE:
                info.pack_sizes = [r.number() for _ in range(count)]
            elif prop == K_CRC:
                r.digests(count)
            else:
                raise SevenZipError(f'Unexpected pack info property {prop}')
            prop = r.byte()
        prop = r.byte()

    if prop == K_UNPACK_INFO:
        if r.byte() != K_FOLDER:
            raise SevenZipError('Expected folders')
        count = r.number()
        if r.byte() != 0:
            raise SevenZipError('External folders are not supported')
        info.folders = [_read_folder(r) for _ in range(count)]
        if r.byte() != K_CODERS_UNPACK_SIZE:
            raise SevenZipError('Expected coder unpack sizes')
        for folder in info.folders:
            total_out = sum(c.num_out for c in folder.coders)
            folder.unpack_sizes = [r.number() for _ in range(total_out)]
        prop = r.byte()
        if prop == K_CRC:
            for folder, crc in zip(info.folders, r.digests(len(info.folders))):
                folder.crc = crc
            prop = r.byte()
        if prop != K_END:
            raise SevenZipError(f'Unexpected unpack info property {prop}')
        prop = r.byte()

    pack_index = 0
    for folder in info.folders:
        folder.first_pack_stream = pack_index
        pack_index += len(folder.packed_streams)

    # Without substream info, each folder holds one stream.
    num_substreams = [1] * len(info.folders)
    info.substream_sizes = [[f.unpack_size] for f in info.folders]
    info.substream_crcs = [[f.crc] for f in info.folders]
    if prop == K_SUBSTREAMS_INFO:
        prop = r.byte()
        if prop == K_NUM_UNPACK_STREAM:
            num_substreams = [r.number() for _ in info.folders]
            prop = r.byte()
        sizes = []
        for folder, count in zip(info.folders, num_substreams):
            if count == 0:
                sizes.append([])
                continue
            folder_sizes = []
            if prop == K_SIZE:
                folder_sizes = [r.number() for _ in range(count - 1)]
            folder_sizes.append(folder.unpack_size - sum(folder_sizes))
            sizes.append(folder_sizes)
        info.substream_sizes = sizes
        if prop == K_SIZE:
            prop = r.byte()

        crcs: list[list[int | None]] = []
        unknown = 0
        for folder, count in zip(info.folders, num_substreams):
            if count == 1 and folder.crc is not None:
                crcs.append([folder.crc])
            else:
                crcs.append([None] * count)
                unknown += count
        while prop != K_END:
            if prop == K_CRC:
                digests = iter(r.digests(unknown))
                for folder_crcs, folder, count in zip(crcs, info.folders,
                                                      num_substreams):
                    if not (count == 1 and folder.crc is not None):
                        for i in range(count):
                            folder_crcs[i] = next(digests)
            else:
                raise SevenZipError(f'Unexpected substream property {prop}')
            prop = r.byte()
        info.substream_crcs = crcs
        prop = r.byte()

    if prop != K_END:
        raise SevenZipError(f'Unexpected streams info property {prop}')
    return info


def _read_names(r: _Reader, count: int) -> list[str]:
    if r.byte() != 0:
        raise SevenZipError('External names are not supported')
    names = []
    for _ in range(count):
        chars = bytearray()
        while True:
            pair = r.bytes(2)
            if pair == b'\x00\x00':
                break
            chars += pair
        names.append(chars.decode('utf-16-le'))
    return names


class Archive:

    def __init__(self, file: BinaryIO, base: int = 0):
        self._file = file
        self._base = base
        file.seek(base)
        start = file.read(32)
        if start[:6] != SIGNATURE:
            raise SevenZipError('No 7z signature')
        next_offset, next_size, next_crc = struct.unpack_from('<QQI', start,
                                                              12)
        file.seek(base + 32 + next_offset)
        header = file.read(next_size)
        if len(header) != next_size or zlib.crc32(header) != next_crc:
            raise SevenZipError('Bad next header')

        r = _Reader(header)
        prop = r.byte()
        while prop == K_ENCODED_HEADER:
            info = _read_streams_info(r)
            if len(info.folders) != 1:
                raise SevenZipError('Unexpected encoded header layout')
            header = self._unpack_folder(info, 0)
            r = _Reader(header)
            prop = r.byte()
        if prop != K_HEADER:
            raise SevenZipError(f'Unexpected header type {prop}')
        self._streams, self.entries = self._read_header(r)

    def _read_header(self, r: _Reader) -> tuple[StreamsInfo, list[Entry]]:
        prop = r.byte()
        if prop == K_ARCHIVE_PROPERTIES:
            raise SevenZipError('Archive properties are not supported')
        if prop == K_ADDITIONAL_STREAMS_INFO:
            raise SevenZipError('Additional streams are not supported')
        streams = StreamsInfo()
        if prop == K_MAIN_STREAMS_INFO:
            streams = _read_streams_info(r)
            prop = r.byte()

        entries: list[Entry] = []
        if prop == K_FILES_INFO:
            count = r.number()
            empty_stream = [False] * count
            names = [''] * count
            prop = r.byte()
            while prop != K_END:
                size = r.number()
                end = r.pos + size
                if prop == K_EMPTY_STREAM:
                    empty_stream = r.bits(count)
                elif prop == K_NAME:
                    names = _read_names(r, count)
                r.pos = end
                prop = r.byte()

            files_with_stream = iter(
                (folder, offset, size, crc)
                for folder, (sizes, crcs) in enumerate(
                    zip(streams.substream_sizes, streams.substream_crcs))
                for offset, size, crc in zip(
                    (sum(sizes[:i]) for i in range(len(sizes))), sizes, crcs))
            for name, empty in zip(names, empty_stream):
                if empty:
                    entries.append(Entry(name, False))
                    continue
                folder, offset, size, crc = next(files_with_stream)
                entries.append(Entry(name, True, folder, offset, size, crc))
            prop = r.byte()

        if prop != K_END:
            raise SevenZipError(f'Unexpected header property {prop}')
        return streams, entries

    def _pack_stream_offset(self, info: StreamsInfo, index: int) -> int:
        return self._base + 32 + info.pack_pos + sum(info.pack_sizes[:index])

    def _decoder(self, folder: Folder):
        """Returns a callable that turns packed chunks into output chunks,
        for the single-input chains this module supports."""
        count = len(folder.coders)
        if (len(folder.packed_streams) != 1 or any(
                c.num_in != 1 or c.num_out != 1 for c in folder.coders) or
                sorted(folder.bind_pairs) != [(i, i + 1)
                                              for i in range(count - 1)]):
            raise SevenZipError('Only simple coder chains are supported')

        # 7z lists coders from the output side: coder i reads coder i+1's
        # output, and the last one reads the packed stream. liblzma takes a
        # raw filter chain in the same order.
        filters = []
        for coder in folder.coders:
            if coder.method == CODER_COPY:
                continue
            if coder.method == CODER_LZMA:
                filters.append(_lzma1_filter(coder.properties))
            elif coder.method == CODER_LZMA2:
                filters.append(_lzma2_filter(coder.properties))
            elif coder.method == CODER_BCJ_X86:
                filters.append({'id': lzma.FILTER_X86})
            else:
                raise SevenZipError(
                    f'Unsupported coder {coder.method.hex()}')
        if not filters:
            return lambda chunk: chunk
        decompressor = lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=filters)
        return decompressor.decompress

    def _iter_folder(self, info: StreamsInfo, index: int):
        folder = info.folders[index]
        offset = self._pack_stream_offset(info, folder.first_pack_stream)
        remaining = info.pack_sizes[folder.first_pack_stream]
        decode = self._decoder(folder)
        produced = 0
        total = folder.unpack_size
        self._file.seek(offset)
        while remaining > 0 and produced < total:
            chunk = self._file.read(min(CHUNK_SIZE, remaining))
            if not chunk:
                raise SevenZipError('Unexpected end of archive')
            remaining -= len(chunk)
            out = decode(chunk)
            out = out[:total - produced]
            produced += len(out)
            yield out
        if produced != total:
            raise SevenZipError('Folder output is shorter than expected')

    def _unpack_folder(self, info: StreamsInfo, index: int) -> bytes:
        data = b''.join(self._iter_folder(info, index))
        crc = info.folders[index].crc
        if crc is not None and zlib.crc32(data) != crc:
            raise SevenZipError('Folder CRC mismatch')
        return data

    def find(self, name: str) -> Entry:
        for entry in self.entries:
            if entry.name == name:
                return entry
        raise SevenZipError(f'{name} is not in the archive')

    def extract(self, entry: Entry, out: BinaryIO) -> None:
        if not entry.has_stream:
            return
        position = 0
        crc = 0
        end = entry.offset + entry.size
        for chunk in self._iter_folder(self._streams, entry.folder):
            chunk_end = position + len(chunk)
            if chunk_end > entry.offset:
                part = chunk[max(0, entry.offset - position):end - position]
                out.write(part)
                crc = zlib.crc32(part, crc)
            position = chunk_end
            if position >= end:
                break
        if entry.crc is not None and crc != entry.crc:
            raise SevenZipError(f'CRC mismatch for {entry.name}')


def find_archive(file: BinaryIO, limit: int = 1 << 20) -> int:
    """Returns the offset of the first 7z signature in the first bytes."""
    file.seek(0)
    head = file.read(limit)
    offset = head.find(SIGNATURE)
    if offset < 0:
        raise SevenZipError('No 7z archive found')
    return offset
