"""Tests for sevenzip.py with archives written by a small 7z writer."""

from __future__ import annotations

import io
import lzma
import struct
import sys
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import sevenzip  # noqa: E402
from sevenzip import Archive, SevenZipError, find_archive  # noqa: E402

LZMA1_PROPS = bytes([93]) + struct.pack('<I', 1 << 16)  # lc=3 lp=0 pb=2
LZMA1_FILTER = {'id': lzma.FILTER_LZMA1, 'dict_size': 1 << 16, 'lc': 3,
                'lp': 0, 'pb': 2}
LZMA2_PROPS = bytes([8])  # 64 KiB dictionary
LZMA2_FILTER = {'id': lzma.FILTER_LZMA2, 'dict_size': 1 << 16}
BCJ2 = b'\x03\x03\x01\x1b'


def number(value: int) -> bytes:
    for n in range(8):
        if value < 1 << (7 * (n + 1)):
            first = ((0xFF << (8 - n)) & 0xFF) | (value >> (8 * n))
            low = value & ((1 << (8 * n)) - 1)
            return bytes([first]) + low.to_bytes(n, 'little')
    return b'\xff' + value.to_bytes(8, 'little')


def bits(values: list[bool]) -> bytes:
    out = bytearray((len(values) + 7) // 8)
    for i, value in enumerate(values):
        if value:
            out[i // 8] |= 0x80 >> (i % 8)
    return bytes(out)


def coder(method: bytes, props: bytes = b'') -> bytes:
    flags = len(method) | (0x20 if props else 0)
    out = bytes([flags]) + method
    if props:
        out += number(len(props)) + props
    return out


# Each kind: (coders in 7z order, raw filter chain or None for Copy).
KINDS = {
    'copy': ([coder(b'\x00')], None),
    'lzma': ([coder(sevenzip.CODER_LZMA, LZMA1_PROPS)], [LZMA1_FILTER]),
    'bcj+lzma2': ([coder(sevenzip.CODER_BCJ_X86),
                   coder(sevenzip.CODER_LZMA2, LZMA2_PROPS)],
                  [{'id': lzma.FILTER_X86}, LZMA2_FILTER]),
    'bcj2': ([coder(BCJ2)], None),
}


def pack(kind: str, data: bytes) -> bytes:
    filters = KINDS[kind][1]
    if filters is None:
        return data
    return lzma.compress(data, format=lzma.FORMAT_RAW, filters=filters)


def folder_record(kind: str) -> bytes:
    coders = KINDS[kind][0]
    out = number(len(coders)) + b''.join(coders)
    for i in range(len(coders) - 1):
        out += number(i) + number(i + 1)
    return out


def streams_info(pack_pos: int, packed: list[bytes], kinds: list[str],
                 unpack_sizes: list[int], folder_crcs: list[int] | None,
                 substreams: list[list[bytes]] | None) -> bytes:
    out = bytes([sevenzip.K_PACK_INFO]) + number(pack_pos) + number(
        len(packed))
    out += bytes([sevenzip.K_SIZE]) + b''.join(number(len(p)) for p in packed)
    out += bytes([sevenzip.K_END])

    out += bytes([sevenzip.K_UNPACK_INFO, sevenzip.K_FOLDER]) + number(
        len(kinds)) + b'\x00'
    out += b''.join(folder_record(k) for k in kinds)
    out += bytes([sevenzip.K_CODERS_UNPACK_SIZE])
    for kind, size in zip(kinds, unpack_sizes):
        # Every coder outputs the folder's size in these tests.
        out += number(size) * len(KINDS[kind][0])
    if folder_crcs is not None:
        out += bytes([sevenzip.K_CRC, 1]) + b''.join(
            struct.pack('<I', c) for c in folder_crcs)
    out += bytes([sevenzip.K_END])

    if substreams is not None:
        out += bytes([sevenzip.K_SUBSTREAMS_INFO, sevenzip.K_NUM_UNPACK_STREAM])
        out += b''.join(number(len(files)) for files in substreams)
        out += bytes([sevenzip.K_SIZE])
        for files in substreams:
            out += b''.join(number(len(f)) for f in files[:-1])
        out += bytes([sevenzip.K_CRC, 1])
        out += b''.join(
            struct.pack('<I', zlib.crc32(f)) for files in substreams
            for f in files)
        out += bytes([sevenzip.K_END])
    return out + bytes([sevenzip.K_END])


def build_7z(folders: list[tuple[str, list[tuple[str, bytes]]]],
             directories: list[str] = (), encode_header: bool = True,
             prefix: bytes = b'', corrupt: bool = False) -> bytes:
    """folders: (kind, [(name, data)]). Directories become empty streams."""
    packed = []
    kinds = []
    sizes = []
    substreams = []
    names = []
    for kind, files in folders:
        data = b''.join(d for _, d in files)
        packed.append(pack(kind, data))
        kinds.append(kind)
        sizes.append(len(data))
        substreams.append([d for _, d in files])
        names += [n for n, _ in files]
    names += list(directories)
    empty = [False] * (len(names) - len(directories)) + [True] * len(
        directories)

    header = bytes([sevenzip.K_HEADER, sevenzip.K_MAIN_STREAMS_INFO])
    header += streams_info(0, packed, kinds, sizes, None, substreams)
    header += bytes([sevenzip.K_FILES_INFO]) + number(len(names))
    empty_bits = bits(empty)
    header += bytes([sevenzip.K_EMPTY_STREAM]) + number(
        len(empty_bits)) + empty_bits
    name_data = b'\x00' + b''.join(
        n.encode('utf-16-le') + b'\x00\x00' for n in names)
    header += bytes([sevenzip.K_NAME]) + number(len(name_data)) + name_data
    header += bytes([sevenzip.K_END, sevenzip.K_END])

    body = b''.join(packed)
    if corrupt:
        body = bytes([body[0] ^ 0xFF]) + body[1:]
    if encode_header:
        packed_header = pack('lzma', header)
        next_header = bytes([sevenzip.K_ENCODED_HEADER]) + streams_info(
            len(body), [packed_header], ['lzma'], [len(header)],
            [zlib.crc32(header)], None)
        body += packed_header
    else:
        next_header = header

    tail = struct.pack('<QQI', len(body), len(next_header),
                       zlib.crc32(next_header))
    start = sevenzip.SIGNATURE + b'\x00\x04' + struct.pack(
        '<I', zlib.crc32(tail)) + tail
    return prefix + start + body + next_header


def extract(archive: Archive, name: str) -> bytes:
    out = io.BytesIO()
    archive.extract(archive.find(name), out)
    return out.getvalue()


# x86-looking data so that the BCJ filter has calls to convert.
CODE = bytes(range(256)) * 50 + b'\xe8\x10\x20\x30\x00' * 500


class SevenZipTest(unittest.TestCase):

    def test_number(self):
        for value in (0, 1, 0x7F, 0x80, 0x3FFF, 0x4000, 0x1F798C7E, 1 << 40,
                      (1 << 64) - 1):
            reader = sevenzip._Reader(number(value))
            self.assertEqual(reader.number(), value)
            self.assertEqual(reader.pos, len(number(value)))

    def test_extract_from_every_kind(self):
        data = build_7z(
            [('copy', [('dir/a.txt', b'hello'), ('dir/b.bin', b'x' * 3000)]),
             ('lzma', [('c.txt', b'compressed ' * 100)]),
             ('bcj+lzma2', [('d.dll', CODE)])],
            directories=['dir'], prefix=b'MZ' + b'\x00' * 1000)
        f = io.BytesIO(data)
        archive = Archive(f, find_archive(f))
        self.assertEqual(extract(archive, 'dir/a.txt'), b'hello')
        self.assertEqual(extract(archive, 'dir/b.bin'), b'x' * 3000)
        self.assertEqual(extract(archive, 'c.txt'), b'compressed ' * 100)
        self.assertEqual(extract(archive, 'd.dll'), CODE)
        self.assertFalse(archive.find('dir').has_stream)

    def test_plain_header(self):
        data = build_7z([('copy', [('a', b'1'), ('b', b'22')])],
                        encode_header=False)
        archive = Archive(io.BytesIO(data))
        self.assertEqual(extract(archive, 'b'), b'22')

    def test_large_file_spans_chunks(self):
        big = bytes(range(256)) * (sevenzip.CHUNK_SIZE // 256 + 100)
        data = build_7z([('copy', [('small', b'abc'), ('big', big),
                                   ('after', b'z')])])
        archive = Archive(io.BytesIO(data))
        self.assertEqual(extract(archive, 'big'), big)
        self.assertEqual(extract(archive, 'after'), b'z')

    def test_crc_mismatch(self):
        data = build_7z([('copy', [('a', b'hello')])], corrupt=True)
        archive = Archive(io.BytesIO(data))
        with self.assertRaisesRegex(SevenZipError, 'CRC'):
            extract(archive, 'a')

    def test_unsupported_coder(self):
        data = build_7z([('bcj2', [('a', b'hello')])])
        archive = Archive(io.BytesIO(data))
        with self.assertRaisesRegex(SevenZipError, 'Unsupported coder'):
            extract(archive, 'a')

    def test_missing_file(self):
        archive = Archive(io.BytesIO(build_7z([('copy', [('a', b'1')])])))
        with self.assertRaises(SevenZipError):
            archive.find('b')

    def test_no_archive(self):
        with self.assertRaises(SevenZipError):
            find_archive(io.BytesIO(b'MZ' * 100))


if __name__ == '__main__':
    unittest.main()
