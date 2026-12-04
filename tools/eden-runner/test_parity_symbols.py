"""Exercise the release-symbol materializer with real, synthetic AArch64 ELF objects."""
import hashlib
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent / "library/packets/tr-smoke"))
from materialize import diagnostic_symbols


def fixture(directory, symbols):
    # The non-loadable ELF headers, sections and string tables live outside the
    # three initialized segments copied into our synthetic NRO.
    linked = bytearray(0x1200)
    image = bytearray(0x300)
    ident = bytes.fromhex("7f454c46020101").ljust(16, bytes(1))
    struct.pack_into("<16sHHIQQQIHHHHHH", linked, 0, ident, 3, 183, 1, 0, 64,
                     0x900, 0, 64, 56, 3, 64, 5, 1)
    for index, flags in enumerate((5, 4, 6)):
        addr = index * 0x100
        offset = 0x300 + addr
        struct.pack_into("<II6Q", linked, 64 + index * 56, 1, flags, offset,
                         addr, addr, 0x90, 0x110 if index == 2 else 0x90, 16)
        payload = bytes([index + 1]) * 0x90
        linked[offset:offset + len(payload)] = payload
        image[addr:addr + len(payload)] = payload
    image[0x10:0x80] = bytes(0x70)
    image[0x10:0x14] = b"NRO0"
    image[0x40:0x60] = bytes(range(32))
    for i in range(3):
        struct.pack_into("<II", image, 0x20 + 8 * i, i * 0x100, 0x100)

    section_names = b"\0.shstrtab\0.strtab\0.symtab\0.bss\0"
    linked[0x600:0x600 + len(section_names)] = section_names
    strings = bytearray(1)
    for i, (name, value, size) in enumerate(symbols, 1):
        name_at = len(strings)
        strings.extend(name.encode() + bytes(1))
        struct.pack_into("<IBBHQQ", linked, 0x800 + 24 * i, name_at, 1, 0, 4, value, size)
    linked[0x680:0x680 + len(strings)] = strings
    for i, (name, kind, flags, addr, offset, size, link, info, align, entry) in enumerate((
        (b".shstrtab", 3, 0, 0, 0x600, len(section_names), 0, 0, 1, 0),
        (b".strtab", 3, 0, 0, 0x680, len(strings), 0, 0, 1, 0),
        (b".symtab", 2, 0, 0, 0x800, 24 * (len(symbols) + 1), 2, len(symbols) + 1, 8, 24),
        (b".bss", 8, 3, 0x290, 0x590, 0x80, 0, 0, 1, 0)), 1):
        struct.pack_into("<II4QII2Q", linked, 0x900 + i * 64, section_names.index(name),
                         kind, flags, addr, offset, size, link, info, align, entry)
    nro, elf = directory / "fixture.nro", directory / "fixture.so"
    nro.write_bytes(image)
    elf.write_bytes(linked)
    return nro, elf, hashlib.sha256(image).hexdigest()


class NativeSymbols(unittest.TestCase):
    records = [("_RNvNtNtNtCsiao1Gn77ZZC_14training_rooms7runtime8features3btt10PATH_MODAL.0", 0x299, 1),
               ("_RNvNtNtCsiao1Gn77ZZC_14training_rooms7runtime9published12INPUT_OWNERS", 0x2aa, 1)]

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_exact_pair_yields_both_offsets_and_identities(self):
        nro, elf, sha = fixture(self.root, self.records)
        self.assertEqual(diagnostic_symbols(nro, elf, sha), {
            "input_owners_offset": 0x2aa, "path_modal_offset": 0x299,
            "nro_sha256": sha, "elf_sha256": hashlib.sha256(elf.read_bytes()).hexdigest(),
            "plugin_build_id": bytes(range(32)).hex()})

    def test_wrong_release_and_each_mismatched_initialized_segment(self):
        for index in range(3):
            with self.subTest(segment=index):
                nro, elf, sha = fixture(self.root, self.records)
                altered = bytearray(elf.read_bytes())
                altered[0x300 + index * 0x100 + 0x81] ^= 1
                elf.write_bytes(altered)
                with self.assertRaisesRegex(ValueError, f"segment {index}"):
                    diagnostic_symbols(nro, elf, sha)
        with self.assertRaisesRegex(ValueError, "NRO differs"):
            diagnostic_symbols(nro, elf, "0" * 64)

    def test_each_symbol_must_be_unique_one_byte_and_in_bss(self):
        for index, (name, value, _) in enumerate(self.records):
            for replacement in ([], [(name, value, 1)] * 2, [(name, value, 2)], [(name, 0x240, 1)]):
                with self.subTest(symbol=name, replacement=replacement):
                    symbols = self.records[:index] + replacement + self.records[index + 1:]
                    args = fixture(self.root, symbols)
                    with self.assertRaisesRegex(ValueError, "one BSS byte"):
                        diagnostic_symbols(*args)


if __name__ == "__main__":
    unittest.main()
