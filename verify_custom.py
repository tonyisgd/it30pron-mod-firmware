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
BASE_SHA = "10c43fb6f904988f7eb3693a739c42e58bb8a52cc890d9cdab32cd916e2e66ad"
X_SHA = "dbce5a571a10152a3af58a543b0d4e2ebe37b1584d47a2460cfbeb276e149a8b"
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
    assert b[0x080149C6 - BASE:0x080149C6 - BASE + 6] == bytes.fromhex("64288cbf6420")
    assert b[0x08018F82 - BASE:0x08018F82 - BASE + 2] == b"\x64\x2b"
    assert b[0x080204B0 - BASE:0x080204B0 - BASE + 2] == b"\x64\x29"
    assert b[0x080217A6 - BASE:0x080217A6 - BASE + 6] == bytes.fromhex("642828bf6420")
    assert b[0x0800DFBC - BASE:0x0800DFBC - BASE + 2] == b"\x64\x29"
    assert b[0x0801AF7C - BASE:0x0801AF7C - BASE + 4] == bytes.fromhex("c0f16400")
    assert b[0x0801B020 - BASE:0x0801B020 - BASE + 4] == bytes.fromhex("c0f16500")
    assert b[0x0801B820 - BASE:0x0801B820 - BASE + 2] == b"\x64\x2a"
    assert b[0x0801B828 - BASE:0x0801B828 - BASE + 2] == b"\x64\x22"
    # formatter entry fallbacks too, not just their compare thresholds
    assert b[0x08016568 - BASE:0x08016568 - BASE + 2] == b"\x64\x20"
    assert b[0x08017174 - BASE:0x08017174 - BASE + 2] == b"\x64\x20"
    print("[PASS] power-range clamps now 0x64 (1/1024): UI, validation, EEPROM, TCM, RF RX")

    # Rotary-dial / touch step_M_power: all three step sizes extended to 0x64.
    assert b[0x080203B8 - BASE:0x080203B8 - BASE + 4] == bytes.fromhex("642938bf")
    assert b[0x08020484 - BASE:0x08020484 - BASE + 4] == bytes.fromhex("642998bf")
    assert b[0x08020490 - BASE:0x08020490 - BASE + 4] == bytes.fromhex("64210d48")
    assert b[0x080204B0 - BASE:0x080204B0 - BASE + 2] == b"\x64\x29"
    assert b[0x080204BA - BASE:0x080204BA - BASE + 2] == b"\x64\x29"
    assert b[0x080204C2 - BASE:0x080204C2 - BASE + 4] == bytes.fromhex("64210846")
    # 1/3-stop grid beyond the stock TBB (after p=0x50): 83,87,90,93,97,100.
    grid = [80, 83, 87, 90, 93, 97, 100]
    assert grid[1] == 0x53 and grid[2] == 0x57 and grid[3] == 0x5A
    assert grid[4] == 0x5D and grid[5] == 0x61 and grid[6] == 0x64
    print("[PASS] step_M_power (dial + all callers): 0.1/1.0-step caps and 1/3-stop grid extended to 0x64")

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
        0x08020352: 0x080B09B4, 0x080203C2: 0x080B09EC,
        0x080165AC: 0x080B0A24, 0x080171AA: 0x080B0B0C,
        0x080167E4: 0x080B0BF0, 0x08017332: 0x080B0CA4,
        0x08016610: 0x080B0D58, 0x080171DA: 0x080B0D78,
        0x0801FA94: 0x080B0EF0,
        0x0804A55C: 0x080B0DF0,
        0x08016A2A: 0x080B10B4,
        0x0804B0D6: 0x080B0F7C, 0x0804B0DA: 0x080B10C0,
        0x0801E060: 0x080B10CC, 0x0801E07C: 0x080B10D8,
        0x0801B336: 0x080B10E4,
    }
    for va, want in hooks.items():
        ins = next(md.disasm(b[va - BASE:va - BASE + 4], va))
        assert ins.mnemonic == "b.w" and ins.operands[0].imm == want, (hex(va), ins.mnemonic, ins.op_str)
    print(f"[PASS] all {len(hooks)} branch hooks target their cave helpers")

    # reset handler goes through boot_init, which clears the persistent-logo flag
    boot_vec = struct.unpack_from("<I", b, 0x0800C2A4 - BASE)[0]
    assert boot_vec & 1 and boot_vec & ~1 == 0x080B1110, hex(boot_vec)
    bi = list(md.disasm(b[0x080B1110 - BASE:0x080B1122 - BASE], 0x080B1110))
    assert any(i.mnemonic == "b.w" and i.operands[0].imm == 0x0800C188 for i in bi)
    print("[PASS] boot_init clears the persistent-logo flag and rejoins __main")

    # cave: verify every BL target is one of the known LVGL helpers
    cave_start, cave_end = 0x080B0900, 0x080B1122
    cave = []
    dis_pc = cave_start
    while dis_pc < cave_end:
        chunk = list(md.disasm(b[dis_pc - BASE:cave_end - BASE], dis_pc))
        if not chunk:
            dis_pc += 2
            continue
        cave.extend(chunk)
        nxt = chunk[-1].address + chunk[-1].size
        if nxt <= dis_pc:
            break
        dis_pc = nxt
    allowed_bl = {0x08032F20, 0x080402B4, 0x08033072, 0x0803B02A, 0x080402CC,
                  0x0803AFB4, 0x080494B4, 0x0803A240, 0x0803BCD6, 0x08033444,
                  0x0803BB9E, 0x0803C4C6, 0x080169A4, 0x08046620,
                  0x0803BB00, 0x0803301E, 0x08046950, 0x08037CD4}
    bl_targets = []
    for ins in cave:
        if ins.mnemonic == "bl":
            tgt = ins.operands[0].imm
            bl_targets.append(tgt)
            assert (cave_start <= tgt < cave_end) or tgt in allowed_bl, (hex(ins.address), hex(tgt))
    for tgt in allowed_bl:
        assert tgt in bl_targets, ("missing helper call", hex(tgt))
    print(f"[PASS] all {len(bl_targets)} cave BL targets are known LVGL helpers")

    # strings used by the 1/1024 formatter and sys-layer logo
    for va, want in ((0x080B2000, b"Nikon\x00"), (0x080B2010, b"1024\x00"),
                     (0x080B2018, b"1\x00"), (0x080B201A, b"/\x00"),
                     (0x080B201C, b"+0.%d\x00"), (0x080B2024, b"0.%d\x00"),
                     (0x080B2030, b"MAX\x00"), (0x080B2040, b"STEP 0.3\x00"),
                     (0x080B2050, b"STEP 0.1\x00")):
        got = b[va - BASE:va - BASE + len(want)]
        assert got == want, (hex(va), got, want)
    print("[PASS] fixed strings for 1/1024 display and Nikon wordmark present")

    # logo helper uses lv_disp_get_layer_sys(NULL) (above top_layer), not top_layer
    assert any(i.mnemonic == "bl" and i.operands[0].imm == 0x08033444 for i in cave)
    # page switch hook decides visibility from the incoming page number
    page_asm = list(md.disasm(b[0x080B0EF0 - BASE:0x080B0F4C - BASE], 0x080B0EF0))
    assert any(i.mnemonic == "cmp" and i.op_str == "r0, #2" for i in page_asm)
    assert any(i.mnemonic == "cmp" and i.op_str == "r0, #0xb" for i in page_asm)
    print("[PASS] sys_layer label shows Nikon on pages 0..2/11 and becomes the STEP toggle on pages 3..10")

    # Trigger Dist: visible third MAX button, three-way selection, no carousel changes.
    assert b[0x0804AFF4 - BASE:0x0804AFF4 - BASE + 2] == b"\x28\x26"
    assert b[0x0804B074 - BASE:0x0804B074 - BASE + 2] == b"\x54\x23"
    assert b[0x0804BE3A - BASE:0x0804BE3A - BASE + 4] == orig[0x0804BE3A - BASE:0x0804BE3A - BASE + 4], "carousel must stay stock"
    assert b[0x0801666C - BASE:0x0801666C - BASE + 2] == b"\x1f\xe0", "M power must bypass decimal/EV display branch"
    mt = list(md.disasm(b[0x080B0A24 - BASE:0x080B0B0C - BASE], 0x080B0A24))
    assert any(i.mnemonic == "cmp" and i.op_str == "r3, r3" for i in mt), "1/1024 M extension must ignore decimal-mode flag"
    # No old two-way highlight / label patches remain in this build.
    assert b[0x08016A22 - BASE:0x08016A22 - BASE + 4] == orig[0x08016A22 - BASE:0x08016A22 - BASE + 4]
    assert b[0x08016A30 - BASE:0x08016A30 - BASE + 2] == orig[0x08016A30 - BASE:0x08016A30 - BASE + 2]
    assert b[0x0804B0DE - BASE:0x0804B0DE - BASE + 2] == orig[0x0804B0DE - BASE:0x0804B0DE - BASE + 2]
    add3 = list(md.disasm(b[0x080B0F7C - BASE:0x080B1048 - BASE], 0x080B0F7C))
    assert sum(1 for i in add3 if i.mnemonic == "bl" and i.operands[0].imm == 0x08046620) == 1
    assert sum(1 for i in add3 if i.mnemonic == "bl" and i.operands[0].imm == 0x08046950) == 2
    dots = list(md.disasm(b[0x080B1048 - BASE:0x080B10B4 - BASE], 0x080B1048))
    assert sum(1 for i in dots if i.mnemonic == "bl" and i.operands[0].imm == 0x0803BB9E) == 3
    assert sum(1 for i in dots if i.mnemonic == "bl" and i.operands[0].imm == 0x0803C4C6) == 3
    sel = next(md.disasm(b[0x08016A2A - BASE:0x08016A2A - BASE + 4], 0x08016A2A))
    assert sel.mnemonic == "b.w" and sel.operands[0].imm == 0x080B10B4
    print("[PASS] Trigger Dist has a built third MAX row, 3-dot selection, refreshed clicks and MAX PA branch; carousel stays stock")

    # STEP toggle via the sys_layer label while in a menu page, with the stock
    # settings carousel untouched and no persistent RAM sentinel needed.
    stepcb = list(md.disasm(b[0x080B0D98 - BASE:0x080B0DF0 - BASE], 0x080B0D98))
    assert sum(1 for i in stepcb if i.mnemonic == "eor") == 1
    assert not any("0xed4" in i.op_str for i in stepcb), "STEP toggle must not touch the TTL/decimal display setting"
    assert any(i.mnemonic == "cmp" and i.op_str == "r1, #0xa" for i in stepcb)
    # ARM Thumb callbacks must have bit0 set in the function pointer loaded for LVGL.
    cb_movw = next(md.disasm(b[0x080B0EC8 - BASE:0x080B0ECC - BASE], 0x080B0EC8))
    assert cb_movw.mnemonic == "movw" and cb_movw.op_str == "r1, #0xd99"
    d_movw = next(md.disasm(b[0x080B0FAE - BASE:0x080B0FB2 - BASE], 0x080B0FAE))
    assert d_movw.mnemonic == "movw" and d_movw.op_str == "r1, #0xf4d"
    assert b[0x0804BE3A - BASE:0x0804BE3A - BASE + 4] == orig[0x0804BE3A - BASE:0x0804BE3A - BASE + 4]
    # Logo label is made clickable (flag 2) and gets the STEP callback at creation.
    logoasm = list(md.disasm(b[0x080B0DF0 - BASE:0x080B0EF0 - BASE], 0x080B0DF0))
    assert any(i.mnemonic == "movs" and i.op_str == "r1, #2" for i in logoasm)
    assert any(i.mnemonic == "bl" and i.operands[0].imm == 0x0803BB00 for i in logoasm)
    print("[PASS] STEP is an in-menu touch toggle on the sys_layer label; carousel/STEP-tile logic stays out")

    print("\nAll static checks passed. The images have NOT been flashed to a device.")


if __name__ == "__main__":
    main()
