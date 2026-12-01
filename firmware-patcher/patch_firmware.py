"""Patch an official FNIRSI LCR-P1 application image so that every text, unit and
number drawn on the LCD is also sent to the USB-C serial port (USART1 through
the CH340, 115200 8N1).

The patcher finds everything it needs by content, never by fixed address, so it
works on new official versions as long as the pieces below are unchanged:

  - the six LCD draw routines (masked byte signatures, BL offsets ignored),
  - printf and its USART1 fputc,
  - the "=====Check Pin=====" debug banner (its space holds the shared tail),
  - the calibration save routine (gives the calibration address, i.e. the
    end of the free space after the image),
  - the GBK glyph table (fallback stub space when that free space is too
    small, as on v1.2.0: the Chinese-UI glyphs the English UI never draws),
  - the Keil reset handler (gives the load address and SystemInit),
  - main (found by its "movs r0,#0xE1; lsls r0,#9" = 115200 constant).

Each item must match exactly once. Then the patched image is emulated next to
the original (Unicorn, Cortex-M): boot to main, then every hooked routine is run
to completion in both images. Registers, stack, LCD peripheral writes and the
UART output are compared. The output file is written only if all checks pass.

Output protocol (one line per draw call):
    S<text>            lcd_show_string and the two GBK unit/label routines
    N<decimal>         lcd_show_num(x, y, uint value, ...)
    F<hex>,<digits>    lcd_show_float(x, y, float bits, digits, ...): screen shows trunc(v*100), 2 decimals
    G<hex>,<digits>    lcd_show_float_b(x, y, float bits, digits, ...): screen shows trunc(v*10), 1 decimal

Usage:
    uv run --no-project --with unicorn --with capstone python patch_firmware.py <official.bin> [-o out.bin]
"""
import argparse
import hashlib
import struct
import sys
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent

# --------------------------------------------------------------------------- signatures
# Derived from v1.1.0; '??' covers Thumb BL instructions, whose offsets change when code moves.
SIGNATURES = {
    "lcd_show_string": "ffb583b00d9f144605467e080ce00c990e98019700910290",
    "gbk_string_cf0": "ffb583b0144605460e9f0d9e0de00c2e0ed10c986946c1c1",
    "gbk_string_bcc": "ffb583b0144605460e9f0d9e1ce07f2a0ed90c2e1bd10c98",
    "lcd_show_num": "ffb585b00020109f1d467e080446039035e0281b401ec1b2",
    "lcd_show_float": "ffb585b0109f1d467e0824491046????????????????80b20390012d01d0022d",
    "lcd_show_float_b": "ffb585b0109f1d467e0824491046????????????????80b20390012d00d10225",
    "printf": "0fb410b503a9044b044a0298????????10bc08bc04b01847",
    "fputc_usart1": "70b5074d0446c1b22846????????80212846????????0028",
    "calibration_save": "10b508490648086004220748????????054810220549001d",
}

# Hooked routine -> stub kind (stubs are shared by routines with the same displaced bytes).
HOOKS = {
    "lcd_show_string": "str",
    "gbk_string_cf0": "gbk",
    "gbk_string_bcc": "gbk",
    "lcd_show_num": "num",
    "lcd_show_float": "flt",
    "lcd_show_float_b": "fltb",
}
# Stub kind -> (displaced bytes 2..5 of the prologue, printf format kind)
STUBS = {
    "str": (bytes.fromhex("83b00d9f"), "S"),   # sub sp,#12 ; ldr r7,[sp,#0x34]
    "gbk": (bytes.fromhex("83b01446"), "S"),   # sub sp,#12 ; mov r4,r2
    "num": (bytes.fromhex("85b00020"), "N"),   # sub sp,#20 ; movs r0,#0
    "flt": (bytes.fromhex("85b0109f"), "F"),   # sub sp,#20 ; ldr r7,[sp,#0x40]
    # Same prologue as "flt", but lcd_show_float_b scales by 10 (1 decimal) instead of
    # 100 (2 decimals), so it needs its own tag. Its format lives in the cave.
    "fltb": (bytes.fromhex("85b0109f"), "G"),
}
FORMATS = {"S": b"S%s\n\0", "N": b"N%d\n\0", "F": b"F%x,%d\n\0", "G": b"G%x,%d\n\0"}
BANNER_KINDS = ("S", "N", "F")   # entries + formats in the banner area; "G" is in the cave

BANNER_TEXT = b"=" * 15 + b"Check Pin" + b"=" * 15 + b"\n\0"
KEIL_RESET = bytes.fromhex("0448804704480047")   # ldr r0,=SystemInit; blx r0; ldr r0,=__main; bx r0
BAUD_115200 = bytes.fromhex("e1204002")          # movs r0,#0xE1 ; lsls r0,r0,#9
CAL_MAGIC = 0x4B6E4564
FLASH_START, FLASH_END = 0x08000000, 0x08010000
USART1 = 0x40013800
LCD_SPI_SR = 0x40012008

PUSH_R0_R4_LR = struct.pack("<H", 0xB51F)
POP_R0_R4_PC = struct.pack("<H", 0xBD1F)
NOP = struct.pack("<H", 0x46C0)  # mov r8, r8


class PatchError(Exception):
    pass


# --------------------------------------------------------------------------- Thumb helpers
def bl(src, dst):
    off = dst - (src + 4)
    assert -(1 << 24) <= off < (1 << 24) and off % 2 == 0, hex(off)
    off &= (1 << 25) - 1
    s, i1, i2 = (off >> 24) & 1, (off >> 23) & 1, (off >> 22) & 1
    j1, j2 = (1 - i1) ^ s, (1 - i2) ^ s
    h1 = 0xF000 | (s << 10) | ((off >> 12) & 0x3FF)
    h2 = 0xD000 | (j1 << 13) | (j2 << 11) | ((off >> 1) & 0x7FF)
    return struct.pack("<HH", h1, h2)


def bl_target(data, src_off, base):
    h1, h2 = struct.unpack_from("<HH", data, src_off)
    if h1 & 0xF800 != 0xF000 or h2 & 0xD000 != 0xD000:
        return None
    s = (h1 >> 10) & 1
    i1 = 1 - (((h2 >> 13) & 1) ^ s)
    i2 = 1 - (((h2 >> 11) & 1) ^ s)
    off = (s << 24) | (i1 << 23) | (i2 << 22) | ((h1 & 0x3FF) << 12) | ((h2 & 0x7FF) << 1)
    if s:
        off -= 1 << 25
    return base + src_off + 4 + off


def b16(src, dst):
    off = dst - (src + 4)
    assert -2048 <= off < 2048 and off % 2 == 0
    return struct.pack("<H", 0xE000 | ((off >> 1) & 0x7FF))


def adr(src, dst, rd=0):
    off = dst - ((src + 4) & ~3)
    assert 0 <= off <= 1020 and off % 4 == 0, hex(off)
    return struct.pack("<H", 0xA000 | (rd << 8) | (off >> 2))


# --------------------------------------------------------------------------- locate
@dataclass
class Layout:
    base: int = 0
    system_init: int = 0
    main: int = 0
    funcs: dict = field(default_factory=dict)
    banner: int = 0
    banner_end: int = 0
    banner_adr: int = 0
    banner_bl: int = 0
    calibration: int = 0
    cave: int = 0
    glyph_table: int = 0      # GBK 12x12 glyph table (entries: 2-byte code + bitmap)
    glyph_count: int = 0
    glyph_stride: int = 0
    glyph_free: list = field(default_factory=list)   # [(lo, hi)] runs of never-drawn entries
    glyph_error: str = ""
    stub_lo: int = 0          # where the stubs went (cave or dead glyph entries)
    stub_hi: int = 0
    report: list = field(default_factory=list)

    def note(self, text):
        self.report.append(text)


def find_signature(image, base, sig):
    pat = bytes.fromhex(sig.replace("??", "00"))
    mask = bytes(0 if sig[i:i + 2] == "??" else 0xFF for i in range(0, len(sig), 2))
    first = next(i for i, m in enumerate(mask) if m)
    hits, start = [], 0
    while True:
        i = image.find(pat[first:first + 1], start)
        if i < 0:
            break
        j = i - first
        if j >= 0 and j % 2 == 0 and j + len(pat) <= len(image) and all(
                (image[j + k] & mask[k]) == pat[k] for k in range(len(pat))):
            hits.append(base + j)
        start = i + 1
    return hits


def words(image, base, start, end):
    return [(a, struct.unpack_from("<I", image, a - base)[0]) for a in range(start, end, 4)
            if 0 <= a - base <= len(image) - 4]


def locate(image):
    lay = Layout()
    if len(image) < 0x200 or len(image) % 2:
        raise PatchError("file too small or odd length; not an application image")

    # Load address from the reset vector and the Keil reset handler.
    reset_vec = struct.unpack_from("<I", image, 4)[0]
    off = image.find(KEIL_RESET, 0, 0x400)
    if off < 0 or not reset_vec & 1:
        raise PatchError("Keil reset handler not found in the first 1 KB")
    lay.base = (reset_vec & ~1) - off
    base = lay.base
    if not (FLASH_START <= base < FLASH_END and base % 0x100 == 0):
        raise PatchError(f"implausible load address {base:#x}")
    lay.note(f"load address        {base:#010x}  (reset handler at +{off:#x})")
    lit = ((base + off + 4) & ~3) + 4 * image[off]
    lay.system_init = struct.unpack_from("<I", image, lit - base)[0] & ~1
    lay.note(f"SystemInit          {lay.system_init:#010x}")

    # Signature matches.
    for name, sig in SIGNATURES.items():
        hits = find_signature(image, base, sig)
        if len(hits) != 1:
            raise PatchError(f"{name}: signature matched {len(hits)} times (expected 1)")
        lay.funcs[name] = hits[0]
        lay.note(f"{name:<19} {hits[0]:#010x}")

    # printf -> fputc -> USART1 consistency.
    pf, fp = lay.funcs["printf"], lay.funcs["fputc_usart1"]
    if (fp | 1) not in [w for _, w in words(image, base, pf + 0x18, pf + 0x24)]:
        raise PatchError("printf does not reference the USART1 fputc")
    if USART1 not in [w for _, w in words(image, base, fp + 0x1C, fp + 0x2C)]:
        raise PatchError("fputc does not write USART1")
    lay.note("printf -> fputc -> USART1 chain confirmed")

    # main: the only function loading 115200 with movs/lsls followed by a BL.
    hits = [i for i in range(0, len(image) - 8, 2)
            if image[i:i + 4] == BAUD_115200 and bl_target(image, i + 4, base) is not None]
    if len(hits) != 1:
        raise PatchError(f"115200 baud setup found {len(hits)} times (expected 1)")
    i = hits[0]
    while i > hits[0] - 0x80 and not (image[i + 1] == 0xB5):
        i -= 2
    if image[i + 1] != 0xB5:
        raise PatchError("start of main not found")
    lay.main = base + i
    lay.note(f"main                {lay.main:#010x}")

    # Debug banner: its ADR must be the only reference, followed by BL printf.
    b = image.find(BANNER_TEXT)
    if b < 0 or b % 4 or image.find(BANNER_TEXT, b + 1) >= 0:
        raise PatchError("Check Pin banner string not found exactly once (word aligned)")
    lay.banner = base + b
    lay.banner_end = (lay.banner + len(BANNER_TEXT) + 3) & ~3
    refs = references_to(image, base, lay.banner, lay.banner_end)
    if len(refs) != 1 or refs[0][0] != "adr" or refs[0][2] != lay.banner:
        raise PatchError(f"banner area referenced unexpectedly: {refs}")
    lay.banner_adr = refs[0][1]
    lay.banner_bl = lay.banner_adr + 2
    if bl_target(image, lay.banner_bl - base, base) != pf:
        raise PatchError("banner ADR is not followed by BL printf")
    tail_len = 20 + 8 + 8 + len(FORMATS["F"])
    if lay.banner_end - lay.banner < tail_len:
        raise PatchError("banner area too small for the shared tail")
    lay.note(f"banner area         {lay.banner:#010x}..{lay.banner_end:#010x}  (printf call at {lay.banner_bl:#010x})")

    # Calibration address from the save routine's literal pool.
    cs = lay.funcs["calibration_save"]
    pool = words(image, base, cs + 0x18, cs + 0x34)
    if CAL_MAGIC not in [w for _, w in pool]:
        raise PatchError("calibration magic not found next to the save routine")
    cal = [w for _, w in pool if FLASH_START <= w < FLASH_END]
    if len(cal) != 1:
        raise PatchError(f"calibration address ambiguous: {[hex(w) for w in cal]}")
    lay.calibration = cal[0]
    lay.cave = base + len(image)
    if lay.cave >= lay.calibration:
        raise PatchError(f"no room: image ends {lay.cave:#x}, calibration at {lay.calibration:#x}")
    # The exact fit (stubs + cave formats) is checked in build().
    lay.note(f"calibration record  {lay.calibration:#010x}  (free after image: {lay.calibration - lay.cave} bytes)")

    # Prologues must be exactly the displaced instructions the stubs replay.
    for name, stub in HOOKS.items():
        a = lay.funcs[name] - base
        if image[a:a + 6] != b"\xff\xb5" + STUBS[stub][0]:
            raise PatchError(f"{name}: unexpected prologue {image[a:a + 6].hex()}")

    # Fallback stub space (used only when the cave is too small): the GBK glyph table
    # still holds the Chinese UI glyphs; the English firmware only ever draws "欧" (Ω).
    try:
        locate_glyph_table(image, lay)
    except PatchError as e:
        lay.glyph_error = str(e)
    return lay


GBK_USED = b"\xc5\xb7"   # 欧: the only GBK character the English UI draws


def locate_glyph_table(image, lay):
    """Find the GBK glyph table through the glyph-draw routine both GBK string routines call.

    That routine scans N entries of S bytes ("movs r0,#N; str r0,[sp,#4]" ... "movs r1,#S;
    muls r0,r1; ldr r1,=table") and draws every entry whose 2-byte code equals the string's.
    An entry whose code occurs nowhere else in the image can never be drawn: its bytes are
    dead data and may hold code.
    """
    base = lay.base
    # The GBK-pair draw call sits at +0x20 in gbk_string_cf0 and +0x24 in gbk_string_bcc.
    targets = {bl_target(image, lay.funcs["gbk_string_cf0"] - base + 0x20, base),
               bl_target(image, lay.funcs["gbk_string_bcc"] - base + 0x24, base)}
    if len(targets) != 1 or None in targets:
        raise PatchError("GBK glyph routine: the two GBK string routines do not call one routine")
    g = targets.pop() - base
    body = image[g:g + 0x60]
    # movs r0,#count ; str r0,[sp,#4]       and       movs r1,#stride ; muls r0,r1,r0 ; ldr r1,[pc,#x]
    cnt = [i for i in range(0, len(body) - 4, 2) if body[i + 1] == 0x20 and body[i + 2:i + 4] == b"\x01\x90"]
    stl = [i for i in range(0, len(body) - 6, 2)
           if body[i + 1] == 0x21 and body[i + 2:i + 4] == b"\x48\x43" and body[i + 5] == 0x49]
    if len(cnt) != 1 or len(stl) != 1:
        raise PatchError("GBK glyph routine: count/stride/table load not recognised")
    count, stride = body[cnt[0]], body[stl[0]]
    ldr_at = g + stl[0] + 4
    lit = ((base + ldr_at + 4) & ~3) + 4 * image[ldr_at]
    table = struct.unpack_from("<I", image, lit - base)[0]
    t = table - base
    if not (0 <= t and t + count * stride <= len(image)) or stride < 4:
        raise PatchError(f"GBK glyph table {table:#x} ({count}x{stride}) is outside the image")
    codes = [image[t + k * stride: t + k * stride + 2] for k in range(count)]
    if codes.count(GBK_USED) != 1:
        raise PatchError("GBK glyph table does not hold exactly one 欧 entry")
    outside = image[:t] + b"\0\0" + image[t + count * stride:]
    dead = [k for k, c in enumerate(codes) if c != GBK_USED and outside.find(c) < 0]
    runs, k = [], 0
    while k < count:
        if k in dead:
            s = k
            while k + 1 < count and k + 1 in dead:
                k += 1
            runs.append((table + s * stride, table + (k + 1) * stride))
        k += 1
    lay.glyph_table, lay.glyph_count, lay.glyph_stride, lay.glyph_free = table, count, stride, runs
    biggest = max((hi - lo for lo, hi in runs), default=0)
    lay.note(f"GBK glyph table     {table:#010x}  ({count} x {stride} bytes, {len(dead)} never drawn, largest dead run {biggest} bytes)")


def references_to(image, base, lo, hi):
    found = []
    for i in range(0, len(image) - 1, 2):
        h = struct.unpack_from("<H", image, i)[0]
        if h & 0xF800 == 0xA000:
            t = ((base + i + 4) & ~3) + (h & 0xFF) * 4
            if lo <= t < hi:
                found.append(("adr", base + i, t))
    for i in range(0, len(image) - 3, 4):
        w = struct.unpack_from("<I", image, i)[0]
        if lo <= (w & ~1) < hi:
            found.append(("word", base + i, w))
    return found


# --------------------------------------------------------------------------- build
def build(image, lay):
    base = lay.base
    out = bytearray(image)

    entry = {"S": lay.banner, "N": lay.banner + 4, "F": lay.banner + 8}
    tail = lay.banner + 10
    fmt_addr = {"S": lay.banner + 20, "N": lay.banner + 28, "F": lay.banner + 36}
    area = bytearray(lay.banner_end - lay.banner)

    def put(addr, data):
        area[addr - lay.banner: addr - lay.banner + len(data)] = data

    put(entry["S"], adr(entry["S"], fmt_addr["S"]) + b16(entry["S"] + 2, tail))
    put(entry["N"], adr(entry["N"], fmt_addr["N"]) + b16(entry["N"] + 2, tail))
    put(entry["F"], adr(entry["F"], fmt_addr["F"]))             # falls through into the tail
    put(tail, struct.pack("<HH", 0x4611, 0x461A))               # mov r1,r2 ; mov r2,r3
    put(tail + 4, bl(tail + 4, lay.funcs["printf"]))
    put(tail + 8, POP_R0_R4_PC)
    for kind, a in fmt_addr.items():
        put(a, FORMATS[kind])

    # Stubs: displaced(4) push(2) bl entry(4) for banner kinds;
    #        displaced(4) push(2) adr r0,fmt(2) bl tail(4) for cave kinds. The BL
    #        clobbers lr, which the stub already pushed; the tail's pop returns with it.
    def assemble(start):
        stub_addr, p = {}, start
        for name, (_, kind) in STUBS.items():
            stub_addr[name] = p
            p += 10 if kind in BANNER_KINDS else 12
        cave_fmt, q = {}, (p + 3) & ~3
        for _, kind in STUBS.values():
            if kind not in BANNER_KINDS and kind not in cave_fmt:
                cave_fmt[kind] = q
                q = (q + len(FORMATS[kind]) + 3) & ~3
        code = bytearray(b"\xff" * (q - start))
        for name, (displaced, kind) in STUBS.items():
            a = stub_addr[name]
            if kind in BANNER_KINDS:
                body = displaced + PUSH_R0_R4_LR + bl(a + 6, entry[kind])
            else:
                body = displaced + PUSH_R0_R4_LR + adr(a + 6, cave_fmt[kind]) + bl(a + 8, tail)
            code[a - start: a - start + len(body)] = body
        for kind, a in cave_fmt.items():
            code[a - start: a - start + len(FORMATS[kind])] = FORMATS[kind]
        # Do not keep padding after the last byte actually used.
        end = max([p] + [a + len(FORMATS[k]) for k, a in cave_fmt.items()])
        return stub_addr, bytes(code[:end - start]), end

    # 1) The cave after the image (all versions up to v1.1.0; output unchanged).
    stub_addr, code, end = assemble(lay.cave)
    if end <= lay.calibration:
        out += code
        lay.stub_lo, lay.stub_hi = lay.cave, end
        lay.note(f"stubs               {lay.cave:#010x}..{end:#010x}  (cave; {lay.calibration - end} bytes spare before calibration)")
    else:
        # 2) Dead GBK glyph entries (v1.2.0: the image grew and the cave keeps only 20 bytes).
        lay.note(f"cave too small      stubs need {end - lay.cave} bytes, {lay.calibration - lay.cave} free before calibration")
        if lay.glyph_error:
            raise PatchError(f"no room in the cave and no glyph fallback: {lay.glyph_error}")
        for lo, hi in lay.glyph_free:
            start = (lo + 3) & ~3          # keep the G format 4-aligned for its ADR
            stub_addr, code, end = assemble(start)
            if end <= hi:
                break
        else:
            raise PatchError(f"no room: cave too small and no dead glyph run holds {len(code)} bytes")
        out[start - base: end - base] = code
        # The glyph routine compares every entry's first 2 bytes to the string's GBK pair;
        # make sure the code never forms the only drawn code (欧) at an entry start.
        t, s = lay.glyph_table, lay.glyph_stride
        for k in range(lay.glyph_count):
            e = t + k * s
            if start <= e < end and out[e - base: e - base + 2] == GBK_USED:
                raise PatchError(f"stub bytes at glyph entry {k} read as the 欧 code")
        lay.stub_lo, lay.stub_hi = start, end
        k0, k1 = (start - t) // s, (end - 1 - t) // s
        lay.note(f"stubs               {start:#010x}..{end:#010x}  (dead GBK glyph entries {k0}..{k1}; image size unchanged)")

    out[lay.banner - base: lay.banner_end - base] = area
    out[lay.banner_bl - base: lay.banner_bl - base + 4] = NOP + NOP
    for name, stub in HOOKS.items():
        a = lay.funcs[name]
        out[a - base + 2: a - base + 6] = bl(a + 2, stub_addr[stub])
    return bytes(out)


# --------------------------------------------------------------------------- verify
SENTINEL = 0x08000100   # in the bootloader area, never executed
TEST_STR, TEST_GBK = 0x20001A00, 0x20001A40


def f32(x):
    return struct.unpack("<I", struct.pack("<f", x))[0]


CASES = [
    # (routine, r0..r3, stacked args, expected UART bytes)
    ("lcd_show_string", (5, 0x57, TEST_STR, 0xFFFF), (0, 12, 1), b"SResistance\n"),
    ("gbk_string_cf0", (0x31, 0x57, TEST_GBK, 0xFFFF), (0, 12, 1), b"Sk\xc5\xb7\n"),
    ("gbk_string_bcc", (0x31, 0x57, TEST_GBK, 0xFFFF), (0, 12, 1), b"Sk\xc5\xb7\n"),
    ("lcd_show_num", (0x1E, 0x57, 99825, 5), (0xFFFF, 0, 12, 1), b"N99825\n"),
    ("lcd_show_float", (0x25, 0x57, f32(5.24), 2), (0xFFFF, 0, 12), b"F40a7ae14,2\n"),
    ("lcd_show_float_b", (0x2A, 0x57, f32(1.3), 1), (0xFFFF, 0, 12), b"G3fa66666,1\n"),
]


class Machine:
    def __init__(self, image, lay):
        from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
        from unicorn import arm_const as R
        self.R, self.HOOK_W = R, UC_HOOK_MEM_WRITE
        self.lay, self.uart = lay, bytearray()
        mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        mu.mem_map(FLASH_START, FLASH_END - FLASH_START)
        mu.mem_write(FLASH_START, b"\xff" * (FLASH_END - FLASH_START))
        mu.mem_write(lay.base, image)
        mu.mem_map(0x20000000, 0x4000)
        mu.mem_map(0x40000000, 0x30000)
        mu.mem_map(0xE0000000, 0x100000)
        mu.mem_write(USART1, struct.pack("<I", 0xC0))
        mu.mem_write(LCD_SPI_SR, struct.pack("<H", 0x03))
        mu.hook_add(UC_HOOK_MEM_WRITE, self._uart, begin=USART1 + 4, end=USART1 + 7)
        mu.hook_add(UC_HOOK_MEM_WRITE, self._spi, begin=LCD_SPI_SR, end=LCD_SPI_SR + 7)
        mu.hook_add(UC_HOOK_CODE, self._skip, begin=lay.system_init, end=lay.system_init)
        self.mu = mu
        self.regs = [getattr(R, f"UC_ARM_REG_R{i}") for i in range(8)] + [R.UC_ARM_REG_SP]

    def _uart(self, mu, access, address, size, value, user):
        self.uart.append(value & 0xFF)
        mu.mem_write(USART1, struct.pack("<I", 0xC0))

    @staticmethod
    def _spi(mu, access, address, size, value, user):
        mu.mem_write(LCD_SPI_SR, struct.pack("<H", 0x03))

    def _skip(self, mu, address, size, user):
        mu.reg_write(self.R.UC_ARM_REG_PC, mu.reg_read(self.R.UC_ARM_REG_LR))

    def boot(self):
        mu, R = self.mu, self.R
        mu.reg_write(R.UC_ARM_REG_SP, struct.unpack("<I", mu.mem_read(self.lay.base, 4))[0])
        reset = struct.unpack("<I", mu.mem_read(self.lay.base + 4, 4))[0]
        mu.emu_start(reset, self.lay.main, count=5_000_000)
        if mu.reg_read(R.UC_ARM_REG_PC) != self.lay.main:
            raise PatchError("emulated boot did not reach main()")
        self.sp_main = mu.reg_read(R.UC_ARM_REG_SP)

    def call(self, entry, regs, stacked, stop, log_periph=False):
        mu, R = self.mu, self.R
        self.uart.clear()
        mu.mem_write(TEST_STR, b"Resistance\0")
        mu.mem_write(TEST_GBK, b"k\xc5\xb7\0")
        sp = (self.sp_main - 0x100) & ~7
        mu.mem_write(sp - 0x800, b"\0" * 0x800)
        for k, v in enumerate(stacked):
            mu.mem_write(sp + 4 * k, struct.pack("<I", v))
        mu.reg_write(R.UC_ARM_REG_SP, sp)
        for reg, v in zip(self.regs[:8], list(regs) + [0x44444444, 0x55555555, 0x66666666, 0x77777777]):
            mu.reg_write(reg, v)
        mu.reg_write(R.UC_ARM_REG_LR, SENTINEL | 1)
        writes = []
        h = None
        if log_periph:
            def log(mu_, access, address, size, value, user):
                if not (USART1 <= address < USART1 + 0x20):
                    writes.append((address, size, value))
            h = mu.hook_add(self.HOOK_W, log, begin=0x40000000, end=0x4002FFFF)
        try:
            mu.emu_start(entry | 1, stop, count=2_000_000)
        finally:
            if h is not None:
                mu.hook_del(h)
        if mu.reg_read(R.UC_ARM_REG_PC) != stop:
            raise PatchError(f"emulation stopped at {mu.reg_read(R.UC_ARM_REG_PC):#x}, expected {stop:#x}")
        state = [mu.reg_read(r) for r in self.regs]
        return state, bytes(mu.mem_read(state[-1], 0x60)), writes, bytes(self.uart)


def changed_ranges(a, b, base):
    out, i, n = [], 0, max(len(a), len(b))
    while i < n:
        if i >= len(a) or i >= len(b) or a[i] != b[i]:
            j = i
            while j < n and (j >= len(a) or j >= len(b) or a[j] != b[j]):
                j += 1
            out.append((base + i, base + j))
            i = j
        else:
            i += 1
    return out


def verify(orig, patched, lay):
    ok = True
    base = lay.base
    allowed = [(lay.funcs[n] + 2, lay.funcs[n] + 6) for n in HOOKS]
    allowed += [(lay.banner, lay.banner_end), (lay.banner_bl, lay.banner_bl + 4),
                (lay.stub_lo, lay.stub_hi)]
    stray = [(a, b) for a, b in changed_ranges(orig, patched, base)
             if not any(lo <= a and b <= hi for lo, hi in allowed)]
    lay.note("byte diff           " + ("only planned areas changed" if not stray else f"UNEXPECTED {stray}"))
    ok &= not stray

    mo, mp = Machine(orig, lay), Machine(patched, lay)
    mo.boot()
    mp.boot()
    lay.note("emulated boot       reached main() in original and patched images")
    for name, regs, stacked, expected in CASES:
        entry = lay.funcs[name]
        so, ko, _, uo = mo.call(entry, regs, stacked, entry + 6)
        sp_, kp, _, up = mp.call(entry, regs, stacked, entry + 6)
        ro, _, wo, _ = mo.call(entry, regs, stacked, SENTINEL, log_periph=True)
        rp, _, wp, ufull = mp.call(entry, regs, stacked, SENTINEL, log_periph=True)
        good = (so == sp_ and ko == kp and uo == b"" and up == expected
                and ro[4:] == rp[4:] and wo == wp and ufull == expected)
        ok &= good
        lay.note(f"emulate {name:<17} {'OK  ' if good else 'FAIL'} {len(wp)} LCD writes identical={wo == wp}, uart {ufull!r}")
    return ok


# --------------------------------------------------------------------------- CLI
def main():
    ap = argparse.ArgumentParser(description="Add USB serial output of LCD values to an official LCR-P1 firmware.")
    ap.add_argument("firmware", type=Path, help="official APP_LCR-P1 .bin")
    ap.add_argument("-o", "--output", type=Path, help="patched image (default: out/<name>_serial.BIN)")
    args = ap.parse_args()

    image = args.firmware.read_bytes()
    out_path = args.output or HERE / "out" / f"{args.firmware.stem}_serial.BIN"
    print(f"input  {args.firmware.name}  {len(image)} bytes  sha256 {hashlib.sha256(image).hexdigest()}")
    lay = Layout()
    try:
        lay = locate(image)
        patched = build(image, lay)
        ok = verify(image, patched, lay)
    except PatchError as e:
        for line in lay.report:
            print("  " + line)
        print(f"\nREFUSED: {e}")
        print("This version differs from the ones the patch was designed for; no file written.")
        sys.exit(2)
    for line in lay.report:
        print("  " + line)
    if not ok:
        print("\nREFUSED: verification failed; no file written.")
        sys.exit(1)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(patched)
    report = out_path.with_suffix(".txt")
    report.write_text(
        f"input  {args.firmware.name} sha256 {hashlib.sha256(image).hexdigest()}\n"
        f"output {out_path.name} sha256 {hashlib.sha256(patched).hexdigest()} ({len(patched)} bytes)\n"
        + "".join(f"  {line}\n" for line in lay.report), encoding="utf-8")
    print(f"\nOK  wrote {out_path}  ({len(patched)} bytes, sha256 {hashlib.sha256(patched).hexdigest()})")
    print(f"    report {report.name}")


if __name__ == "__main__":
    main()
