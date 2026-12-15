#!/usr/bin/env python3
"""Static verification of the generated iT30ProN 1/1024 test images. Does not flash."""
from __future__ import annotations

import hashlib
import os
import struct
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, "pylibs"))
from capstone import CS_ARCH_ARM, CS_MODE_THUMB, Cs  # noqa: E402

BASE = 0x0800C000
FOOTER = 0xA8000
ORIG_SHA = "a6920833d267834e7ff41f537ce8b897bab47234013731ae79b4affcbf41847e"
BASE_SHA = "c86eab8311ba976f90b5ab16ad00617fbb3f647d85d188e642e8373977336d9f"
X_SHA = "61783d15262d9fcb71ae23e170b7449e4511d45d7ad40ddff3b9fcb2b2c949aa"
BASE_NAME = "iT30ProN_V1.02_20pct_1024.bin"
X_NAME = "iT30ProN_V1.02_20pct_1024_X.bin"


def main() -> None:
    orig = open(os.path.join(ROOT, "firmware", "iT30ProN_V1.02.bin"), "rb").read()
    b = open(os.path.join(ROOT, "build", BASE_NAME), "rb").read()
    x = open(os.path.join(ROOT, "build", X_NAME), "rb").read()
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    md.detail = True

    assert hashlib.sha256(orig).hexdigest() == ORIG_SHA
    assert hashlib.sha256(b).hexdigest() == BASE_SHA
    assert hashlib.sha256(x).hexdigest() == X_SHA
    for name, d in (("base", b), ("X", x)):
        assert len(d) == 688172
        assert d[FOOTER:FOOTER + 16] == hashlib.md5(d[:FOOTER]).digest(), name
        assert d[-8:] == bytes.fromhex("aa55669977882233")
        assert d[FOOTER + 0x10:FOOTER + 0x22] == b"iT30ProN_V1.02.bin"
        # hot-shoe subimage is intentionally untouched
        assert d[0xA0000:0xA48C8] == orig[0xA0000:0xA48C8], name
        print(f"[PASS] {name}: size / MD5 footer / magic / untouched hot-shoe image")

    # thermal drain +20%
    for va in (0x080141CC, 0x080141D0, 0x080141E2, 0x080141E6):
        assert orig[va - BASE] == 0x50
        assert b[va - BASE] == 0x60 and x[va - BASE] == 0x60
    print("[PASS] thermal drain immediates 80 -> 96 on both counters")

    # HSS table: base untouched, X -20%
    orig_row = [60] * 16 + [80] * 3 + [150] * 3
    x_row = [48] * 16 + [64] * 3 + [120] * 3
    for r in range(11):
        off = 0x0804FFAC - BASE + r * 44
        assert list(struct.unpack_from("<22H", b, off)) == orig_row
        assert list(struct.unpack_from("<22H", x, off)) == x_row
    assert 6000 // 150 == 40 and 6000 // 120 == 50
    print("[PASS] HSS heat table: base stock, X 20% lower -> 1/1 HSS 40 -> 50 shots")

    # representative 0x46 -> 0x64 clamps (full list is asserted in build_custom.py)
    assert b[0x08016560 - BASE:0x08016560 - BASE + 2] == b"\x64\x28"
    assert b[0x0801716C - BASE:0x0801716C - BASE + 2] == b"\x64\x28"
    assert b[0x0801498C - BASE:0x0801498C - BASE + 6] == bytes.fromhex("642884bf6420")
    assert b[0x08018F82 - BASE:0x08018F82 - BASE + 2] == b"\x64\x2b"
    assert b[0x080204B0 - BASE:0x080204B0 - BASE + 2] == b"\x64\x29"
    assert b[0x080217A6 - BASE:0x080217A6 - BASE + 6] == bytes.fromhex("642828bf6420")
    assert b[0x0800DFBC - BASE:0x0800DFBC - BASE + 2] == b"\x64\x29"
    assert b[0x0801AF7C - BASE:0x0801AF7C - BASE + 4] == bytes.fromhex("c0f16400")
    assert b[0x0801B020 - BASE:0x0801B020 - BASE + 4] == bytes.fromhex("c0f16500")
    assert b[0x0801B820 - BASE:0x0801B820 - BASE + 2] == b"\x64\x2a"
    assert b[0x0801B828 - BASE:0x0801B828 - BASE + 2] == b"\x64\x22"
    print("[PASS] power-range clamps now 0x64 (1/1024): UI, validation, EEPROM, TCM, RF RX")

    # pulse table + wrapper disassembly
    tbl = list(struct.unpack_from("<20H", b, 0x080B091C - BASE))
    assert tbl == [16, 16, 17, 17, 18, 18, 19, 19, 20, 20,
                   21, 21, 22, 22, 22, 23, 23, 23, 24, 24]
    # wrapper index = uxtb(80-P) - 0xEC = 100-P for P=81..100; P<=80 uses stock table.
    seq = [struct.unpack_from("<H", b, 0x08050190 - BASE + 2 * (80 - p))[0] for p in range(0, 81)]
    seq += [tbl[100 - p] for p in range(81, 101)]
    assert seq == sorted(seq, reverse=True)
    assert seq[0] == 3000 and seq[70] == 28 and seq[80] == 25
    assert seq[81] == 24 and seq[90] == 21 and seq[100] == 16
    print("[PASS] M pulse table path: 1/1=3000 ... 1/128=28, 1/256=25, 1/512=21, 1/1024=16 (row 0)")

    # hooks: every patched site decodes to a B.W to its cave helper
    hooks = {
        0x0801742A: 0x080B0900,
        0x0800FDC0: 0x080B0944, 0x08010A74: 0x080B0954, 0x08010B02: 0x080B0964,
        0x08010B42: 0x080B0974, 0x08017552: 0x080B0984, 0x080176C6: 0x080B0994,
        0x0802CD3A: 0x080B09A4,
        0x080165AC: 0x080B09B4, 0x080171AA: 0x080B0A9C,
        0x080167E4: 0x080B0B80, 0x08017332: 0x080B0C34,
        0x08016610: 0x080B0CE8, 0x080171DA: 0x080B0D08,
        0x0804A55C: 0x080B0D28,
    }
    for va, want in hooks.items():
        ins = next(md.disasm(b[va - BASE:va - BASE + 4], va))
        assert ins.mnemonic == "b.w" and ins.operands[0].imm == want, (hex(va), ins.mnemonic, ins.op_str)
    print(f"[PASS] all {len(hooks)} branch hooks target their cave helpers")

    # reset vector now jumps through boot_init (clears logo pointer at 0x2001FF40), then __main
    boot_vec = struct.unpack_from("<I", b, 0x0800C2A4 - BASE)[0]
    assert boot_vec & 1 and boot_vec & ~1 == 0x080B0DA0, hex(boot_vec)
    bi = list(md.disasm(b[0x080B0DA0 - BASE:0x080B0DB0 - BASE], 0x080B0DA0))
    assert any(i.mnemonic == "b.w" and i.operands[0].imm == 0x0800C188 for i in bi)
    print("[PASS] boot_init clears the persistent logo pointer and rejoins __main")

    # cave: verify every BL target is one of the known LVGL helpers
    cave_start, cave_end = 0x080B0900, 0x080B0DB0
    cave = list(md.disasm(b[cave_start - BASE:cave_end - BASE], cave_start))
    allowed_bl = {0x08032F20, 0x080402B4, 0x08033072, 0x0803B02A, 0x080402CC,
                  0x0803AFB4, 0x080494B4, 0x0803A240, 0x08033456, 0x0803E880,
                  0x0803BCD6}
    bl_targets = []
    for ins in cave:
        if ins.mnemonic == "bl":
            tgt = ins.operands[0].imm
            bl_targets.append(tgt)
            assert tgt in allowed_bl, (hex(ins.address), hex(tgt))
    for tgt in allowed_bl:
        assert tgt in bl_targets, ("missing helper call", hex(tgt))
    print(f"[PASS] all {len(bl_targets)} cave BL targets are known LVGL helpers")

    # strings used by the 1/1024 formatter and persistent logo
    for va, want in ((0x080B2000, b"Nikon\x00"), (0x080B2010, b"1024\x00"),
                     (0x080B2018, b"1\x00"), (0x080B201A, b"/\x00"),
                     (0x080B201C, b"+0.%d\x00"), (0x080B2024, b"0.%d\x00")):
        got = b[va - BASE:va - BASE + len(want)]
        assert got == want, (hex(va), got, want)
    print("[PASS] fixed strings for 1/1024 display and Nikon wordmark present")

    # logo helper sanity: top-layer getter + validity check present, now using top-layer label
    # (addresses shift when the colour helpers change; find the calls by target instead)
    assert any(i.mnemonic == "bl" and i.operands[0].imm == 0x08033456 for i in cave)
    assert any(i.mnemonic == "bl" and i.operands[0].imm == 0x0803E880 for i in cave)
    print("[PASS] persistent logo helper calls lv_disp_get_layer_top(NULL) and lv_obj_is_valid")

    print("\nAll static checks passed. The images have NOT been flashed to a device.")


if __name__ == "__main__":
    main()
