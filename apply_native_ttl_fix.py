#!/usr/bin/env python3
"""Overlay Firmware Lab's minimal iT30ProN native-TTL fixes on an already built
custom image, then recompute the MD5 footer.  It only writes into verified
original byte patterns plus the free 0x080A8000 cave; it refuses conflicts."""
from __future__ import annotations

import hashlib
import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
GFL = ROOT / "vendor"
sys.path.insert(0, str(GFL))
nttl = importlib.import_module("speedlite_cm4_native_ttl")

BASE = 0x0800C000
FOOTER = 0xA8000


def apply_bytes(data: bytes) -> bytes:
    b = bytes(data)
    assert len(b) == 688172
    patches, syms = nttl.plan_patches("it30pron", BASE)
    assert len(patches) == 6, len(patches)
    for va, old, new, desc in patches:
        off = va - BASE
        assert len(old) == len(new), desc
        cur = b[off:off + len(old)]
        assert cur == old, (hex(va), desc, cur.hex(), old.hex())
        b = b[:off] + new + b[off + len(new):]
    return b[:FOOTER] + hashlib.md5(b[:FOOTER]).digest() + b[FOOTER + 16:]


def apply_one(src: Path, dst: Path) -> str:
    b = apply_bytes(src.read_bytes())
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(b)
    return hashlib.sha256(b).hexdigest()


def main() -> None:
    outdir = ROOT / "build_test_ttlfix"
    for src_name, dst_name in (
        ("iT30ProN_V1.02_20pct_1024.bin", "iT30ProN_V1.02_TTLFIX_test.bin"),
        ("iT30ProN_V1.02_20pct_1024_X.bin", "iT30ProN_V1.02_TTLFIX_test_X.bin"),
    ):
        src = ROOT / "build" / src_name
        dst = outdir / dst_name
        print(dst_name, apply_one(src, dst))


if __name__ == "__main__":
    main()
