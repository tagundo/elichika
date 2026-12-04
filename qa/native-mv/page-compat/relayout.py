#!/usr/bin/env python3
"""Investigate 16 KiB placement of the exact stock GL ARM64 plug-ins."""

from pathlib import Path
import hashlib
import struct


PAGE = 0x4000
ELF = struct.Struct("<16sHHIQQQIHHHHHH")
PH = struct.Struct("<IIQQQQQQ")
SECTION = struct.Struct("<IIQQQQIIQQ")
SYMBOL = struct.Struct("<IBBHQQ")
RELA = struct.Struct("<QQq")
DYNAMIC = struct.Struct("<qQ")
WORD = struct.Struct("<Q")
PT_LOAD = 1
PT_STACK = 0x6474e551
PT_RELRO = 0x6474e552
SHT_NOBITS = 8
SHF_ALLOC = 2
SHF_EXEC = 4
SHN_UNDEF = 0
SHN_ABS = 0xfff1
PAGE_PLANS = {
    "libKLab.NativeInput.Native.so": ("54ef7aeed2611094c2a76cfe7dbea1b612b8e5b121854192d221bb8f5d63a6e4", 0x1000, None),
    "libNativeUtility.so": ("cbd91219de843a407b565dfb8213dd7bdf7ce902ff5f0b8ff3b1cc6dc54d406f", 0x3000, None),
    "libPenguin.so": ("fa7315dea4c02becfff98dbfb53c1a36ccf7c87acaf65ab2f4d41afbc29828ec", 0x3000, None),
    "libSmartBeatNdk.so": ("c14f9a52a76198a1f38058061a0f3705458802f0cae8db7c0d3318cd22c60279", 0x2000, 0x3e000),
    "libTouchSenseSDK.so": ("5f17b3e6b0a540a9ce3acb449228fdc0a3d8c2612fd8a69df40d8fcdeb0acfd7", 0x2000, None),
    "libcri_ware_unity.so": ("0e3b35b061d4e2fe5a8bc23adc8091a6923914fd9425bddf31f19f52eecaf38a", 0x1000, None),
    "libjackpot-core.so": ("102d3e5b63b03a0f2f312a598bb5c3a50af096690c6874f62da4906d34ed350a", 0x2000, None),
}

# Dynamic entries containing virtual addresses. All other entries are owned
# sizes, flags, counts, or offsets into the unchanged dynamic string table.
DYNAMIC_ADDRESSES = {3, 4, 5, 6, 7, 12, 13, 23, 25, 26, 0x6ffffef5, 0x6ffffff0, 0x6ffffffe}
DYNAMIC_VALUES = {0, 1, 2, 8, 9, 10, 11, 14, 16, 20, 24, 27, 28, 30, 0x6ffffff9, 0x6ffffffb, 0x6fffffff}
RELOCATION_CODES = {257, 1025, 1026, 1027}  # ABS64, GLOB_DAT, JUMP_SLOT, RELATIVE
LINKER_ADDRESSES = {
    "_DYNAMIC", "_GLOBAL_OFFSET_TABLE_", "__bss_start", "__bss_start__", "__bss_end__",
    "__end__", "_bss_end__", "_edata", "_end",
}


def aligned(address):
    return (address + PAGE - 1) & -PAGE


def section_records(blob, offset, count):
    return [SECTION.unpack_from(blob, offset + index * SECTION.size) for index in range(count)]


def relayout(source, shift, relro_begin):
    header = list(ELF.unpack_from(source))
    ident, kind, machine, _, entry, phoff, shoff, _, ehsize, phsize, phnum, shsize, shnum, names_index = header
    assert ident.startswith(b"\x7fELF\x02\x01\x01") and kind == 3 and machine == 183
    assert ehsize == ELF.size and phsize == PH.size and shsize == SECTION.size and phoff == ehsize
    programs = [PH.unpack_from(source, phoff + index * PH.size) for index in range(phnum)]
    loads = [record for record in programs if record[0] == PT_LOAD]
    text, writable = loads
    assert text[1:5] == (5, 0, 0, 0) and text[5] == text[6]
    assert writable[1] == 6 and writable[5] <= writable[6] and writable[3] == writable[4]
    relro, = [record for record in programs if record[0] == PT_RELRO]
    assert relro[2:5] == writable[2:5] and relro[5] == relro[6]
    original_seals_end = relro[3] + relro[6]
    rw_begin = writable[3] if relro_begin is None else relro_begin
    text_end = text[6] if relro_begin is None else relro_begin
    assert aligned(text_end + shift) <= ((rw_begin + shift) & -PAGE)
    new_relro_end = original_seals_end + shift
    assert new_relro_end == aligned(new_relro_end) or original_seals_end == writable[3] + writable[6]
    assert not relro_begin or (rw_begin + shift) % PAGE == 0

    def mapped(original):
        return any(load[3] <= original < load[3] + load[6] for load in loads)

    sections = section_records(source, shoff, shnum)
    strings = sections[names_index]
    table = source[strings[4]:strings[4] + strings[5]]
    names = [table[row[0]:table.index(b"\0", row[0])].decode("ascii") for row in sections]
    assert len(names) == len(set(names))
    by_name = dict(zip(names, sections, strict=True))
    for section in sections:
        if section[2] & SHF_EXEC:
            assert section[3] + section[5] <= text_end

    image = bytearray(writable[3] + writable[5] + shift)
    image[shift:shift + text[5]] = source[:text[5]]
    image[writable[3] + shift:] = source[writable[2]:writable[2] + writable[5]]

    def relayout_section(name, record):
        row = list(record)
        section_type, flags, original_address, original_offset, size = row[1:6]
        if section_type == 0:
            assert row == [0] * 10
            return row
        original_bytes = source[original_offset:original_offset + size]
        if flags & SHF_ALLOC:
            assert mapped(original_address)
            row[3] = row[4] = original_address + shift
            if section_type != SHT_NOBITS:
                assert image[row[4]:row[4] + size] == original_bytes
        else:
            align = max(1, row[8])
            assert align & (align - 1) == 0 and section_type != SHT_NOBITS
            image.extend(bytes((-len(image)) % align))
            row[4] = len(image)
            image.extend(original_bytes)
        offset = row[4]
        if section_type in {2, 11}:  # .symtab and .dynsym
            assert row[9] == SYMBOL.size and size % SYMBOL.size == 0
            name_section = sections[row[6]]
            labels = source[name_section[4]:name_section[4] + name_section[5]]
            for i in range(offset, offset + size, SYMBOL.size):
                label, info, other, index, value, symbol_size = SYMBOL.unpack_from(image, i)
                label_text = labels[label:labels.index(b"\0", label)].decode("ascii")
                if index == SHN_ABS and label_text in LINKER_ADDRESSES:
                    assert writable[3] <= value <= writable[3] + writable[6]
                elif index == SHN_UNDEF or index >= 0xff00 or not sections[index][2] & SHF_ALLOC:
                    continue
                assert info & 15 not in {6, 10}  # no TLS or IFUNC in the supported inputs
                SYMBOL.pack_into(image, i, label, info, other, index, value + shift, symbol_size)
        elif section_type == 4:
            assert row[9] == RELA.size and size % RELA.size == 0
            for i in range(offset, offset + size, RELA.size):
                target, info, addend = RELA.unpack_from(image, i)
                code = info & 0xffffffff
                assert code in RELOCATION_CODES and writable[3] <= target < writable[3] + writable[6]
                if code == 1027:
                    assert mapped(addend) or addend == writable[3] + writable[6], (name, hex(addend))
                    addend += shift
                RELA.pack_into(image, i, target + shift, info, addend)
        elif section_type == 6:
            assert row[9] == DYNAMIC.size and size % DYNAMIC.size == 0
            for i in range(offset, offset + size, DYNAMIC.size):
                tag, value = DYNAMIC.unpack_from(image, i)
                assert tag in DYNAMIC_ADDRESSES or tag in DYNAMIC_VALUES, hex(tag)
                if tag in DYNAMIC_ADDRESSES:
                    assert mapped(value), (hex(tag), hex(value))
                    DYNAMIC.pack_into(image, i, tag, value + shift)
        return row

    output_sections = [relayout_section(name, row) for name, row in zip(names, sections, strict=True)]
    # Translate initial GOT link-time addresses as well. Bionic replaces the
    # jump slots under RTLD_NOW, but the initial slots still encode the PLT.
    relocation_targets = {}
    for section in sections:
        if section[1] != 4:
            continue
        for i in range(section[4], section[4] + section[5], RELA.size):
            target, info, _ = RELA.unpack_from(source, i)
            relocation_targets[target] = info & 0xffffffff
    got = by_name[".got"]
    for offset in range(0, got[5], WORD.size):
        value, = WORD.unpack_from(source, got[4] + offset)
        if value:
            assert mapped(value) and (got[3] + offset in relocation_targets or value == by_name[".dynamic"][3])
            WORD.pack_into(image, got[3] + offset + shift, value + shift)

    image.extend(bytes((-len(image)) % 8))
    header[4] = entry + shift if entry else 0
    header[6] = len(image)
    for row in output_sections:
        image.extend(SECTION.pack(*row))
    ELF.pack_into(image, 0, *header)
    ELF.pack_into(image, shift, *header)

    for index, original in enumerate(programs):
        program = list(original)
        program_type = program[0]
        if original is text:
            program[5] = program[6] = text_end + shift
            program[7] = max(program[7], PAGE)
        elif original is writable or program_type == PT_RELRO:
            extra = writable[3] - rw_begin
            program[2] = program[3] = program[4] = rw_begin + shift
            program[5] += extra
            program[6] += extra
            if original is writable:
                program[7] = max(program[7], PAGE)
        elif program_type != PT_STACK:
            assert program_type in {2, 4, 6, 0x6474e550}
            program[2] = program[3] = program[4] = original[3] + shift
        PH.pack_into(image, phoff + index * PH.size, *program)
        PH.pack_into(image, shift + phoff + index * PH.size, *program)

    for original, updated in zip(sections, output_sections, strict=True):
        if original[2] & SHF_EXEC:
            assert source[original[4]:original[4] + original[5]] == image[updated[4]:updated[4] + updated[5]]
    return bytes(image)


def repage(name, source):
    if not __debug__:
        raise RuntimeError("Original runtime page validation requires non-optimized Python")
    digest, shift, relro_begin = PAGE_PLANS[name]
    if hashlib.sha256(source).hexdigest() != digest:
        raise ValueError(f"Original layout input differs: {name}")
    return relayout(source, shift, relro_begin)


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    for name in PAGE_PLANS:
        source = (args.original / name).read_bytes()
        result = repage(name, source)
        (args.output / name).write_bytes(result)
        print(name, len(result), hashlib.sha256(result).hexdigest())


if __name__ == "__main__":
    main()
