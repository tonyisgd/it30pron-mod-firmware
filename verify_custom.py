#!/usr/bin/env python3
"""Static verification of the generated iT30ProN test images. Does not flash."""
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
BASE_SHA = "9c388038103014bf438b07414f47c4587d361942eaa82edbb32e2a65849f5750"
X_SHA = "cdf0bac9798160e5b1972e136ae1cbcfce0528df46e96a249422dbb7b5c5af84"


def main() -> None:
    orig = open(os.path.join(ROOT, "firmware", "iT30ProN_V1.02.bin"), "rb").read()
    b = open(os.path.join(ROOT, "build", "iT30ProN_V1.02_20pct_512.bin"), "rb").read()
    x = open(os.path.join(ROOT, "build", "iT30ProN_V1.02_20pct_512_X.bin"), "rb").read()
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

    # representative 0x46 -> 0x5A clamps (full list is exercised by build_custom.py's assertions)
    assert b[0x08016560 - BASE:0x08016560 - BASE + 2] == b"\x5a\x28"
    assert b[0x0801716C - BASE:0x0801716C - BASE + 2] == b"\x5a\x28"
    assert b[0x0801498C - BASE:0x0801498C - BASE + 6] == bytes.fromhex("5a2884bf5a20")
    assert b[0x08018F82 - BASE:0x08018F82 - BASE + 2] == b"\x5a\x2b"
    assert b[0x080204B0 - BASE:0x080204B0 - BASE + 2] == b"\x5a\x29"
    assert b[0x080217A6 - BASE:0x080217A6 - BASE + 6] == bytes.fromhex("5a2828bf5a20")
    assert b[0x0800DFBC - BASE:0x0800DFBC - BASE + 2] == b"\x5a\x29"
    assert b[0x0801AF7C - BASE:0x0801AF7C - BASE + 4] == bytes.fromhex("c0f15a00")
    assert b[0x0801B020 - BASE:0x0801B020 - BASE + 4] == bytes.fromhex("c0f15b00")
    assert b[0x0801B820 - BASE:0x0801B820 - BASE + 2] == b"\x5a\x2a"
    assert b[0x0801B828 - BASE:0x0801B828 - BASE + 2] == b"\x5a\x22"
    print("[PASS] power-range clamps now 0x5A (1/512): UI, validation, EEPROM, TCM, RF RX")

    # pulse table + wrapper disassembly
    tbl = list(struct.unpack_from("<10H", b, 0x080B091C - BASE))
    assert tbl == [21, 21, 22, 22, 22, 23, 23, 23, 24, 24]
    # table[90 - P] is used for P=81..90; sanity: monotonic and below stock 1/256=25
    seq = [struct.unpack_from("<H", b, 0x08050190 - BASE + 2 * (80 - p))[0] for p in range(0, 81)]
    seq += [tbl[90 - p] for p in range(81, 91)]
    assert seq == sorted(seq, reverse=True) and seq[0] == 3000 and seq[-1] == 21
    # proper edge: P=0 -> 3000, P=70 -> 28, P=80 -> 25, P=81 -> 24, P=90 -> 21
    assert seq[0] == 3000 and seq[70] == 28 and seq[80] == 25 and seq[81] == 24 and seq[90] == 21
    print("[PASS] M pulse table path: 1/1=3000 ... 1/128=28, 1/256=25, 1/512=21 (row 0)")

    # hooks: verify every patched site decodes to a B.W to the expected cave helper
    hooks = {
        0x0801742A: 0x080B0900,
        0x0800FDC0: 0x080B0930, 0x08010A74: 0x080B0940, 0x08010B02: 0x080B0950,
        0x08010B42: 0x080B0960, 0x08017552: 0x080B0970, 0x080176C6: 0x080B0980,
        0x0802CD3A: 0x080B0990, 0x080167E4: 0x080B09A0, 0x08017332: 0x080B0A30,
        0x08016610: 0x080B0AC0, 0x080171DA: 0x080B0AE0, 0x0804A55C: 0x080B0B00,
    }
    for va, want in hooks.items():
        ins = next(md.disasm(b[va - BASE:va - BASE + 4], va))
        assert ins.mnemonic == "b.w" and ins.operands[0].imm == want, (hex(va), ins.mnemonic, ins.op_str)
    print(f"[PASS] all {len(hooks)} branch hooks target their cave helpers")

    # check helper return targets and known LVGL call targets
    # explicit return branches we can locate from disassembly in the cave
    cave = list(md.disasm(b[0x080B0900 - BASE:0x080B0B64 - BASE], 0x080B0900))

    def find_branch(src_hint_min, src_hint_max, dst):
        for i in cave:
            if src_hint_min <= i.address <= src_hint_max and i.mnemonic in ("bl", "b.w") and i.operands and i.operands[0].imm == dst:
                return i.address
        raise AssertionError(hex(dst))
    find_branch(0x080B0A00, 0x080B0A40, 0x08016800)
    find_branch(0x080B09F0, 0x080B0A40, 0x080B0A28)
    find_branch(0x080B0A80, 0x080B0AC0, 0x0801734E)
    find_branch(0x080B0AC0, 0x080B0B00, 0x08016614)
    find_branch(0x080B0AC0, 0x080B0B00, 0x080171DE)
    find_branch(0x080B0B00, 0x080B0B64, 0x0804A560)
    print("[PASS] helper fall-through / return branches land on expected addresses")

    print("\nAll static checks passed. The images have NOT been flashed to a device.")


if __name__ == "__main__":
    main()
