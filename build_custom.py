#!/usr/bin/env python3
"""Build iT30ProN V1.02 community test images.

Features:
  * thermal recovery drain 80 -> 96 (+20%)
  * (X only) HSS heat-cost table 60/80/150 -> 48/64/120 (-20%)
  * M power down to 1/1024 (P=100), on-camera / master TX / receiver
  * step_M_power extended for all three dial/touch step sizes (fixes 1/256 wheel cap)
  * power readout turns red from 1/256 down to 1/1024, including 1/1024 custom display
  * white Nikon wordmark near the top, placed once on LVGL's sys_layer (above
    top_layer and all screens). Page-switch hook shows it on main pages 0..2
    and power-on lock page 11; hides it on menu pages 3..10.
  * Trigger Dist gets a visibly separate third MAX row (value 2): the two
    stock rows are shortened, a third compact button is created, and a
    three-way dot indicator/touch handler selects 0-30m / 1-100m / MAX.
    MAX uses the stock full-power PA branch.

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
from apply_native_ttl_fix import apply_bytes as apply_native_ttl_bytes  # noqa: E402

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
STEP3_UP_SITE = 0x08020352         # step_M_power: cmp r1,#0x51 / bhs (brighten, 1/3 stop)
STEP3_DN_SITE = 0x080203C2         # step_M_power: cmp r1,#0x51 / bhs (darken, 1/3 stop)
STEP3_UP_TBB = 0x08020356          # original 1/3-stop TBB (brighten)
STEP3_DN_TBB = 0x080203CE          # original 1/3-stop TBB (darken)
STEP_TAIL = 0x08020492             # common step_M_power return/clamp tail
MTX_FMT_SITE = 0x080165AC         # fmt_MTX: original rsb.w r0, r0, #0x5a
MTX_FMT_DONE = 0x080166E6         # fmt_MTX handled -> done
MTX_FMT_SMALL = 0x080165B2        # fmt_MTX: fall through after rsb+uxth
TX_FMT_CONT = 0x080171B0          # fmt_RX: after rsb+uxth store
RX_FMT_SITE = 0x080171AA          # fmt_RX: original rsb.w r0, r0, #0x5a
RX_FMT_DONE = 0x080172C4          # fmt_RX handled -> done
MTX_COLOR_SITE = 0x080167E4       # first bl 0x08033072 in fmt_MTX
MTX_OFF_SITE = 0x08016610         # bl 0x0803b02a (format "OFF")
RX_COLOR_SITE = 0x08017332        # first bl 0x08033072 in fmt_RX
RX_OFF_SITE = 0x080171DA          # bl 0x0803b02a (format "OFF")
DEN_MTX = 0x20000820 + 0x16
DEN_RX = 0x20000820 + 0x18
LOGO_SITE = 0x0804A55C            # bl 0x080494b4 near the end of lock-screen build
LOGO_PTR = 0x2001FF40             # unused RAM word: persisted sys_layer label pointer
STEP_LABEL_PTR = 0x2001FF44        # second sys_layer label, only visible in menus
LV_LAYER_SYS = 0x08033444         # lv_disp_get_layer_sys(NULL); drawn above top_layer
PAGE_SET_SITE = 0x0801FA94        # fn_0801fa94(new_page, ...) page switch
PAGE_SET_BODY = 0x0801FA9A        # original push after its r0<12 early-out
PAGE_MAIN_MAX = 2                 # page 0..2: main on-camera / master / receiver pages
PAGE_LOCK = 11                    # page 11: power-on lock screen
LV_ADD_FLAG = 0x0803BB9E
LV_CLEAR_FLAG = 0x0803C4C6
RESET_MAIN_LITERAL = 0x0800C2A4   # holds 0x0800C189 (__main|1)

# Trigger Dist third visible option: value 2 = MAX.  We add one compact third
# row to the Trigger Dist settings page (the two stock rows are shortened),
# and replace only that row's highlight logic.  The settings carousel (STEP)
# remains completely stock; the earlier menu crash came from extending it.
DIST_ADD3_SITE = 0x0804B0D6       # str dot2; ldrb value (end of row build)
DIST_BUILD_SEL_SITE = 0x0804B0DA  # mov.w r1,#1 (start of row highlight code)
DIST_RENDER_SEL_SITE = 0x08016A2A # ldrb r0,[r5] (render-time highlight start)
DIST_CLICK1_SITE = 0x0801E060     # movs r0,#1; strb r0,[r1]
DIST_CLICK2_SITE = 0x0801E07C     # movs r0,#0; strb r0,[r1]
DIST_CLICK_DONE = 0x0801E090      # common handler cleanup
PA_DIST_SITE = 0x0801B336         # ldr r0,table; ldr r1,rf_state
PA_DIST_BRANCH = 0x0801B33A       # stock cbz r5,full
PA_DIST_FULL = 0x0801B368         # full/0-30m PA branch target
RF_STATE = 0x20000394
DIST_BTN3_PTR = 0x2001FF48
DIST_LBL3_PTR = 0x2001FF4C
DIST_DOT3_PTR = 0x2001FF50
DIST_ROW = 0x200016B4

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
FONT_33 = 0x080664D4             # narrower digits font used by Firmware Lab for "1024"

NIKON_FONT = 0x0805CAE0           # 24 px menu font (Latin glyphs available)
NIKON_COLOR = 0x00FFFFFF          # white
STR_BASE = 0x080B2000             # fixed string area in the unused FF cave
NIKON_STR_VA = STR_BASE + 0x00
STR_1024 = STR_BASE + 0x10
STR_1 = STR_BASE + 0x18
STR_SLASH = STR_BASE + 0x1A
STR_PLUS = STR_BASE + 0x1C
STR_0D = STR_BASE + 0x24
STR_EMPTY = STR_BASE + 0x2C
STR_MAX = STR_BASE + 0x30
STR_STEP03 = STR_BASE + 0x40
STR_STEP01 = STR_BASE + 0x50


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

    # ------------------------------------------------------ 2. M 1/128 -> 1/1024 clamps
    # 2a. UI slider/decrement/validation sites, same scan as Firmware Lab capped at 0x64.
    MAP = {0x46: 0x64, 0x47: 0x65, 0x15: 0x1E}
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
    put(0x08048690, bytes.fromhex("4ff0150a"), bytes.fromhex("4ff01e0a"), "slider 0.3EV ceiling 0x15->0x1E")
    put(0x08048A44, b"\x47\x22", b"\x65\x22", "TX progress range 0x47->0x65")
    # touch/press power-decrement clamps in first 16 KiB (0x46 29 ... 0x46 20 pattern)
    pos = 0
    while True:
        p = raw.find(b"\x46\x29", pos, 0x4000)
        if p < 0:
            break
        if raw[p + 4:p + 6] == b"\x46\x20":
            put(BASE + p, b"\x46\x29", b"\x64\x29", "step-down clamp cmp 0x46->0x64")
            put(BASE + p + 4, b"\x46\x20", b"\x64\x20", "step-down clamp mov 0x46->0x64")
        pos = p + 2
    # cl46_sites function leftovers
    put(0x0801498C, bytes.fromhex("462884bf4620"), bytes.fromhex("642884bf6420"), "M step clamp block")
    put(0x080149C6, bytes.fromhex("46288cbf4620"), bytes.fromhex("64288cbf6420"),
        "M step clamp block (second path, 1/3 step)")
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
            put(BASE + m2, b"\x46\x22", b"\x64\x22", "period clamp mov r2,0x46->0x64")
            put(BASE + p, b"\x46\x28", b"\x64\x28", "period clamp cmp r0,0x46->0x64")
        pos = p + 2
    put(0x080163C6, b"\x46\x25", b"\x64\x25", "period clamp mov r5,0x46->0x64")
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
                    put(va, raw[off:off + 4], struct.pack("<HH", hw, (hw2 & 0xFF00) | 0x64),
                        f"{tag}: mov.w #0x46->0x64")
                elif (hw & 0xFFF0) == 0xF1B0 and hw2 in (0x0F46, 0x0F15):
                    imm = hw2 & 0xFF
                    nimm = 0x64 if imm == 0x46 else 0x1E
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
    put(0x0804868C, bytes.fromhex("4ff04608"), bytes.fromhex("4ff06408"), "slider sync M #0x46->0x64")
    put(0x08018F82, b"\x46\x2b", b"\x64\x2b", "EEPROM power clamp cmp 0x46->0x64")
    put(0x080217A6, bytes.fromhex("462828bf4620"), bytes.fromhex("642828bf6420"), "TCM lower clamp")
    put(0x08016560, b"\x46\x28", b"\x64\x28", "fmt_MTX entry power clamp")
    put(0x0801716C, b"\x46\x28", b"\x64\x28", "fmt_RX entry power clamp")
    put(0x08016568, b"\x46\x20", b"\x64\x20", "fmt_MTX entry clamp fallback 0x46->0x64")
    put(0x08017174, b"\x46\x20", b"\x64\x20", "fmt_RX entry clamp fallback 0x46->0x64")
    # fmt_MTX/M-power is used for M-mode power; always keep the fractional
    # dB denominator display.  settings[0xC]=1 selects a %d.%d decimal
    # (exposure-style) display in stock and made 0.1-step M look like TTL EV.
    # Make the stock branch at 0x0801666C unconditional to the fractional path.
    put(0x0801666C, raw[0x0801666C - BASE:0x0801666C - BASE + 2], b"\x1f\xe0",
        "fmt_MTX: M power always uses fractional display, ignore display-mode decimal branch")
    for va in (0x080163EA, 0x08016410, 0x0801641C, 0x080204B0, 0x080204BA):
        put(va, b"\x46\x29", b"\x64\x29", "power validation clamp 0x46->0x64")
    # RF 0xA9 receive path: allow M_pwr up to 0x64 in both normal routes.
    put(0x0801B820, b"\x46\x2a", b"\x64\x2a", "RF0xA9 RX upper clamp #1")
    put(0x0801B828, b"\x46\x22", b"\x64\x22", "RF0xA9 RX clamp #1")
    put(0x0801B832, b"\x46\x2a", b"\x64\x2a", "RF0xA9 RX upper clamp #2")
    put(0x0801B83E, b"\x46\x22", b"\x64\x22", "RF0xA9 RX clamp #2")

    # 2c. Rotary dial and every other caller of step_M_power (0x08020320).
    #     The stock routine has its own 0x50 caps in the 0.1-step and 1.0-step
    #     directions, so touch could reach the extension while the wheel could not.
    put(0x080203B8, bytes.fromhex("502938bf"), bytes.fromhex("642938bf"),
        "step_M_power 0.1-step darken cap 0x50(1/256) -> 0x64(1/1024)")
    put(0x08020484, bytes.fromhex("462998bf"), bytes.fromhex("642998bf"),
        "step_M_power 1.0-step darken threshold 0x46 -> 0x64")
    put(0x08020490, bytes.fromhex("50210d48"), bytes.fromhex("64210d48"),
        "step_M_power 1.0-step darken fallback 0x50 -> 0x64")
    put(0x080204C2, bytes.fromhex("46210846"), bytes.fromhex("64210846"),
        "step_M_power final clamp fallback 0x46 -> 0x64")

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

    # pulse lookup wrapper + 20-entry synthetic tail for P=81..100 (1/256-0.9 .. 1/1024)
    emit("mp_wrap", """
mp_wrap:
    cmp r1, #0xec
    bcc.n mp_normal
    subs r1, r1, #0xec
    adr.w r2, ext_pulse_tbl
    ldrh.w r0, [r2, r1, lsl #1]
    b.w 0x0801742e
mp_normal:
    ldrh.w r0, [r0, r1, lsl #1]
    b.w 0x0801742e
.balign 4
ext_pulse_tbl:
    .hword 16,16,17,17,18,18,19,19,20,20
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

    # ------------------------------------------------- 1/3-stop dial extension
    # step_M_power holds the only remaining stock 0x50 caps and also uses
    # TBB tables that stop at pwr=0x50. 0.1-step and 1.0-step are patched in
    # place above; the two 1/3-stop branches are extended here. Low values
    # (<0x50 for brighten, <0x50 for darken) still execute the original TBB.
    # High values follow the same 1/3-stop grid the stock table uses:
    # ..., 70, 73, 77, 80, 83, 87, 90, 93, 97, 100.
    step3_up = emit("step3_up_ext", """
step3_up_ext:
    cmp r1, #0x50
    bhi.w step3_up_high
    b.w 0x08020356
step3_up_high:
    cmp r1, #0x53
    bls.n step3_up_80
    cmp r1, #0x57
    bls.n step3_up_83
    cmp r1, #0x5a
    bls.n step3_up_87
    cmp r1, #0x5d
    bls.n step3_up_90
    cmp r1, #0x61
    bls.n step3_up_93
    movs r1, #0x61
    b.n step3_up_ret
step3_up_80:
    movs r1, #0x50
    b.n step3_up_ret
step3_up_83:
    movs r1, #0x53
    b.n step3_up_ret
step3_up_87:
    movs r1, #0x57
    b.n step3_up_ret
step3_up_90:
    movs r1, #0x5a
    b.n step3_up_ret
step3_up_93:
    movs r1, #0x5d
step3_up_ret:
    b.w 0x08020492
""")

    step3_dn = emit("step3_dn_ext", """
step3_dn_ext:
    cmp r1, #0x50
    bhs.w step3_dn_high
    b.w 0x080203ce
step3_dn_high:
    cmp r1, #0x53
    blo.n step3_dn_83
    cmp r1, #0x57
    blo.n step3_dn_87
    cmp r1, #0x5a
    blo.n step3_dn_90
    cmp r1, #0x5d
    blo.n step3_dn_93
    cmp r1, #0x61
    blo.n step3_dn_97
    movs r1, #0x64
    b.n step3_dn_ret
step3_dn_83:
    movs r1, #0x53
    b.n step3_dn_ret
step3_dn_87:
    movs r1, #0x57
    b.n step3_dn_ret
step3_dn_90:
    movs r1, #0x5a
    b.n step3_dn_ret
step3_dn_93:
    movs r1, #0x5d
    b.n step3_dn_ret
step3_dn_97:
    movs r1, #0x61
step3_dn_ret:
    b.w 0x08020492
""")

    # --------------------------------------------------------- 1/1024 display
    # Stock formatter only has TBB branches for 1/1..1/512. For P>0x5A (91..100)
    # borrow Firmware Lab's display strategy: denominator "1024" in FONT_33,
    # numerator "1", slash "/", and "+0.x" (1/3-step UI) or "0.x" (0.1-step UI).
    fmt1024_mtx = emit("fmt1024_mtx", """
fmt1024_mtx:
    cmp r0, #0x5a
    bhi.w fmt1024_mtx_ext
    rsb.w r0, r0, #0x5a
    uxth r0, r0
    b.w 0x080165b2
fmt1024_mtx_ext:
    push.w {r0, r1, r2, r3, r12, lr}
    movw r0, #0x0ed4
    movt r0, #0x2000
    ldrb r3, [r0, #0xc]
    ldrb r2, [r8]
    rsb.w r2, r2, #0x64
    cmp r3, r3
    bne.w fmt1024_mtx_dec
    mov r0, r4
    movw r1, #0x64d4
    movt r1, #0x0806
    movs r2, #0
    bl 0x080402cc
    mov r0, r4
    movw r1, #0x2010
    movt r1, #0x080b
    bl 0x0803afb4
    mov r0, r7
    movw r1, #0x2018
    movt r1, #0x080b
    bl 0x0803afb4
    mov r0, r5
    movw r1, #0x201a
    movt r1, #0x080b
    bl 0x0803afb4
    ldrb r2, [r8]
    rsb.w r2, r2, #0x64
    cmp r2, #0
    bne.w fmt1024_mtx_frac
    mov r0, r6
    movw r1, #0x202c
    movt r1, #0x080b
    bl 0x0803afb4
    b.w fmt1024_mtx_done
fmt1024_mtx_frac:
    mov r0, r6
    movw r1, #0x201c
    movt r1, #0x080b
    bl 0x0803b02a
    b.w fmt1024_mtx_done
fmt1024_mtx_dec:
    mov r0, r4
    movw r1, #0x2024
    movt r1, #0x080b
    bl 0x0803b02a
    mov r0, r7
    movw r1, #0x202c
    movt r1, #0x080b
    bl 0x0803afb4
    mov r0, r5
    movw r1, #0x202c
    movt r1, #0x080b
    bl 0x0803afb4
    mov r0, r6
    movw r1, #0x202c
    movt r1, #0x080b
    bl 0x0803afb4
fmt1024_mtx_done:
    movw r3, #0x0820
    movt r3, #0x2000
    movw r0, #0x0400
    strh.w r0, [r3, #0x16]
    pop.w {r0, r1, r2, r3, r12, lr}
    b.w 0x080166e6
""")

    fmt1024_rx = emit("fmt1024_rx", """
fmt1024_rx:
    cmp r0, #0x5a
    bhi.w fmt1024_rx_ext
    rsb.w r0, r0, #0x5a
    uxth r0, r0
    b.w 0x080171b0
fmt1024_rx_ext:
    push.w {r0, r1, r2, r3, r12, lr}
    movw r0, #0x0ed4
    movt r0, #0x2000
    ldrb r3, [r0, #0xc]
    ldrb r2, [r7]
    rsb.w r2, r2, #0x64
    cmp r3, #0
    bne.w fmt1024_rx_dec
    mov r0, r4
    movw r1, #0x64d4
    movt r1, #0x0806
    movs r2, #0
    bl 0x080402cc
    mov r0, r4
    movw r1, #0x2010
    movt r1, #0x080b
    bl 0x0803afb4
    mov r0, r6
    movw r1, #0x2018
    movt r1, #0x080b
    bl 0x0803afb4
    mov r0, r5
    movw r1, #0x201a
    movt r1, #0x080b
    bl 0x0803afb4
    ldrb r2, [r7]
    rsb.w r2, r2, #0x64
    cmp r2, #0
    bne.w fmt1024_rx_frac
    mov r0, r8
    movw r1, #0x202c
    movt r1, #0x080b
    bl 0x0803afb4
    b.w fmt1024_rx_done
fmt1024_rx_frac:
    mov r0, r8
    movw r1, #0x201c
    movt r1, #0x080b
    bl 0x0803b02a
    b.w fmt1024_rx_done
fmt1024_rx_dec:
    mov r0, r4
    movw r1, #0x2024
    movt r1, #0x080b
    bl 0x0803b02a
    mov r0, r6
    movw r1, #0x202c
    movt r1, #0x080b
    bl 0x0803afb4
    mov r0, r5
    movw r1, #0x202c
    movt r1, #0x080b
    bl 0x0803afb4
    mov r0, r8
    movw r1, #0x202c
    movt r1, #0x080b
    bl 0x0803afb4
fmt1024_rx_done:
    movw r3, #0x0820
    movt r3, #0x2000
    movw r0, #0x0400
    strh.w r0, [r3, #0x18]
    pop.w {r0, r1, r2, r3, r12, lr}
    b.w 0x080172c4
""")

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
    movw r0, #0x0000
    movt r0, #0x00ff
    bl 0x08032f20
    mov r1, r0
    movs r2, #0
    mov r0, r6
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
    bl 0x08033072
    mov r1, r0
    movs r2, #0
    mov r0, r6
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
    movw r0, #0x0000
    movt r0, #0x00ff
    bl 0x08032f20
    mov r1, r0
    movs r2, #0
    mov r0, r8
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
    bl 0x08033072
    mov r1, r0
    movs r2, #0
    mov r0, r8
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

    step_cb = emit("step_toggle_cb", """
step_toggle_cb:
    push.w {r4, lr}
    mov r4, r0
    bl 0x08037cd4
    cmp r0, #4
    bne.n step_cb_done
    movw r1, #0x061b
    movt r1, #0x2000
    ldrb r1, [r1]
    cmp r1, #3
    blo.n step_cb_done
    cmp r1, #0xa
    bhi.n step_cb_done
    movw r1, #0x009e
    movt r1, #0x2000
    ldrb r2, [r1]
    eor.w r2, r2, #1
    strb r2, [r1]
    movw r0, #0xff44
    movt r0, #0x2001
    ldr r0, [r0]
    cmp r2, #0
    beq.n step_cb01
    movw r1, #0x2040
    movt r1, #0x080b
    b.n step_cb_set
step_cb01:
    movw r1, #0x2050
    movt r1, #0x080b
step_cb_set:
    bl 0x0803afb4
step_cb_done:
    pop.w {r4, pc}
""")

    logo_src = """
logo_hook:
    push.w {r4, r5, r6, lr}
    movs r0, #0
    bl 0x080494b4
    movw r4, #0xff40
    movt r4, #0x2001
    ldr r5, [r4]
    cmp r5, #0
    bne.n logo_show
    movs r0, #0
    bl 0x08033444
    bl 0x0803a240
    mov r5, r0
    str r5, [r4]
    mov r0, r5
    movw r1, #0x2000
    movt r1, #0x080b
    bl 0x0803afb4
    mov r0, r5
    movw r1, #0xcae0
    movt r1, #0x0805
    movs r2, #0
    bl 0x080402cc
    movw r0, #0xffff
    movt r0, #0x00ff
    bl 0x08032f20
    mov r1, r0
    movs r2, #0
    mov r0, r5
    bl 0x080402b4
    mov r0, r5
    movs r1, #2
    movs r2, #0
    movs r3, #4
    bl 0x0803bcd6
    movs r0, #0
    bl 0x08033444
    bl 0x0803a240
    mov r6, r0
    str r6, [r4, #4]
    movw r0, #0x009e
    movt r0, #0x2000
    ldrb r0, [r0]
    cmp r0, #0
    beq.n logo_step01
    movw r1, #0x2040
    movt r1, #0x080b
    b.n logo_step_set
logo_step01:
    movw r1, #0x2050
    movt r1, #0x080b
logo_step_set:
    mov r0, r6
    bl 0x0803afb4
    mov r0, r6
    movw r1, #0xcae0
    movt r1, #0x0805
    movs r2, #0
    bl 0x080402cc
    movw r0, #0xffff
    movt r0, #0x00ff
    bl 0x08032f20
    mov r1, r0
    movs r2, #0
    mov r0, r6
    bl 0x080402b4
    mov r0, r6
    movs r1, #3
    mvn r2, #3
    movs r3, #2
    bl 0x0803bcd6
    mov r0, r6
    movs r1, #2
    bl 0x0803bb9e
    mov r0, r6
    movw r1, #__STEP_CB_LOW__
    movt r1, #__STEP_CB_HIGH__
    movs r2, #0
    movs r3, #0
    bl 0x0803bb00
    mov r0, r6
    movs r1, #1
    bl 0x0803bb9e
logo_show:
    mov r0, r5
    movs r1, #1
    bl 0x0803c4c6
logo_done:
    pop.w {r4, r5, r6, lr}
    b.w 0x0804a560
"""
    logo_src = (logo_src
                .replace("__STEP_CB_LOW__", hex((step_cb | 1) & 0xFFFF))
                .replace("__STEP_CB_HIGH__", hex((step_cb | 1) >> 16)))
    logo = emit("logo", logo_src)

    page_set = emit("page_set_hook", """
page_set_hook:
    cmp r0, #0xc
    bhs.w page_set_early_out
    push.w {r0, r1, r2, r3, r4, r5, r12, lr}
    movw r3, #0xff40
    movt r3, #0x2001
    ldr r3, [r3]
    movw r4, #0xff44
    movt r4, #0x2001
    ldr r4, [r4]
    cbz r3, page_set_done
    cmp r0, #2
    bls.w page_set_logo
    cmp r0, #0xb
    beq.w page_set_logo
    mov r0, r3
    movs r1, #1
    bl 0x0803bb9e
    cbz r4, page_set_done
    mov r0, r4
    movs r1, #1
    bl 0x0803c4c6
    b.n page_set_done
page_set_logo:
    mov r0, r3
    movs r1, #1
    bl 0x0803c4c6
    cbz r4, page_set_done
    mov r0, r4
    movs r1, #1
    bl 0x0803bb9e
page_set_done:
    pop.w {r0, r1, r2, r3, r4, r5, r12, lr}
    b.w 0x0801fa9a
page_set_early_out:
    bx lr
""")

    # --------------------------------------------- Trigger Dist MAX (value 2)
    # No carousel/settings-list changes in this build.  The two stock option
    # rows are shortened, and a third full-width MAX button is added on the
    # same Trigger Dist row page so all three choices are visible at once.
    dist_cb = emit("dist_third_cb", """
dist_third_cb:
    push.w {r4, lr}
    mov r4, r0
    bl 0x08037cd4
    cmp r0, #4
    bne.n dist_cb_done
    movw r1, #0x0616
    movt r1, #0x2000
    ldrb r1, [r1]
    cmp r1, #0
    bne.n dist_cb_done
    movw r0, #0x0ed4
    movt r0, #0x2000
    movs r1, #2
    strb r1, [r0]
    bl 0x080169a4
dist_cb_done:
    pop.w {r4, pc}
""")

    dist_add_third = emit("dist_add_third", f"""
dist_add_third:
    str r0, [r5, #0x18]
    push.w {{r4, lr}}
    sub sp, #16
    movw r0, #0x0134
    str r0, [sp]
    movs r0, #0x28
    str r0, [sp, #4]
    movs r0, #1
    str r0, [sp, #8]
    ldr.w r0, [r4, #0x70]
    movs r1, #2
    movs r2, #0
    movs r3, #0x80
    bl 0x08046620
    movw r1, #0xff48
    movt r1, #0x2001
    str r0, [r1]
    movs r2, #0
    movs r3, #0
    movw r1, #{(dist_cb | 1) & 0xffff:#x}
    movt r1, #{(dist_cb | 1) >> 16:#x}
    bl 0x0803bb00
    bl 0x0803301e
    str r0, [sp]
    movw r0, #0x2030
    movt r0, #0x080b
    str r0, [sp, #8]
    ldrh r0, [sp]
    strh r0, [sp, #4]
    movw r0, #0xcae0
    movt r0, #0x0805
    str r0, [sp]
    movs r1, #7
    movs r2, #0xd
    movs r3, #0
    movw r0, #0xff48
    movt r0, #0x2001
    ldr r0, [r0]
    bl 0x08046950
    movw r1, #0xff4c
    movt r1, #0x2001
    str r0, [r1]
    bl 0x0803301e
    str r0, [sp]
    movw r0, #0xb1b0
    movt r0, #0x0804
    str r0, [sp, #8]
    ldrh r0, [sp]
    strh r0, [sp, #4]
    movw r0, #0x25c0
    movt r0, #0x0807
    str r0, [sp]
    movs r1, #8
    mvn r2, #0x15
    movs r3, #0
    movw r0, #0xff48
    movt r0, #0x2001
    ldr r0, [r0]
    bl 0x08046950
    movw r1, #0xff50
    movt r1, #0x2001
    str r0, [r1]
    add sp, #16
    pop.w {{r4, lr}}
    b.w 0x0804b0da
""")

    dist_apply_dots = emit("dist_apply_dots", """
dist_apply_dots:
    push.w {r4, r5, r6, lr}
    mov r4, r0
    ldr.w r0, [r4, #0xc]
    movs r1, #1
    bl 0x0803bb9e
    ldr.w r0, [r4, #0x18]
    movs r1, #1
    bl 0x0803bb9e
    movw r0, #0xff50
    movt r0, #0x2001
    ldr r0, [r0]
    cmp r0, #0
    beq.n dist_dots_no3
    movs r1, #1
    bl 0x0803bb9e
dist_dots_no3:
    movw r1, #0x0ed4
    movt r1, #0x2000
    ldrb r1, [r1]
    cmp r1, #1
    bne.n dist_dots_not1
    ldr.w r0, [r4, #0xc]
    movs r1, #1
    bl 0x0803c4c6
    b.n dist_dots_done
dist_dots_not1:
    cmp r1, #2
    bne.n dist_dots_second
    movw r0, #0xff50
    movt r0, #0x2001
    ldr r0, [r0]
    movs r1, #1
    bl 0x0803c4c6
    b.n dist_dots_done
dist_dots_second:
    ldr.w r0, [r4, #0x18]
    movs r1, #1
    bl 0x0803c4c6
dist_dots_done:
    pop.w {r4, r5, r6, pc}
""")

    dist_render_sel = emit("dist_render_select", f"""
dist_render_select:
    mov r0, r4
    bl {dist_apply_dots:#x}
    pop.w {{r4, r5, r6, pc}}
""")

    dist_build_sel = emit("dist_build_select", f"""
dist_build_select:
    mov r0, r5
    bl {dist_apply_dots:#x}
    b.w 0x0804bafa
""")

    dist_click1 = emit("dist_click1_hook", """
dist_click1_hook:
    movs r0, #1
    strb r0, [r1]
    bl 0x080169a4
    b.w 0x0801e090
""")

    dist_click2 = emit("dist_click2_hook", """
dist_click2_hook:
    movs r0, #0
    strb r0, [r1]
    bl 0x080169a4
    b.w 0x0801e090
""")

    pa_dist = emit("pa_dist_hook", """
pa_dist_hook:
    cmp r5, #2
    beq.n pa_dist_max
    movw r0, #0xfcaa
    movt r0, #0x0804
    movw r1, #0x0394
    movt r1, #0x2000
    b.w 0x0801b33a
pa_dist_max:
    movw r0, #0xfcaa
    movt r0, #0x0804
    movw r1, #0x0394
    movt r1, #0x2000
    b.w 0x0801b368
""")

    boot_init = emit("boot_init", """
boot_init:
    movw r0, #0xff40
    movt r0, #0x2001
    movs r1, #0
    str r1, [r0]
    str r1, [r0, #4]
    b.w 0x0800c188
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
        (STEP3_UP_SITE, step3_up, "step_M_power 1/3-step brighten extension"),
        (STEP3_DN_SITE, step3_dn, "step_M_power 1/3-step darken extension"),
        (MTX_FMT_SITE, fmt1024_mtx, "fmt_MTX 1/1024 formatter"),
        (RX_FMT_SITE, fmt1024_rx, "fmt_RX 1/1024 formatter"),
        (MTX_COLOR_SITE, mtx_color, "fmt_MTX colour hook"),
        (RX_COLOR_SITE, rx_color, "fmt_RX colour hook"),
        (MTX_OFF_SITE, off_mtx, "fmt_MTX OFF clears denominator"),
        (RX_OFF_SITE, off_rx, "fmt_RX OFF clears denominator"),
        (PAGE_SET_SITE, page_set, "page switch hook -> hide logo on menu pages"),
        (LOGO_SITE, logo, "lock-screen Nikon label hook"),
    ):
        put(va, raw[va - BASE:va - BASE + 4], bw(va, target), desc)

    # Trigger Dist MAX: visible third row, three-way highlight, touch/PA only
    # (the settings carousel remains byte-for-byte stock).
    for va, target, desc in (
        (DIST_ADD3_SITE, dist_add_third, "Trigger Dist: build compact third MAX row"),
        (DIST_BUILD_SEL_SITE, dist_build_sel, "Trigger Dist: page-build three-way dot selection"),
        (DIST_RENDER_SEL_SITE, dist_render_sel, "Trigger Dist: render-time three-way dot selection"),
        (DIST_CLICK1_SITE, dist_click1, "Trigger Dist: option1 click sets 0-30m + refresh"),
        (DIST_CLICK2_SITE, dist_click2, "Trigger Dist: option2 click sets 1-100m + refresh"),
        (PA_DIST_SITE, pa_dist, "PA setter: MAX uses stock full-power branch"),
    ):
        put(va, raw[va - BASE:va - BASE + 4], bw(va, target), desc)
    put(0x0804AFF4, raw[0x0804AFF4 - BASE:0x0804AFF4 - BASE + 2], b"\x28\x26",
        "Trigger Dist: shorten option row height 0x34 -> 0x28")
    put(0x0804B074, raw[0x0804B074 - BASE:0x0804B074 - BASE + 2], b"\x54\x23",
        "Trigger Dist: move option2 row y=0x61 -> 0x54")
    put(RESET_MAIN_LITERAL, b32(0x0800C189), b32(boot_init | 1),
        "reset vector -> boot_init clears persistent-logo flag, then __main")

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
    assert cur <= STR_BASE, (hex(cur), hex(STR_BASE))
    strings = {
        NIKON_STR_VA: b"Nikon\x00",
        STR_1024: b"1024\x00",
        STR_1: b"1\x00",
        STR_SLASH: b"/\x00",
        STR_PLUS: b"+0.%d\x00",
        STR_0D: b"0.%d\x00",
        STR_EMPTY: b"\x00",
        STR_MAX: b"MAX\x00",
        STR_STEP03: b"STEP 0.3\x00",
        STR_STEP01: b"STEP 0.1\x00",
    }
    for va, payload in strings.items():
        off = va - BASE
        assert all(b == 0xFF for b in raw[off:off + len(payload)]), ("string cave not blank", hex(va))
        base[off:off + len(payload)] = payload
    # pad the rest of the used cave with FF (it already is, but make it deterministic)
    # Only overwrite bytes we claimed; untouched FF remains.
    # Overlay the validated Firmware Lab native-TTL fixes (Nikon local TTL
    # saturation + master TX frames).  This is now part of the build baseline:
    # every future custom image keeps the TTL fix.
    base = bytearray(apply_native_ttl_bytes(bytes(base)))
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
    write("iT30ProN_V1.02_20pct_1024.bin", base)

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
    write("iT30ProN_V1.02_20pct_1024_X.bin", x)

    # Emit a map for the report/verifier.
    print("blocks:")
    for name, addr, code in blocks:
        print(f"  {name:14s} @ {addr:#010x}  {len(code):3d} B")
    print(f"simple byte edits: {len(edits)} bytes across {len(set(d for _, d in edits.values()))} patch descriptions")


if __name__ == "__main__":
    main()
