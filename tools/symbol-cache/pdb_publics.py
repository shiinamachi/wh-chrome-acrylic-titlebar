"""Find public symbols in a large PDB without the Windows debugging tools.

Reads only the MSF streams that are needed: the PDB info stream, the DBI
stream, the section header stream and the symbol record stream. Uses the
standard library only, so it runs on any CI runner.

Usage:
    python pdb_publics.py --pdb chrome.dll.pdb [--dll chrome.dll]
        (--mod chrome-acrylic-titlebar.wh.cpp | --symbol NAME ...)

Prints JSON with the PDB identity and, for each symbol, every RVA a public
symbol of that name has, plus every other public symbol at the same RVA
(an identical code folding alias).
"""

from __future__ import annotations

import argparse
import json
import struct
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Iterator

MSF_MAGIC = b'Microsoft C/C++ MSF 7.00\r\n\x1aDS\x00\x00\x00'
NIL_STREAM = 0xFFFFFFFF
NIL_STREAM_INDEX = 0xFFFF

PDB_INFO_STREAM = 1
DBI_STREAM = 3

S_PUB32 = 0x110E

DBI_HEADER_SIZE = 64
# Indices into the DBI optional debug header (an array of stream indices).
DBG_OMAP_FROM_SRC = 4
DBG_SECTION_HDR = 5

IMAGE_SCN_MEM_EXECUTE = 0x20000000


class PdbError(Exception):
    pass


class Msf:
    """A multi-stream file (the container format of a PDB)."""

    def __init__(self, file: BinaryIO):
        self._file = file
        header = file.read(56)
        if len(header) < 56 or header[:32] != MSF_MAGIC:
            raise PdbError('Not an MSF 7.0 file')

        (self.block_size, _free_block_map, self.num_blocks, num_dir_bytes,
         _unknown, block_map_addr) = struct.unpack_from('<6I', header, 32)
        if self.block_size not in (512, 1024, 2048, 4096, 8192, 16384, 32768):
            raise PdbError(f'Unexpected block size {self.block_size}')

        num_dir_blocks = -(-num_dir_bytes // self.block_size)
        if num_dir_blocks * 4 > self.block_size:
            raise PdbError('Stream directory block map spans several blocks')

        dir_block_list = self._read_at(block_map_addr * self.block_size,
                                       num_dir_blocks * 4)
        dir_blocks = struct.unpack(f'<{num_dir_blocks}I', dir_block_list)
        directory = self._read_blocks(dir_blocks, num_dir_bytes)

        (num_streams,) = struct.unpack_from('<I', directory, 0)
        self.stream_sizes = list(
            struct.unpack_from(f'<{num_streams}I', directory, 4))
        pos = 4 + num_streams * 4
        self._stream_blocks: list[tuple[int, ...]] = []
        for size in self.stream_sizes:
            count = 0 if size == NIL_STREAM else -(-size // self.block_size)
            self._stream_blocks.append(
                struct.unpack_from(f'<{count}I', directory, pos))
            pos += count * 4

    def _read_at(self, offset: int, size: int) -> bytes:
        self._file.seek(offset)
        data = self._file.read(size)
        if len(data) != size:
            raise PdbError('Unexpected end of file')
        return data

    def _read_blocks(self, blocks: tuple[int, ...], size: int) -> bytes:
        # Read runs of consecutive blocks with one call each; large streams
        # are mostly laid out contiguously.
        parts = []
        i = 0
        while i < len(blocks):
            j = i + 1
            while j < len(blocks) and blocks[j] == blocks[j - 1] + 1:
                j += 1
            parts.append(self._read_at(blocks[i] * self.block_size,
                                       (j - i) * self.block_size))
            i = j
        return b''.join(parts)[:size]

    def has_stream(self, index: int) -> bool:
        return (index < len(self.stream_sizes)
                and self.stream_sizes[index] != NIL_STREAM)

    def read_stream(self, index: int) -> bytes:
        if not self.has_stream(index):
            raise PdbError(f'Stream {index} does not exist')
        return self._read_blocks(self._stream_blocks[index],
                                 self.stream_sizes[index])


@dataclass(frozen=True)
class Section:
    name: str
    virtual_address: int
    virtual_size: int
    characteristics: int

    @property
    def executable(self) -> bool:
        return bool(self.characteristics & IMAGE_SCN_MEM_EXECUTE)


def format_pdb_id(guid: bytes, age: int) -> str:
    """The symbol server ID: the GUID as 32 uppercase hex digits in the
    textual GUID order, followed by the age in lowercase hex."""
    return uuid.UUID(bytes_le=guid).hex.upper() + f'{age:x}'


def parse_sections(data: bytes) -> list[Section]:
    sections = []
    for pos in range(0, len(data) - 39, 40):
        name, vsize, va, _raw_size, _raw_ptr, _relocs, _lines, _nrelocs, \
            _nlines, characteristics = struct.unpack_from('<8sIIIIIIHHI',
                                                          data, pos)
        sections.append(Section(name.rstrip(b'\x00').decode('latin-1'), va,
                                vsize, characteristics))
    return sections


class Pdb:
    def __init__(self, file: BinaryIO):
        self.msf = Msf(file)

        info = self.msf.read_stream(PDB_INFO_STREAM)
        _version, _signature, self.info_age = struct.unpack_from('<III', info)
        self.guid = info[12:28]

        dbi = self.msf.read_stream(DBI_STREAM)
        if len(dbi) < DBI_HEADER_SIZE:
            raise PdbError('DBI stream is too small')
        (version_signature, ) = struct.unpack_from('<i', dbi, 0)
        if version_signature != -1:
            raise PdbError('Unsupported DBI stream format')
        (self.dbi_age, ) = struct.unpack_from('<I', dbi, 8)
        (self.sym_record_stream, ) = struct.unpack_from('<H', dbi, 20)
        (mod_info, sec_contr, sec_map, file_info, type_server_map, _mfc,
         dbg_header_size, ec) = struct.unpack_from('<iiiiiIii', dbi, 24)
        dbg_header_pos = (DBI_HEADER_SIZE + mod_info + sec_contr + sec_map +
                          file_info + type_server_map + ec)
        if dbg_header_pos + dbg_header_size > len(dbi):
            raise PdbError('DBI optional debug header is out of bounds')
        dbg_streams = struct.unpack_from(f'<{dbg_header_size // 2}H', dbi,
                                         dbg_header_pos)

        def dbg_stream(index: int) -> int:
            if index >= len(dbg_streams):
                return NIL_STREAM_INDEX
            return dbg_streams[index]

        # With OMAP, PDB addresses don't map directly to image RVAs.
        omap = dbg_stream(DBG_OMAP_FROM_SRC)
        if omap != NIL_STREAM_INDEX and self.msf.has_stream(omap):
            raise PdbError('PDBs with OMAP are not supported')

        section_hdr = dbg_stream(DBG_SECTION_HDR)
        if section_hdr == NIL_STREAM_INDEX:
            raise PdbError('No section header stream')
        self.sections = parse_sections(self.msf.read_stream(section_hdr))

        self._records: bytes | None = None

    @property
    def pdb_id(self) -> str:
        return format_pdb_id(self.guid, self.dbi_age)

    def section_at(self, rva: int) -> Section | None:
        for section in self.sections:
            if section.virtual_address <= rva < (section.virtual_address +
                                                 section.virtual_size):
                return section
        return None

    def publics(self) -> Iterator[tuple[bytes, int]]:
        """Yields (decorated name, RVA) for every S_PUB32 record."""
        if self._records is None:
            self._records = self.msf.read_stream(self.sym_record_stream)
        data = self._records
        sections = self.sections
        unpack_header = struct.Struct('<HH').unpack_from
        unpack_pub = struct.Struct('<IH').unpack_from
        end = len(data)
        pos = 0
        while pos + 4 <= end:
            length, kind = unpack_header(data, pos)
            if length < 2:
                raise PdbError(f'Bad symbol record at {pos}')
            if kind == S_PUB32:
                offset, segment = unpack_pub(data, pos + 8)
                name_end = data.index(b'\x00', pos + 14)
                if 1 <= segment <= len(sections):
                    yield (data[pos + 14:name_end],
                           sections[segment - 1].virtual_address + offset)
            pos += 2 + length


@dataclass
class SymbolResult:
    rvas: list[int]
    # For each RVA, the other public symbols at that RVA.
    aliases: dict[int, list[str]]


def find_publics(pdb: Pdb, names: list[str]) -> dict[str, SymbolResult]:
    wanted = {name.encode('utf-8'): name for name in names}
    results = {name: SymbolResult([], {}) for name in names}
    for name, rva in pdb.publics():
        if name in wanted:
            results[wanted[name]].rvas.append(rva)

    by_rva: dict[int, list[str]] = {}
    for result in results.values():
        for rva in result.rvas:
            by_rva.setdefault(rva, [])
    if by_rva:
        for name, rva in pdb.publics():
            others = by_rva.get(rva)
            if others is not None:
                others.append(name.decode('utf-8', 'replace'))

    for name, result in results.items():
        result.rvas.sort()
        result.aliases = {
            rva: sorted(n for n in by_rva[rva] if n != name)
            for rva in result.rvas
        }
    return results


IMAGE_FILE_MACHINE_AMD64 = 0x8664
VS_VERSION_INFO_KEY = 'VS_VERSION_INFO\0'.encode('utf-16-le')
VS_FIXEDFILEINFO_SIGNATURE = struct.pack('<I', 0xFEEF04BD)


@dataclass(frozen=True)
class PeInfo:
    pdb_id: str
    timestamp: int
    size_of_image: int
    machine: int = IMAGE_FILE_MACHINE_AMD64
    # From the VS_VERSION_INFO resource; None if the image has none.
    file_version: str | None = None


@dataclass(frozen=True)
class PeHeader:
    machine: int
    timestamp: int
    size_of_image: int


def read_pe_header(head: bytes) -> PeHeader:
    """Reads the machine, timestamp and SizeOfImage from the first bytes of a
    PE image, 32-bit or 64-bit."""
    if head[:2] != b'MZ' or len(head) < 0x40:
        raise PdbError('Not a PE file')
    (pe, ) = struct.unpack_from('<I', head, 0x3C)
    if head[pe:pe + 4] != b'PE\x00\x00' or len(head) < pe + 24 + 60:
        raise PdbError('Not a PE file')
    machine, _num_sections, timestamp = struct.unpack_from('<HHI', head,
                                                           pe + 4)
    (magic, ) = struct.unpack_from('<H', head, pe + 24)
    if magic not in (0x10B, 0x20B):
        raise PdbError(f'Unknown optional header magic {magic:#x}')
    # SizeOfImage has the same offset in PE32 and PE32+.
    (size_of_image, ) = struct.unpack_from('<I', head, pe + 24 + 56)
    return PeHeader(machine, timestamp, size_of_image)


def read_pe_info(file: BinaryIO) -> PeInfo:
    """Reads the CodeView (RSDS) PDB reference, the machine and the file
    version of a 64-bit PE image."""
    file.seek(0)
    head = file.read(4096)
    if head[:2] != b'MZ':
        raise PdbError('Not a PE file')
    (pe, ) = struct.unpack_from('<I', head, 0x3C)
    if head[pe:pe + 4] != b'PE\x00\x00':
        raise PdbError('Not a PE file')
    machine, num_sections, timestamp = struct.unpack_from('<HHI', head, pe + 4)
    (opt_size, ) = struct.unpack_from('<H', head, pe + 20)
    opt = pe + 24
    (magic, ) = struct.unpack_from('<H', head, opt)
    if magic != 0x20B:
        raise PdbError('Not a PE32+ image')
    (size_of_image, ) = struct.unpack_from('<I', head, opt + 56)
    resource_rva, resource_size = struct.unpack_from('<II', head,
                                                     opt + 112 + 2 * 8)
    debug_rva, debug_size = struct.unpack_from('<II', head, opt + 112 + 6 * 8)
    sections = []
    for i in range(num_sections):
        pos = opt + opt_size + 40 * i
        vsize, va, raw_size, raw_ptr = struct.unpack_from('<IIII', head,
                                                          pos + 8)
        sections.append((va, max(vsize, raw_size), raw_ptr))

    def file_offset(rva: int) -> int:
        for va, size, raw_ptr in sections:
            if va <= rva < va + size:
                return rva - va + raw_ptr
        raise PdbError(f'RVA {rva:#x} is outside the sections')

    file_version = None
    if resource_rva and resource_size:
        file.seek(file_offset(resource_rva))
        file_version = parse_file_version(file.read(resource_size))

    file.seek(file_offset(debug_rva))
    entries = file.read(debug_size)
    for pos in range(0, len(entries) - 27, 28):
        entry_type, data_size, _data_rva, data_ptr = struct.unpack_from(
            '<IIII', entries, pos + 12)
        if entry_type != 2:  # IMAGE_DEBUG_TYPE_CODEVIEW
            continue
        file.seek(data_ptr)
        codeview = file.read(data_size)
        if codeview[:4] != b'RSDS':
            continue
        (age, ) = struct.unpack_from('<I', codeview, 20)
        return PeInfo(format_pdb_id(codeview[4:20], age), timestamp,
                      size_of_image, machine, file_version)
    raise PdbError('No CodeView debug entry')


def parse_file_version(resources: bytes) -> str | None:
    """The file version of the VS_FIXEDFILEINFO that follows the
    VS_VERSION_INFO key in the resource data."""
    key = resources.find(VS_VERSION_INFO_KEY)
    if key < 0:
        return None
    # The fixed info starts at the next 32-bit boundary after the key.
    pos = (key + len(VS_VERSION_INFO_KEY) + 3) & ~3
    if resources[pos:pos + 4] != VS_FIXEDFILEINFO_SIGNATURE:
        return None
    major_minor, build_patch = struct.unpack_from('<II', resources, pos + 8)
    return (f'{major_minor >> 16}.{major_minor & 0xFFFF}.'
            f'{build_patch >> 16}.{build_patch & 0xFFFF}')


def main(argv: list[str] | None = None) -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from mod_symbols import symbols_from_mod_source

    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--pdb', type=Path, required=True)
    parser.add_argument('--dll', type=Path,
                        help='check that the PDB belongs to this image')
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--mod', type=Path, help='mod source to read the '
                       'symbol names from')
    group.add_argument('--symbol', action='append', help='decorated name')
    args = parser.parse_args(argv)

    if args.mod:
        names = symbols_from_mod_source(args.mod.read_text(encoding='utf-8'))
    else:
        names = args.symbol

    with args.pdb.open('rb') as f:
        pdb = Pdb(f)
        output: dict = {
            'pdb': {
                'id': pdb.pdb_id,
                'infoAge': pdb.info_age,
            },
        }
        if args.dll:
            with args.dll.open('rb') as dll_file:
                pe = read_pe_info(dll_file)
            output['dll'] = {
                'pdbId': pe.pdb_id,
                'timestamp': pe.timestamp,
                'sizeOfImage': pe.size_of_image,
                'machine': pe.machine,
                'fileVersion': pe.file_version,
            }
            if pe.pdb_id != pdb.pdb_id:
                print(f'PDB {pdb.pdb_id} does not match the image '
                      f'({pe.pdb_id})', file=sys.stderr)
                return 1

        symbols = {}
        for name, result in find_publics(pdb, names).items():
            symbols[name] = [{
                'rva': rva,
                'section': section.name if section else None,
                'executable': bool(section and section.executable),
                'aliases': result.aliases[rva],
            } for rva in result.rvas for section in [pdb.section_at(rva)]]
        output['symbols'] = symbols

    json.dump(output, sys.stdout, indent=2)
    print()
    return 0


if __name__ == '__main__':
    sys.exit(main())
