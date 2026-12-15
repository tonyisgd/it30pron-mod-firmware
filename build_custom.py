#!/usr/bin/env python3
"""Build iT30ProN V1.02 community test images.

Features:
  * thermal recovery drain 80 -> 96 (+20%)
  * (X only) HSS heat-cost table 60/80/150 -> 48/64/120 (-20%)
  * M power down to 1/512 (P=90), on-camera / master TX / receiver
  * power readout turns red once the display enters the 1/256..1/512 extension
  * Nikon wordmark on the lock screen

Based on the original iT30ProN_V1.02.bin (SHA-256 a6920833...1847e).
No device is flashed by this script.
"""
from __future__ import annotations

import base64
import hashlib
import os
import struct
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, "pylibs"))
from keystone import KS_ARCH_ARM, KS_MODE_THUMB, Ks  # noqa: E402

ORIG = os.path.join(ROOT, "firmware", "iT30ProN_V1.02.bin")
ORIG_SHA256 = "a6920833d267834e7ff41f537ce8b897bab47234013731ae79b4affcbf41847e"
BASE = 0x0800C000
FOOTER = 0xA8000
CAVE = 0x080B0900

# Known patch sites / helpers.
MP_SITE = 0x0801742A              # ldrh.w r0,[r0,r1,lsl#1] in final M pulse lookup
DECAY_SITES = (0x080141CC, 0x080141D0, 0x080141E2, 0x080141E6)
HSS_TABLE_VA = 0x0804FFAC
HSS_ROWS, HSS_COLS = 11, 22

# Colour / OFF-branch hooks.
MTX_COLOR_SITE = 0x080167E4       # first bl 0x08033072 in fmt_MTX
MTX_OFF_SITE = 0x08016610         # bl 0x0803b02a (format "OFF")
RX_COLOR_SITE = 0x08017332        # first bl 0x08033072 in fmt_RX
RX_OFF_SITE = 0x080171DA          # bl 0x0803b02a (format "OFF")
DEN_MTX = 0x20000820 + 0x16
DEN_RX = 0x20000820 + 0x18
LOGO_SITE = 0x0804A55C            # bl 0x080494b4 near the end of lock-screen build

# LVGL helpers (mapped in Firmware Lab / perkins documentation).
LV_SET_TEXT = 0x0803AFB4
LV_SET_FONT = 0x080402CC
LV_SET_COLOR = 0x080402B4
LV_COLOR_HEX = 0x08032F20
LV_ALIGN = 0x0803BCD6
LV_LABEL_CREATE = 0x0803A240
LV_STYLE_COLOR = 0x08033072
LV_LABEL_SET_FMT = 0x0803B02A
INIT_CALL = 0x080494B4

NIKON_FONT = 0x0805CAE0           # 24 px menu font (Latin glyphs available)
NIKON_COLOR = 0x00FFE100          # Nikon-style yellow (RGB 0xFFE100)
NIKON_STR_VA = 0x080B0C00         # fixed address in the unused FF cave


def b32(va: int) -> bytes:
    return struct.pack("<I", va)


def main() -> None:
    raw = open(ORIG, "rb").read()
    assert len(raw) == 688172, len(raw)
    assert hashlib.sha256(raw).hexdigest() == ORIG_SHA256
    assert raw[FOOTER:FOOTER + 16] == hashlib.md5(raw[:FOOTER]).digest()

    edits: dict[int, tuple[int, str]] = {}

    def put(va: int, old: bytes, new: bytes, desc: str) -> None:
        assert len(old) == len(new), desc
        off = va - BASE
        assert raw[off:off + len(old)] == old, (desc, hex(va), raw[off:off + len(old)].hex(), old.hex())
        for i, nb in enumerate(new):
            pos = off + i
            if pos in edits:
                assert edits[pos][0] == nb, ("conflicting edit", hex(va + i), edits[pos], nb, desc)
            else:
                edits[pos] = (nb, desc)

    # ------------------------------------------------------------------ 1. thermal
    for va in DECAY_SITES:
        off = va - BASE
        assert raw[off] == 0x50, hex(va)
        put(va, b"\x50", b"\x60", "thermal drain 80 -> 96 (+20%)")

    # ------------------------------------------------------- 2. M 1/128 -> 1/512 clamps
    # 2a. UI slider/decrement/validation sites, same scan as Firmware Lab but capped at 0x5A.
    MAP = {0x46: 0x5A, 0x47: 0x5B, 0x15: 0x1B}
    rsb46 = []
    for off in range(0, min(len(raw) - 4, 0x48000), 2):
        h1, h2 = struct.unpack_from("<HH", raw, off)
        if (h1 & 0xFFF0) == 0xF1C0 and (h2 & 0xF0FF) == 0x0046:
            rsb46.append(BASE + off)
    assert len(rsb46) == 16, len(rsb46)
    ranges = [
        ("TX_slider", rsb46[1] - 0x20, rsb46[3] + 0x10),
        ("M_slider", rsb46[4] - 0x20, rsb46[6] + 0x10),
        ("RX_slider", rsb46[7] - 0x20, rsb46[9] + 0x10),
        ("sync_M0", rsb46[10] - 0x14, rsb46[10] + 0x44),
        ("sync_M1", rsb46[12] - 0x14, rsb46[12] + 0x44),
        ("sync_M2", rsb46[15] - 0x18, rsb46[15] + 0x46),
    ]
    # slider 0.3 step ceiling, progress bar range
    put(0x08048690, bytes.fromhex("4ff0150a"), bytes.fromhex("4ff01b0a"), "slider 0.3EV ceiling 0x15->0x1B")
    put(0x08048A44, b"\x47\x22", b"\x5b\x22", "TX progress range 0x47->0x5B")
    # touch/press power-decrement clamps in first 16 KiB (0x46 29 ... 0x46 20 pattern)
    pos = 0
    while True:
        p = raw.find(b"\x46\x29", pos, 0x4000)
        if p < 0:
            break
        if raw[p + 4:p + 6] == b"\x46\x20":
            put(BASE + p, b"\x46\x29", b"\x5a\x29", "step-down clamp cmp 0x46->0x5A")
            put(BASE + p + 4, b"\x46\x20", b"\x5a\x20", "step-down clamp mov 0x46->0x5A")
        pos = p + 2
    # cl46_sites function leftovers
    put(0x0801498C, bytes.fromhex("462884bf4620"), bytes.fromhex("5a2884bf5a20"), "M step clamp block")
    # background period validation loop
    pos = 0x08018000 - BASE
    end_b = 0x0801A500 - BASE
    while True:
        p = raw.find(bytes.fromhex("462888bf"), pos, end_b)
        if p < 0:
            break
        m2 = -1
        if p >= 6 and raw[p - 6:p - 4] == b"\x46\x22":
            m2 = p - 6
        elif p >= 4 and raw[p - 4:p - 2] == b"\x46\x22":
            m2 = p - 4
        if m2 >= 0:
            put(BASE + m2, b"\x46\x22", b"\x5a\x22", "period clamp mov r2,0x46->0x5A")
            put(BASE + p, b"\x46\x28", b"\x5a\x28", "period clamp cmp r0,0x46->0x5A")
        pos = p + 2
    put(0x080163C6, b"\x46\x25", b"\x5a\x25", "period clamp mov r5,0x46->0x5A")
    # walk the six slider ranges and rewrite exact power-related immediates.
    for tag, va_s, va_e in ranges:
        off = va_s - BASE
        end = va_e - BASE
        while off < end:
            hw = struct.unpack_from("<H", raw, off)[0]
            if (hw & 0xF800) in (0xE800, 0xF000, 0xF800) and off + 4 <= end:
                hw2 = struct.unpack_from("<H", raw, off + 2)[0]
                va = BASE + off
                if (hw & 0xFFF0) == 0xF1C0 and (hw2 & 0xF0FF) in (0x46, 0x47, 0x15):
                    imm = hw2 & 0xFF
                    nimm = MAP[imm]
                    put(va, raw[off:off + 4], struct.pack("<HH", hw, (hw2 & 0xFF00) | nimm),
                        f"{tag}: rsb/wide imm {imm:#x}->{nimm:#x}")
                elif hw == 0xF04F and (hw2 & 0xF0FF) == 0x46:
                    put(va, raw[off:off + 4], struct.pack("<HH", hw, (hw2 & 0xFF00) | 0x5A),
                        f"{tag}: mov.w #0x46->0x5A")
                elif (hw & 0xFFF0) == 0xF1B0 and hw2 in (0x0F46, 0x0F15):
                    imm = hw2 & 0xFF
                    nimm = 0x5A if imm == 0x46 else 0x1B
                    put(va, raw[off:off + 4], struct.pack("<HH", hw, (hw2 & 0xFF00) | nimm),
                        f"{tag}: cmp.w #{imm:#x}->#{nimm:#x}")
                off += 4
            else:
                op = hw >> 11
                imm = hw & 0xFF
                if op in (0b00100, 0b00101) and imm in (0x46, 0x47, 0x15):
                    nimm = MAP[imm]
                    put(BASE + off, raw[off:off + 2], struct.pack("<H", (hw & 0xFF00) | nimm),
                        f"{tag}: t16 #{imm:#x}->#{nimm:#x}")
                off += 2

    # 2b. explicit clamps which the generic scan does not cover
    put(0x0804868C, bytes.fromhex("4ff04608"), bytes.fromhex("4ff05a08"), "slider sync M #0x46->0x5A")
    put(0x08018F82, b"\x46\x2b", b"\x5a\x2b", "EEPROM power clamp cmp 0x46->0x5A")
    put(0x080217A6, bytes.fromhex("462828bf4620"), bytes.fromhex("5a2828bf5a20"), "TCM lower clamp")
    put(0x08016560, b"\x46\x28", b"\x5a\x28", "fmt_MTX entry power clamp")
    put(0x0801716C, b"\x46\x28", b"\x5a\x28", "fmt_RX entry power clamp")
    for va in (0x080163EA, 0x08016410, 0x0801641C, 0x080204B0, 0x080204BA):
        put(va, b"\x46\x29", b"\x5a\x29", "power validation clamp 0x46->0x5A")
    # RF 0xA9 receive path: allow M_pwr up to 0x5A in both normal routes.
    put(0x0801B820, b"\x46\x2a", b"\x5a\x2a", "RF0xA9 RX upper clamp #1")
    put(0x0801B828, b"\x46\x22", b"\x5a\x22", "RF0xA9 RX clamp #1")
    put(0x0801B832, b"\x46\x2a", b"\x5a\x2a", "RF0xA9 RX upper clamp #2")
    put(0x0801B83E, b"\x46\x22", b"\x5a\x22", "RF0xA9 RX clamp #2")

    # -------------------------------------------------------------- 3. code cave
    blocks: list[tuple[str, int, bytes]] = []
    cur = CAVE

    def emit(name: str, src: str) -> int:
        nonlocal cur
        cur = (cur + 3) & ~3
        ks = Ks(KS_ARCH_ARM, KS_MODE_THUMB)
        enc, _ = ks.asm(src, addr=cur)
        code = bytes(enc)
        blocks.append((name, cur, code))
        addr = cur
        cur += len(code)
        return addr

    # pulse lookup wrapper + 10-entry synthetic tail for P=81..90 (1/256-0.9 .. 1/512)
    emit("mp_wrap", """
mp_wrap:
    cmp r1, #0xf6
    bcc.n mp_normal
    subs r1, r1, #0xf6
    adr.w r2, ext_pulse_tbl
    ldrh.w r0, [r2, r1, lsl #1]
    b.w 0x0801742e
mp_normal:
    ldrh.w r0, [r0, r1, lsl #1]
    b.w 0x0801742e
.balign 4
ext_pulse_tbl:
    .hword 21,21,22,22,22,23,23,23,24,24
""")

    # Other rsb #0x50 users: clamp negative index to 0 (same safety fix used by Firmware Lab).
    rsb_sites = []
    for off in range(0, len(raw) - 4, 2):
        h1, h2 = struct.unpack_from("<HH", raw, off)
        if h1 == 0xF1C0 and h2 == 0x0050:
            reg = 0
        elif h1 == 0xF1C1 and h2 == 0x0150:
            reg = 1
        else:
            continue
        va = BASE + off
        if 0 <= MP_SITE - va <= 0x280:
            continue
        rsb_sites.append((va, reg))
    assert len(rsb_sites) == 7, [hex(x[0]) for x in rsb_sites]
    rsb_wrap_addrs = {}
    for idx, (va, reg) in enumerate(rsb_sites):
        a = emit(f"rsb_clamp_{idx}", f"""
rsb_clamp_{idx}:
    cmp r{reg}, #0x50
    bls.n rsb_ok_{idx}
    movs r{reg}, #0x50
rsb_ok_{idx}:
    rsb.w r{reg}, r{reg}, #0x50
    b.w {va + 4:#010x}
""")
        rsb_wrap_addrs[va] = a

    # Normal-colour / red-colour block for fmt_MTX
    mtx_color = emit("mtx_color", """
mtx_color:
    push.w {r0, r1, r2, r3, r12, lr}
    movw r3, #0x0820
    movt r3, #0x2000
    ldrh.w r3, [r3, #0x16]
    cmp r3, #0x100
    bcc.w mtx_normal
    movw r0, #0x0000
    movt r0, #0x00ff
    bl 0x08032f20
    mov r1, r0
    movs r2, #0
    mov r0, r5
    bl 0x080402b4
    movw r0, #0x0000
    movt r0, #0x00ff
    bl 0x08032f20
    mov r1, r0
    movs r2, #0
    mov r0, r4
    bl 0x080402b4
    movw r0, #0x0000
    movt r0, #0x00ff
    bl 0x08032f20
    mov r1, r0
    movs r2, #0
    mov r0, r7
    bl 0x080402b4
    b.w mtx_after
mtx_normal:
    bl 0x08033072
    mov r1, r0
    movs r2, #0
    mov r0, r5
    bl 0x080402b4
    bl 0x08033072
    mov r1, r0
    movs r2, #0
    mov r0, r4
    bl 0x080402b4
    bl 0x08033072
    mov r1, r0
    movs r2, #0
    mov r0, r7
    bl 0x080402b4
mtx_after:
    pop.w {r0, r1, r2, r3, r12, lr}
    b.w 0x08016800
""")

    rx_color = emit("rx_color", """
rx_color:
    push.w {r0, r1, r2, r3, r12, lr}
    movw r3, #0x0820
    movt r3, #0x2000
    ldrh.w r3, [r3, #0x18]
    cmp r3, #0x100
    bcc.w rx_normal
    movw r0, #0x0000
    movt r0, #0x00ff
    bl 0x08032f20
    mov r1, r0
    movs r2, #0
    mov r0, r5
    bl 0x080402b4
    movw r0, #0x0000
    movt r0, #0x00ff
    bl 0x08032f20
    mov r1, r0
    movs r2, #0
    mov r0, r4
    bl 0x080402b4
    movw r0, #0x0000
    movt r0, #0x00ff
    bl 0x08032f20
    mov r1, r0
    movs r2, #0
    mov r0, r6
    bl 0x080402b4
    b.w rx_after
rx_normal:
    bl 0x08033072
    mov r1, r0
    movs r2, #0
    mov r0, r5
    bl 0x080402b4
    bl 0x08033072
    mov r1, r0
    movs r2, #0
    mov r0, r4
    bl 0x080402b4
    bl 0x08033072
    mov r1, r0
    movs r2, #0
    mov r0, r6
    bl 0x080402b4
rx_after:
    pop.w {r0, r1, r2, r3, r12, lr}
    b.w 0x0801734e
""")

    # OFF branches clear the cached denominator so OFF never inherits a red colour.
    off_mtx = emit("off_mtx", """
off_mtx:
    push.w {r0, r1, r2, r3, r12, lr}
    movw r3, #0x0820
    movt r3, #0x2000
    movs r12, #0
    strh.w r12, [r3, #0x16]
    bl 0x0803b02a
    pop.w {r0, r1, r2, r3, r12, lr}
    b.w 0x08016614
""")
    off_rx = emit("off_rx", """
off_rx:
    push.w {r0, r1, r2, r3, r12, lr}
    movw r3, #0x0820
    movt r3, #0x2000
    movs r12, #0
    strh.w r12, [r3, #0x18]
    bl 0x0803b02a
    pop.w {r0, r1, r2, r3, r12, lr}
    b.w 0x080171de
""")

    logo = emit("logo", """
logo_hook:
    push.w {r4, r5, r6, lr}
    movs r0, #0
    bl 0x080494b4
    movw r0, #0x0614
    movt r0, #0x2000
    ldr.w r0, [r0, #0x4c]
    bl 0x0803a240
    mov r4, r0
    mov r0, r4
    movw r1, #0x0c00
    movt r1, #0x080b
    bl 0x0803afb4
    mov r0, r4
    movw r1, #0xcae0
    movt r1, #0x0805
    movs r2, #0
    bl 0x080402cc
    movw r0, #0xe100
    movt r0, #0x00ff
    bl 0x08032f20
    mov r1, r0
    movs r2, #0
    mov r0, r4
    bl 0x080402b4
    mov r0, r4
    movs r1, #2
    movs r2, #0
    movs r3, #24
    bl 0x0803bcd6
    pop.w {r4, r5, r6, lr}
    b.w 0x0804a560
""")

    # Put the cave into the image.
    assert all(b == 0xFF for b in raw[CAVE - BASE:cur - BASE + 32]), "code cave not blank"
    assert cur <= 0x080B4000

    # Helper: assemble one B.W at its source address.
    def bw(va: int, target: int) -> bytes:
        enc, _ = Ks(KS_ARCH_ARM, KS_MODE_THUMB).asm(f"b.w {target:#010x}", addr=va)
        out = bytes(enc)
        assert len(out) == 4, (hex(va), len(out))
        return out

    # hooks into the pulse path
    put(MP_SITE, raw[MP_SITE - BASE:MP_SITE - BASE + 4], bw(MP_SITE, CAVE), "hook M pulse lookup -> mp_wrap")
    for va, reg in rsb_sites:
        put(va, raw[va - BASE:va - BASE + 4], bw(va, rsb_wrap_addrs[va]), "hook rsb50 site -> clamp")

    # colour/OFF/logo hooks
    for va, target, desc in (
        (MTX_COLOR_SITE, mtx_color, "fmt_MTX colour hook"),
        (RX_COLOR_SITE, rx_color, "fmt_RX colour hook"),
        (MTX_OFF_SITE, off_mtx, "fmt_MTX OFF clears denominator"),
        (RX_OFF_SITE, off_rx, "fmt_RX OFF clears denominator"),
        (LOGO_SITE, logo, "lock-screen Nikon label hook"),
    ):
        put(va, raw[va - BASE:va - BASE + 4], bw(va, target), desc)

    # Materialise byte edits on a fresh copy.
    base = bytearray(raw)
    descs: dict[str, int] = {}
    for pos, (val, desc) in edits.items():
        base[BASE * 0 + pos] = val  # pos is a file offset
        descs[desc] = descs.get(desc, 0) + 1

    # code cave
    for name, addr, code in blocks:
        off = addr - BASE
        base[off:off + len(code)] = code
    nikon_off = NIKON_STR_VA - BASE
    assert all(b == 0xFF for b in raw[nikon_off:nikon_off + 6]), "Nikon string cave not blank"
    base[nikon_off:nikon_off + 6] = b"Nikon\x00"
    # pad the rest of the used cave with FF (it already is, but make it deterministic)
    # Only overwrite bytes we claimed; untouched FF remains.
    # Recompute MD5 footer.
    base[FOOTER:FOOTER + 16] = hashlib.md5(base[:FOOTER]).digest()

    outdir = os.path.join(ROOT, "build")
    os.makedirs(outdir, exist_ok=True)

    def write(name: str, data: bytearray) -> str:
        path = os.path.join(outdir, name)
        open(path, "wb").write(data)
        h = hashlib.sha256(data).hexdigest()
        assert len(data) == 688172
        assert data[FOOTER:FOOTER + 16] == hashlib.md5(data[:FOOTER]).digest()
        print(f"{name}: {h}  ({len(data)} B)")
        return h

    print(f"cave: {CAVE:#x}..{cur:#x} ({cur - CAVE} B)")
    write("iT30ProN_V1.02_20pct_512.bin", base)

    # X variant: same + HSS heat-cost table -20 percent.
    x = bytearray(base)
    ORIG_HSS_ROW = [60] * 16 + [80] * 3 + [150] * 3
    LOW_HSS_ROW = [48] * 16 + [64] * 3 + [120] * 3
    for r in range(HSS_ROWS):
        off = HSS_TABLE_VA - BASE + r * HSS_COLS * 2
        row = list(struct.unpack_from("<22H", x, off))
        assert row == ORIG_HSS_ROW, (r, row)
        struct.pack_into("<22H", x, off, *LOW_HSS_ROW)
    x[FOOTER:FOOTER + 16] = hashlib.md5(x[:FOOTER]).digest()
    write("iT30ProN_V1.02_20pct_512_X.bin", x)

    # Emit a map for the report/verifier.
    print("blocks:")
    for name, addr, code in blocks:
        print(f"  {name:14s} @ {addr:#010x}  {len(code):3d} B")
    print(f"simple byte edits: {len(edits)} bytes across {len(set(d for _, d in edits.values()))} patch descriptions")


if __name__ == "__main__":
    main()
