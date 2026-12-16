"""Tests for pdb_publics.py and mod_symbols.py with small synthetic files.

Run: python -m unittest discover -s tools/symbol-cache
"""

from __future__ import annotations

import contextlib
import io
import json
import struct
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pdb_publics  # noqa: E402
from mod_symbols import symbols_from_mod_source  # noqa: E402
from pdb_publics import (S_PUB32, Pdb, PdbError, find_publics,  # noqa: E402
                         format_pdb_id, read_pe_header, read_pe_info)

REPO = Path(__file__).resolve().parents[2]

BLOCK_SIZE = 512
GUID = uuid.UUID('DE57ACB5-DDEE-FF09-4C4C-44205044422E')
DBI_AGE = 3
S_PROCREF = 0x1125
NIL = 0xFFFF

TEXT = ('.text', 0x1000, 0x5000, 0x60000020)
RDATA = ('.rdata', 0x6000, 0x1000, 0x40000040)


def symbol_record(kind: int, body: bytes) -> bytes:
    record = struct.pack('<H', kind) + body
    record += b'\xf1' * (-(len(record) + 2) % 4)
    return struct.pack('<H', len(record)) + record


def pub32(name: str, segment: int, offset: int) -> bytes:
    return symbol_record(
        S_PUB32,
        struct.pack('<IIH', 0, offset, segment) + name.encode() + b'\x00')


def procref(name: str) -> bytes:
    return symbol_record(S_PROCREF,
                         struct.pack('<IIH', 0, 0, 1) + name.encode() + b'\x00')


def section_headers(sections) -> bytes:
    return b''.join(
        struct.pack('<8sIIIIIIHHI', name.encode(), vsize, va, 0, 0, 0, 0, 0,
                    0, flags) for name, va, vsize, flags in sections)


def dbi_stream(sym_record_stream: int, section_hdr_stream: int,
               omap_stream: int = NIL) -> bytes:
    mod_info = b'M' * 8
    ec = b'E' * 4
    dbg = [NIL] * 11
    dbg[4] = omap_stream
    dbg[5] = section_hdr_stream
    header = struct.pack('<iIIHHHHHHiiiiiIiiHHI', -1, 19990903, DBI_AGE, NIL,
                         0, NIL, 0, sym_record_stream, 0, len(mod_info), 0, 0,
                         0, 0, 0, len(dbg) * 2, len(ec), 0, 0x8664, 0)
    assert len(header) == 64
    return header + mod_info + ec + struct.pack(f'<{len(dbg)}H', *dbg)


def build_msf(streams: list[bytes]) -> bytes:
    """Lays streams out in interleaved, non-contiguous blocks."""
    blocks: dict[int, bytes] = {}
    next_block = 3  # 0: superblock, 1-2: free block maps
    stream_blocks: list[list[int]] = [[] for _ in streams]
    chunks = [[s[i:i + BLOCK_SIZE] for i in range(0, len(s), BLOCK_SIZE)]
              for s in streams]
    # Round-robin allocation so that no stream is contiguous.
    for i in range(max(len(c) for c in chunks)):
        for index, stream_chunks in enumerate(chunks):
            if i < len(stream_chunks):
                blocks[next_block] = stream_chunks[i]
                stream_blocks[index].append(next_block)
                next_block += 1

    directory = struct.pack('<I', len(streams))
    directory += b''.join(struct.pack('<I', len(s)) for s in streams)
    for block_list in stream_blocks:
        directory += b''.join(struct.pack('<I', b) for b in block_list)
    dir_blocks = []
    for i in range(0, len(directory), BLOCK_SIZE):
        blocks[next_block] = directory[i:i + BLOCK_SIZE]
        dir_blocks.append(next_block)
        next_block += 1
    block_map = next_block
    blocks[block_map] = b''.join(struct.pack('<I', b) for b in dir_blocks)
    num_blocks = block_map + 1

    blocks[0] = pdb_publics.MSF_MAGIC + struct.pack(
        '<6I', BLOCK_SIZE, 1, num_blocks, len(directory), 0, block_map)
    return b''.join(
        blocks.get(i, b'').ljust(BLOCK_SIZE, b'\x00')
        for i in range(num_blocks))


def build_pdb(records: bytes, omap: bool = False,
              guid: uuid.UUID = GUID) -> bytes:
    info = struct.pack('<III', 20000404, 0x12345678, 7) + guid.bytes_le
    streams = [
        b'',  # 0: old directory
        info,  # 1: PDB info
        b'',  # 2: TPI
        b'',  # 3: DBI, filled in below
        section_headers([TEXT, RDATA]),  # 4
        records,  # 5
        b'\x00' * 8,  # 6: OMAP
    ]
    streams[3] = dbi_stream(5, 4, 6 if omap else NIL)
    return build_msf(streams)


def filler(count: int) -> bytes:
    return b''.join(
        pub32(f'?filler{i}@@YAXXZ', 1, 0x4000 + i * 16) +
        procref(f'?filler{i}@@YAXXZ') for i in range(count))


SAMPLE_RECORDS = (
    filler(40) +
    procref('?Wanted@@YAXXZ') +  # Not a public symbol: ignored.
    pub32('?Wanted@@YAXXZ', 1, 0x100) +
    filler(40) +
    pub32('?Folded@@YAXXZ', 1, 0x100) +  # Same address as ?Wanted.
    pub32('?Twice@@YAXXZ', 1, 0x200) +
    pub32('?Twice@@YAXXZ', 1, 0x300) +
    pub32('?Data@@3HA', 2, 0x10) +
    filler(40))


def open_pdb(data: bytes) -> Pdb:
    return Pdb(io.BytesIO(data))


class PdbTest(unittest.TestCase):

    def test_identity(self):
        pdb = open_pdb(build_pdb(SAMPLE_RECORDS))
        self.assertEqual(pdb.pdb_id, 'DE57ACB5DDEEFF094C4C44205044422E3')
        self.assertEqual(pdb.info_age, 7)
        self.assertEqual([s.name for s in pdb.sections], ['.text', '.rdata'])

    def test_records_cross_blocks(self):
        self.assertGreater(len(SAMPLE_RECORDS), 4 * BLOCK_SIZE)
        pdb = open_pdb(build_pdb(SAMPLE_RECORDS))
        names = [name for name, _ in pdb.publics()]
        self.assertEqual(len(names), 120 + 5)

    def test_find_publics(self):
        pdb = open_pdb(build_pdb(SAMPLE_RECORDS))
        results = find_publics(pdb, [
            '?Wanted@@YAXXZ', '?Twice@@YAXXZ', '?Data@@3HA', '?Missing@@YAXXZ'
        ])

        wanted = results['?Wanted@@YAXXZ']
        self.assertEqual(wanted.rvas, [0x1100])
        self.assertEqual(wanted.aliases, {0x1100: ['?Folded@@YAXXZ']})

        twice = results['?Twice@@YAXXZ']
        self.assertEqual(twice.rvas, [0x1200, 0x1300])
        self.assertEqual(twice.aliases, {0x1200: [], 0x1300: []})

        self.assertEqual(results['?Data@@3HA'].rvas, [0x6010])
        self.assertEqual(results['?Missing@@YAXXZ'].rvas, [])

    def test_sections(self):
        pdb = open_pdb(build_pdb(SAMPLE_RECORDS))
        self.assertTrue(pdb.section_at(0x1100).executable)
        self.assertFalse(pdb.section_at(0x6010).executable)
        self.assertIsNone(pdb.section_at(0x8000))

    def test_omap_is_rejected(self):
        with self.assertRaisesRegex(PdbError, 'OMAP'):
            open_pdb(build_pdb(SAMPLE_RECORDS, omap=True))

    def test_not_msf(self):
        with self.assertRaises(PdbError):
            open_pdb(b'not a pdb' * 100)


def build_pe(guid: uuid.UUID, age: int, *, machine: int = 0x8664,
             timestamp: int = 0x6AF4D8FF, size_of_image: int = 0x12DC1000,
             version: str | None = None, magic: int = 0x20B) -> bytes:
    pe = 0x80
    opt_size = 240
    sections = pe + 24 + opt_size
    debug_dir_ptr = 0x200
    codeview_ptr = 0x240
    resource_ptr = 0x300
    codeview = b'RSDS' + guid.bytes_le + struct.pack('<I', age) + b'x.pdb\x00'

    data = bytearray(0x400)
    data[0:2] = b'MZ'
    struct.pack_into('<I', data, 0x3C, pe)
    data[pe:pe + 4] = b'PE\x00\x00'
    struct.pack_into('<HHI', data, pe + 4, machine, 1, timestamp)
    struct.pack_into('<H', data, pe + 20, opt_size)
    struct.pack_into('<H', data, pe + 24, magic)
    struct.pack_into('<I', data, pe + 24 + 56, size_of_image)
    # Debug data directory: RVA 0x1000 maps to file offset 0x200.
    struct.pack_into('<II', data, pe + 24 + 112 + 6 * 8, 0x1000, 2 * 28)
    struct.pack_into('<8sIIII', data, sections, b'.rdata', 0x200, 0x1000,
                     0x200, 0x200)
    # A non-CodeView entry first, then the CodeView entry.
    struct.pack_into('<IIII', data, debug_dir_ptr + 12, 16, 0, 0, 0)
    struct.pack_into('<IIII', data, debug_dir_ptr + 28 + 12, 2, len(codeview),
                     0x1040, codeview_ptr)
    data[codeview_ptr:codeview_ptr + len(codeview)] = codeview
    if version is not None:
        # VS_VERSION_INFO: header (length, value length, type), key, padding
        # to 32 bits, then VS_FIXEDFILEINFO.
        parts = [int(p) for p in version.split('.')]
        key = 'VS_VERSION_INFO\0'.encode('utf-16-le')
        info = struct.pack('<HHH', 0, 52, 0) + key
        info += b'\x00' * (-len(info) % 4)
        info += struct.pack('<III', 0xFEEF04BD, 0x10000,
                            parts[0] << 16 | parts[1])
        info += struct.pack('<I', parts[2] << 16 | parts[3])
        struct.pack_into('<II', data, pe + 24 + 112 + 2 * 8, 0x1100,
                         len(info))
        data[resource_ptr:resource_ptr + len(info)] = info
    return bytes(data)


class PeTest(unittest.TestCase):

    def test_read_pe_header(self):
        for machine, magic in ((0x8664, 0x20B), (0xAA64, 0x20B),
                               (0x14C, 0x10B)):
            header = read_pe_header(build_pe(
                GUID, 1, machine=machine, magic=magic, timestamp=0x6B207799,
                size_of_image=0x11E14000)[:4096])
            self.assertEqual((header.machine, header.timestamp,
                              header.size_of_image),
                             (machine, 0x6B207799, 0x11E14000))
        with self.assertRaises(PdbError):
            read_pe_header(b'MZ' + b'\x00' * 100)
        with self.assertRaises(PdbError):
            read_pe_header(build_pe(GUID, 1, magic=0x107))
        with self.assertRaises(PdbError):
            read_pe_header(build_pe(GUID, 1)[:0x90])

    def test_read_pe_info(self):
        info = read_pe_info(io.BytesIO(build_pe(GUID, 1)))
        self.assertEqual(info.pdb_id, 'DE57ACB5DDEEFF094C4C44205044422E1')
        self.assertEqual(info.timestamp, 0x6AF4D8FF)
        self.assertEqual(info.size_of_image, 0x12DC1000)
        self.assertEqual(info.machine, 0x8664)
        self.assertIsNone(info.file_version)

    def test_read_pe_file_version(self):
        info = read_pe_info(io.BytesIO(
            build_pe(GUID, 1, machine=0xAA64, version='158.0.8127.107')))
        self.assertEqual(info.machine, 0xAA64)
        self.assertEqual(info.file_version, '158.0.8127.107')

    def test_format_pdb_id_age_is_hex(self):
        self.assertEqual(format_pdb_id(GUID.bytes_le, 26),
                         'DE57ACB5DDEEFF094C4C44205044422E1a')


class CliTest(unittest.TestCase):

    def run_cli(self, *args: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(io.StringIO()):
            code = pdb_publics.main(list(args))
        return code, out.getvalue()

    def test_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdb_path = Path(tmp, 'x.pdb')
            pdb_path.write_bytes(build_pdb(SAMPLE_RECORDS))
            dll_path = Path(tmp, 'x.dll')
            dll_path.write_bytes(build_pe(GUID, DBI_AGE))

            code, out = self.run_cli('--pdb', str(pdb_path), '--dll',
                                     str(dll_path), '--symbol',
                                     '?Wanted@@YAXXZ', '--symbol',
                                     '?Data@@3HA')
            self.assertEqual(code, 0)
            result = json.loads(out)
            self.assertEqual(result['pdb']['id'],
                             'DE57ACB5DDEEFF094C4C44205044422E3')
            self.assertEqual(result['symbols']['?Wanted@@YAXXZ'], [{
                'rva': 0x1100,
                'section': '.text',
                'executable': True,
                'aliases': ['?Folded@@YAXXZ'],
            }])
            self.assertFalse(result['symbols']['?Data@@3HA'][0]['executable'])

            dll_path.write_bytes(build_pe(GUID, 1))
            code, _ = self.run_cli('--pdb', str(pdb_path), '--dll',
                                   str(dll_path), '--symbol', '?Wanted@@YAXXZ')
            self.assertEqual(code, 1)


class ModSymbolsTest(unittest.TestCase):

    def test_reads_table(self):
        source = '''
    WindhawkUtils::SYMBOL_HOOK chromeDllHooks[] = {
        // A comment {L"?NotInATable"}
        {{L"?A@@YAXXZ"},
         &address[kA], nullptr, true},
        {{L"?B@@YAXXZ"}, &address[kB], nullptr, true},
    };
    WindhawkUtils::SYMBOL_HOOK otherHooks[] = {
        {{L"?C@@YAXXZ"}, &c, nullptr, true},
    };
'''
        self.assertEqual(symbols_from_mod_source(source),
                         ['?A@@YAXXZ', '?B@@YAXXZ'])

    def test_mod_file(self):
        source = (REPO / 'chrome-acrylic-titlebar.wh.cpp').read_text(
            encoding='utf-8')
        names = symbols_from_mod_source(source)
        self.assertEqual(len(names), 21)
        self.assertIn('?HWNDForView@views@@YAPEAUHWND__@@PEBVView@1@@Z', names)


if __name__ == '__main__':
    unittest.main()
