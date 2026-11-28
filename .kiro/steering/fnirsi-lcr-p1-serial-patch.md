---
inclusion: always
---

# FNIRSI LCR-P1 firmware serial patcher: reference

Use this file to update `firmware-patcher/patch_firmware.py` when a new official FNIRSI image
(for example 1.1.2) makes it print `REFUSED:`. Everything below was established by reverse
engineering v1.0.8, v1.0.9 and v1.1.0. Do not redo that work. Find only the piece that changed.

## Files

| Path | Role |
|---|---|
| `firmware-patcher/patch_firmware.py` | Locates items by content, builds the patch, emulates both images, writes `out/<stem>_serial.BIN` and `.txt` only if every check passes. |
| `lcr-p1-mcp/lcr_serial.py` | PC reader of the serial protocol. Prints one line per screen, optional CSV. |
| `lcr-p1-mcp/lcr_draw.py` | Renders a measurement as a "component card" SVG (symbols per type). |
| `lcr-p1-mcp/lcr_interpret.py` | Hardcoded LCR-P1 knowledge: per-measurement `interpretation` (value meaning + FNIRSI bias + datasheet grandeur + condition gap), `tester_spec` (manual section 3.2), and `plausibility` (flags a reading incoherent for its claimed type = out-of-domain IC). Source is the test-bench docs, not guesses. |
| `lcr-p1-mcp/lcr_store.py` | Disk persistence of the measurement history (JSON, versioned envelope, capped at 200). |
| `lcr-p1-mcp/lcr_history.json` | Persisted cache (git-ignored): last 200 correctly-detected measurements, with user-declared `part_number`/`note`. Reloaded at startup so history survives an MCP-server restart. Bad contacts and SVG are not stored. |
| `firmware-patcher/out/*_serial.txt` | Per-version report: addresses found, cave usage, emulation results, SHA-256. |
| `firmware-patcher/firmwares/*.bin` | Official images v1.0.8, v1.0.9, v1.1.0, plus `Update log.txt`. |
| `C:\Users\bllecoq\ghidra_scripts\CortexMVectors.java`, `CreateMissingFunctions.java` | Ghidra helper scripts (see Ghidra setup). |

`lcr-p1-mcp/lcr_mcp_server.py` (FastMCP, stdio) reuses `lcr_serial.py` through
`ScreenGrouper` and `run_reader`; its tests are in `test_lcr_mcp.py` (no hardware needed). Each stored
record is enriched by `lcr_interpret.py` (`interpretation`, `tester_spec`, `plausibility`) and
persisted by `lcr_store.py`. `Unknown/No Component` readings are dropped (not stored). The tool
`set_part_number(part_number, note=None, measurement_id=None)` attaches the user-declared reference to
a measurement. Non-persistent flag: `--history-file ''` disables the cache (used by the tests).

## Tools

| Tool | Use |
|---|---|
| uv | Runs everything: `uv run --no-project --with <pkg> python ...`. Never pip. |
| unicorn (2.1.4 resolved) | Cortex-M emulation inside `patch_firmware.py`. |
| capstone (5.0.9 resolved) | In the documented uv command, but `patch_firmware.py` does not import it. Use it for manual disassembly. |
| pyserial | Only for `lcr_serial.py`. |
| Ghidra 12.1.4 + GhidraMCP extension | Analysis of a new image when a signature or invariant breaks. |
| `BootTool.exe` (FNIRSI) | Flashing. |

Rule: never open COM3 from an agent session while another process holds it.

## Hardware and flash layout

| Item | Value |
|---|---|
| Core | Cortex-M0. Vectors 4 to 6 and 7 to 10 are zero. 48 vector entries (16 system + 32 IRQ). |
| Chip | **Nations N32G032C8L7** (per the external project `bigtimer-dev/lcr-p1-linux`, from the GPIO slew-rate/drive-strength registers and ADC at 0x40020800; not confirmed from a chip marking). 16 KB RAM, not 8 KB — see RAM note below. Earlier our guess was "GD32/AT32 clone, STM32F1-like". |
| RCC / FLASH regs / GPIO | 0x40021000 / 0x40022000 / from 0x40010800 (GPIOA) |
| USART1 | 0x40013800. SR at +0, DR at +4, TXE = 0x80. TX on PA9, 8N1, 115200. |
| LCD SPI | 0x40012000. SR at +8 (TXE bit 1 = 0x02, RXNE bit 0), DR at +0xC. |
| Flash page | 512 bytes |
| RAM | 0x20000000. Initial SP 0x200018C8 (all three versions). The N32G032C8L7 has **16 KB**; the firmware only uses up to 0x200018C8, so 0x20001900+ is free RAM a patch can use (the external project puts its command state and IR buffer there). Our own patch does not need RAM. |
| Bootloader | 0x08000000 to 0x080017FF. Not contained in any `.bin`. |
| Application | Loads at 0x08001800, ends at 0x08001800 + file length. |
| Calibration record | 0x0800FFD0: magic 0x4B6E4564, then coefficients. |
| Calibration page | 0x0800FE00 to 0x0800FFFF. The save routine reads the whole page, modifies the record, erases, writes the page back. |

Consequences:
- The cave after the image shares the calibration page. The read-modify-write save preserves the
  cave. Patch bytes must stay strictly below 0x0800FFD0.
- An update (official or patched) may erase the calibration record. The tester then asks for
  calibration; follow its on-screen steps.
- The magic word appears twice in the image: in the save routine's literal pool and at 0x080035FC
  (v1.1.0, probably the boot-time load/check). Both are useful xrefs.

### Device and flashing

- Update mode: power off, hold Zener, then press TEST. The CH340 appears as COM3 over USB-C.
- `BootTool.exe`: .NET 6 WPF single-file app. Method names (`SendDataAndWaitForResponse`,
  `Wait for bin`) show no CRC or checksum. We did not decompile it. The external project
  `bigtimer-dev/lcr-p1-linux` recovered the protocol from the IL (second source, not verified by us):
  open 115200 (DTR/RTS off), send `AC 55 02 03`, close, 10 ms, reopen; then the image in 512-byte
  blocks with no acknowledgement; the last block is padded with `FF` and its last 4 bytes are the
  marker `78 56 34 12` (an extra all-`FF` block with that marker follows if the image ends on a block
  boundary); success reply is byte1 `55`, byte2 `03` (seen `ac 55 03 04`), within 20 s. No checksum.
- **Bootloader app-start check (external source, matters for patch safety):** at power-on the
  bootloader reads PF7 (Zener) — held = update mode. To start the app it sets the N32 vector-remap
  register `0x40024C30 |= 0x08001800 | 0x80000000` (Cortex-M0 has no VTOR), then **checks the app's
  initial SP: `(SP & 0x0FFFFFFF) < 0x2000`**. If that fails it refuses to start the app and stays in
  update mode **with the power latch on** — the meter can then only be switched off by pulling the
  battery. Our SP is 0x200018C8 so the low 28 bits are 0x18C8 < 0x2000: fine. Any patch that changes
  the reset vector's SP word must keep this invariant.
- Patched images were flashed twice on the real device and worked. Roll back by flashing the
  official `.bin` the same way (not exercised, but the bootloader is outside the image).
- Auto power-off also unpowers the CH340: COM3 disappears and returns at the next power-on.
- Every hooked draw call now blocks on about 1 ms of UART output. Screens draw slightly slower.

### Toolchain

- Keil ARMCC. Reset handler at image offset 0xD8 (0x080018D8): `ldr r0,=SystemInit; blx r0;
  ldr r0,=__main; bx r0` = bytes `0448804704480047`. Its literal pool gives SystemInit and __main.
- Soft-float (fplib): float32, round to nearest, ties to even. Two consecutive BLs in
  lcd_show_float are the fmul and float-to-uint calls.
- Keil printf prologue: `push {r0-r3}; push {r4,lr}` = `0fb410b5`.

## Ghidra setup

1. Import as Raw Binary. Language `ARM:LE:32:Cortex`, compiler spec `default`, base 0x08001800.
2. Memory map: add `SRAM` 0x20000000 size 0x2000 RW, and `PERIPH` 0x40000000 size 0x10000000 RW volatile.
3. Run `CortexMVectors.java`: reads the 48 vectors, creates named functions
   (`Reset_Handler`, `HardFault_Handler`, `SysTick_Handler`, ...), then auto-analysis.
4. Run `CreateMissingFunctions.java`: decodes every Thumb BL in the raw bytes and creates a
   function at each target that starts with `push {..,lr}` (0xB5xx) or is already code. Up to 5
   passes, then re-analysis. Result: about 268 functions.
5. The scripts live in `C:\Users\bllecoq\ghidra_scripts`. Copy them into
   `<ghidra>\Ghidra\Features\Base\ghidra_scripts` so the Script Manager lists them (category ARM).

GhidraMCP tools useful here: `list_strings`, `get_xrefs_to`, `decompile_function`,
`disassemble_function`, `read_memory`, `search_functions_by_name`, `get_function_by_address`.
GBK strings are not detected as strings. Search memory for their bytes (for example `c5 b7`).

## Key addresses (orientation only; the patcher finds all of them by content)

| Item | v1.1.0 (= v1.0.9) | v1.0.8 | Notes |
|---|---|---|---|
| Reset_Handler | 0x080018D8 | same | |
| SystemInit | 0x08008188 | 0x08008128 | from the reset literal pool |
| SetSysClock (HSI+PLL) | 0x08007D78 | | |
| main | 0x0800B8B4 | 0x0800B854 | `movs r0,#0xE1; lsls r0,#9` (115200) at 0x0800B8C4 / 0x0800B864, then BL uart1 init |
| uart1 init (TX only, PA9, 8N1) | 0x08008F40 | | |
| USART_Init (SPL-like) | 0x08008EA4 | | |
| printf (Keil) | 0x08008FA4 | 0x08008F44 | literal at +0x18 = fputc\|1 |
| fputc_usart1 | 0x0800B2DC | 0x0800B27C | literal at +0x20 = 0x40013800 |
| calibration save | 0x08007D48 | 0x08007CE8 | pool: magic (at +0x20), RAM ptr, 0x0800FFD0, RAM ptr |
| flash write (page read-modify-write) | 0x0800B1C4 | | |
| lcd_show_string(x,y,char*,fg,bg,size,mode) | 0x080060C0 | same | |
| GBK string routines | 0x08005CF0, 0x08005BCC | same | units "欧"=Ω, "K欧", "M欧" (bytes `c5 b7`) |
| lcd_show_num(x,y,uint,len,...) | 0x08005F50 | same | |
| lcd_show_float(x,y,float,digits,...) | 0x08005EB0 | same | trunc(v*100.0f) as uint16, last n digits, 2 decimals; digits 1 or 2 become 3 |
| lcd_show_float_b | 0x08005E10 | same | trunc(v*10.0f), 1 decimal; digits 1 becomes 2 |
| char draw (not hooked) | 0x08005C20 | | the 6 hooked routines call only this, so hooks never nest |
| Check Pin routine | 0x08002454 | | banner ADR 0x08002456, `bl printf` 0x08002458 |
| banner string | 0x080025F0 | same | 41 bytes incl. `\n\0`, area padded to 44 bytes (to 0x0800261B) |
| pin-scan format `%d, %d, %d\n` | 0x08002620 | same | its printf is kept; the reader ignores the line |
| show_resistance | 0x0800E128 | | value + unit index 0/1/2; 1 decimal for R < 10 kΩ |
| show_capacitance | 0x0800D040 | | unit char p/n/u/m; vloss and esr shown only if non-zero |
| show_transistor_npn | 0x0800C454 | | struct: hFE*100, Vbe in mV, Ie in µA |
| show_diode | 0x0800D630 | | Vf in mV, Ir via float_b, Cap/100 in pF |
| show_zener | 0x08007E80 | | Vext in centivolts via lcd_show_float |
| version string `--- V:` | 0x0800DEC4 | | boot splash |
| image end = cave start | 0x0800FF8C | 0x0800FF2C | |

### Version differences

| Pair | Difference |
|---|---|
| v1.0.9 → v1.1.0 | 3 bytes, same length (59276). 0x08008A07 `d0`→`d1` (a `beq`→`bne`, the transistor pin fix in `Update log.txt`) and 0x0800DECE/0x0800DED0 (version digits). |
| v1.0.8 → v1.1.0 | First difference at 0x0800182C. v1.1.0 is 96 bytes longer. printf, fputc, main, SystemInit, calibration code moved. |

The six LCD routines and the banner sit at the same addresses in all three versions. The
signatures have therefore never been tested against a routine that actually moved.

## Patch design

### Hooks

Each of the 6 LCD routines starts with `push {r0-r7,lr}` (`ff b5`). Bytes 2 to 5 (two 16-bit
instructions) are replaced by a BL to a stub in the cave. The stub replays them.

| Routine | Stub kind | Displaced bytes | Instructions | Tag |
|---|---|---|---|---|
| lcd_show_string | str | `83b00d9f` | `sub sp,#12; ldr r7,[sp,#0x34]` | S |
| gbk_string_cf0, gbk_string_bcc | gbk (shared) | `83b01446` | `sub sp,#12; mov r4,r2` | S |
| lcd_show_num | num | `85b00020` | `sub sp,#20; movs r0,#0` | N |
| lcd_show_float | flt | `85b0109f` | `sub sp,#20; ldr r7,[sp,#0x40]` | F |
| lcd_show_float_b | fltb | `85b0109f` | same as flt | G |

Requirements for a displaced pair in a new version: no PC-relative instruction (ADR, LDR literal,
branch), and nothing after the hook may read flags set by the displaced pair (printf clobbers APSR).
Stubs push r0-r4 after replaying, so r0-r4 come back with their post-displacement values.

### Stubs (cave, after the image)

| Kind | Bytes | Body |
|---|---|---|
| banner kinds (S, N, F) | 10 | displaced(4); `push {r0-r4,lr}`; `bl entry_X` |
| cave kind (G) | 12 | displaced(4); `push {r0-r4,lr}`; `adr r0,fmtG`; `bl tail` |

The stub's BL overwrites lr, but the original lr was already pushed. The tail's
`pop {r0-r4,pc}` therefore returns into the hooked routine right after the hook. Six words are
pushed, so 8-byte stack alignment is kept.

v1.1.0 cave layout (cave = 0x0800FF8C, free = 68 bytes):

| Address | Content |
|---|---|
| 0x0800FF8C | stub str |
| 0x0800FF96 | stub gbk |
| 0x0800FFA0 | stub num |
| 0x0800FFAA | stub flt |
| 0x0800FFB4 | stub fltb |
| 0x0800FFC0 | `G%x,%d\n\0` (word aligned, needed by ADR) |
| 0x0800FFC8 | end. 8 bytes spare before 0x0800FFD0 |

Total 60 bytes. v1.0.8: cave 0x0800FF2C..0x0800FF68, 104 bytes spare. **Cave space is the main
constraint for future versions: v1.1.x only has to grow by 9 bytes to fail.** Unused filler is
not appended; the image grows by exactly the bytes used.

### Banner area (replaces `=====Check Pin=====`, 44 bytes, exactly full)

| Offset | Content |
|---|---|
| +0 | entry S: `adr r0,fmtS; b tail` |
| +4 | entry N: `adr r0,fmtN; b tail` |
| +8 | entry F: `adr r0,fmtF` (falls through into the tail) |
| +10 | tail: `mov r1,r2; mov r2,r3; bl printf; pop {r0-r4,pc}` |
| +20 | `S%s\n\0` + 3 zero bytes |
| +28 | `N%d\n\0` + 3 zero bytes |
| +36 | `F%x,%d\n\0` |

The banner's `bl printf` at 0x08002458 becomes two `mov r8,r8` (`c046 c046`). The G format does
not fit here, hence the 12-byte G stub with its format in the cave. Ranges: ADR is forward only,
0 to 1020 bytes, 4-aligned target; 16-bit `b` is ±2 KB; BL is ±16 MB. The helpers in the script
`assert` these, which shows up as a Python traceback, not as `REFUSED:`.

### Serial protocol (115200 8N1, one line per draw call)

| Line | Source | Arguments |
|---|---|---|
| `S%s\n` | lcd_show_string and both GBK routines | r2 = string (GBK bytes kept raw) |
| `N%d\n` | lcd_show_num | r2 = value |
| `F%x,%d\n` | lcd_show_float | r2 = float32 bits, r3 = digits |
| `G%x,%d\n` | lcd_show_float_b | r2 = float32 bits, r3 = digits |

The original pin-scan line `%d, %d, %d\n` is still sent.

## Patcher checks (order of `locate`, `build`, `verify`)

| Check | Detail |
|---|---|
| Load address | Reset vector minus the offset of `0448804704480047` (searched in the first 1 KB). Must be in flash and 0x100-aligned. |
| SystemInit | First literal of the reset handler. |
| Signatures | 9 masked signatures from v1.1.0 (6 LCD routines, printf, fputc_usart1, calibration_save). `??` masks BL bytes. Each must match exactly once, at an even offset. |
| printf → fputc | `fputc|1` among the words at printf+0x18..+0x24. |
| fputc → USART1 | 0x40013800 among the words at fputc+0x1C..+0x2C. |
| main | Exactly one `e1204002` followed by a BL; then walk back ≤ 0x80 bytes to a byte `b5` (push with lr). |
| Banner | String found exactly once, word aligned. Only one reference into its 44-byte area (ADR or literal word scan), an ADR, immediately followed by `bl printf`. Area ≥ 44 bytes. |
| Calibration | Magic among words at save+0x18..+0x34, and exactly one flash address there. Image end must be below it. |
| Prologues | Each hooked routine starts with `ff b5` + its displaced bytes. |
| Fit | Stubs + G format end ≤ calibration address. |
| Byte diff | Changes only in the 6 hooks, the banner area, the banner BL and the appended cave. |

## Emulator verification (Unicorn only)

- Memory: flash 0x08000000..0x0800FFFF (0xFF filled, image at base), RAM 0x20000000 + 0x4000,
  peripherals 0x40000000 + 0x30000, system 0xE0000000 + 0x100000.
- USART1 SR is held at 0xC0 (TXE + TC) after every DR write. LCD SPI SR is held at 0x03 (TXE + RXNE).
- Boot: from the reset vector to main, SystemInit skipped (a hook returns to lr).
- Each hooked routine is called in both images with fixed arguments (`CASES`). Return goes to a
  sentinel 0x08000100 in the bootloader area.
  - Run 1 stops at entry+6: r0-r7, sp and 0x60 bytes of stack must match; the original must have
    sent nothing and the patched one the expected line.
  - Run 2 runs to return: r4-r7 and sp must match, every peripheral write in 0x40000000..0x4002FFFF
    except USART1 must match in order, and UART bytes must equal the expected line exactly.
- 0x800 bytes below sp are zeroed before each call. Without this, uninitialised locals differ
  between runs and the comparison fails.
- Expected lines: `SResistance`, `Sk\xc5\xb7` (both GBK), `N99825`, `F40a7ae14,2` (5.24),
  `G3fa66666,1` (1.3). gbk_string_cf0 produces 0 LCD writes with this input; that is expected.
- Negative tests passed: an already patched image is refused, and so is an image with one byte
  changed in lcd_show_num.

## Reader facts (`lcr_serial.py`)

- A screen is a run of draw calls separated by less than `--gap` = 0.3 s.
- Skipped: idle screen (pin labels 1 2 3 / K A A, no title), `Test-In-Process`, `Waiting`, and the
  boot splash (`--- V:`, version, `---`). `Unknown/No Component`, `/Or damaged`, `/Damaged` give
  type `Unknown/No Component`.
- Titles: `TITLES` set plus prefixes `Field-Effect`, `Voltage Regulator`, `Voltage Regulation`
  joined with the next string.
- Decimal merge: N (whole), S `.`, N (fraction) become one number. Resistance uses one fraction digit
  on hardware (998.4).
- 3-pin screens send letters then numbers: `B C E 2 3 1` → `B2 C3 E1`.
- Diode pins carry polarity: the serial protocol sends the CATHODE number first, then the anode.
  The diode-schematic routine `FUN_0800a22c` draws the cathode number (struct +0x0E) on the left by
  the bar via `lcd_show_num`, then the anode number (struct +0x02) on the right; the patch hooks
  `lcd_show_num`, so both reach the PC in that order. Confirmed on hardware: cathode in hole 1 →
  serial `1 3`; flip to hole 3 → serial `3 1` (measurement ids 11/12 vs 14/16/19). So pins[0]=K,
  pins[1]=A. The reader keeps the received order (it does not sort).
- Labels (CSV column order): R, L, C, Vf, Vf1, Vf2, Ir, Cap, esr, vloss, hFE, Ie, Ube, Id, Vg, Idss,
  Vt, Cg, Rds, Uf, Vext, Bat, R_value, L_value, Address Code, Command Code. `value:` maps to R on
  the resistance screen and to L on the inductor screen. The firmware writes `Ube` (U, not V).
- Units: mV, V, uA, nA, pF, nF, uF, mF, 欧/K欧/M欧 (shown as Ω), some with a stray colon (`mV:`,
  `欧:`). GBK is decoded from latin-1 bytes.
- Float decoding reproduces the firmware: float32(v × 100 or × 10), truncate, & 0xFFFF, last n
  digits. A double product of two float32 values is exact, so rounding it once to float32 equals
  the soft-float multiply.
- CSV fields are SI (V, A, F, Ω, H, %). The port is reopened every second after it disappears.

## Hardware validation (patched v1.1.0, screen vs reader)

| Component | Screen | Reader |
|---|---|---|
| 1N5817 Schottky | Vf 265 mV, Ir 51.7 nA, Cap 5 pF, pins 3 1 | same |
| 1 kΩ resistor | 998.4 Ω, pins 1 3 | same |
| 270 pF film | 276 pF | same |
| 680 µF electrolytic | vloss 1.3 %, esr 0.11 Ω, Cap 739 µF | same |
| 2N2222 (F-only protocol) | hFE 221, Ie 2.00 mA, Ube 651 mV, B2 C3 E1 | Ie 2.01 mA → led to the F/G split |
| 2N2222 (after F/G split) | hFE 232, Ie 2.10 mA (raw 2.105), Ube 647 mV, B2 C3 E1 | same |
| 1N5817 (after F/G split) | Vf 262 mV, Ir 62.5 nA (G tag), Cap 5 pF | same |

- Not validated on hardware: Zener (only seen in code), MOSFET, JFET, thyristor, inductor, battery,
  IR decode, two-diode and two-resistor screens.
- The diode `Cap` is not junction capacitance: a 1N5817 reads 5 pF, its datasheet gives about
  110 pF. Do not use it to identify parts.

## Playbook: a new version prints `REFUSED:`

0. Run the patcher on the new image and on v1.1.0. Diff the two images (commands below). Note the
   first moved address and whether the length changed. Import the new image in Ghidra (setup above).
1. **`<name>: signature matched 0 times (expected 1)`**
   - Probable cause: the routine changed, or it moved and an unmasked PC-relative offset inside the
     signature (LDR literal, ADR, branch) changed with it.
   - Find it again: see "Finding items" below. Confirm by decompiling that the behaviour and the
     argument order are unchanged (for LCD routines: same args, same call to the char draw routine).
   - Regenerate the signature from the new image with the generator below (24 bytes; 32 for the two
     float routines). Replace it in `SIGNATURES`. Check that it still matches once in all old images.
   - If the routine's behaviour changed, the reader or the protocol may need changes too.
2. **`<name>: signature matched N times (expected 1)`, N ≥ 2**: lengthen the signature (32, 48
   bytes) until it is unique in the new and old images. The two float routines differ only after
   byte 28 (`01d0022d` vs `00d10225`).
3. **`<name>: unexpected prologue <hex>`**: the compiler emitted a different second/third
   instruction. Add a new entry in `STUBS` with the new displaced bytes if they meet the rules in
   "Hooks"; otherwise hook further in, which needs a new design.
4. **`printf does not reference the USART1 fputc`** / **`fputc does not write USART1`**: the
   literal moved out of the checked window or retargeting changed. In Ghidra, search the word
   `00 38 01 40` (0x40013800) in literal pools; its function is fputc. printf's pool word is
   fputc|1. Widen the window in `locate`, or regenerate the signature if printf moved.
5. **`115200 baud setup found N times`** / **`start of main not found`**: main no longer uses
   `movs r0,#0xE1; lsls r0,#9`, or its prologue is more than 0x80 bytes earlier. Find main from
   the reset literal pool: `__main` → `__scatterload` → `__rt_entry`, whose final BL targets main.
   Or search for the constant 115200 (`00 c2 01 00`) in literal pools. Adjust the search.
6. **`Check Pin banner string not found exactly once`**, **`banner area referenced unexpectedly`**,
   **`banner ADR is not followed by BL printf`**, **`banner area too small`**: the debug banner
   changed or is used elsewhere. Options, in order:
   - Find another dead string with exactly one ADR reference followed by `bl printf`, at least 44
     bytes, word aligned. The pin-scan format at 0x08002620 is only 12 bytes, too small for the
     tail, but enough for the G format if its printf call is also NOPed (the reader ignores that
     line). Check its references first.
   - Move the tail and S/N/F formats into the cave, if the cave has about 44 more bytes.
7. **`calibration magic not found next to the save routine`** / **`calibration address ambiguous`**:
   search the word `64 45 6e 4b` (0x4B6E4564). The save routine is the hit whose function also loads
   the record address and calls the flash write. Read the new address from its pool and adjust the
   pool window (`cs+0x18..+0x34`). Never place patch bytes at or above the record.
8. **`no room: image ends X, calibration at Y`** / **`no room: patch ends X, calibration at Y`**:
   count free bytes = Y − X. Needed: 60. Options, by bytes saved:
   - Drop the G stub's own path (saves 10 to 12): make the fltb stub `displaced; push; adds r3,#0x80;
     bl entry_F` (10 bytes, r3 is restored by the pop), delete the cave G format, and make the
     reader treat `F` with digits ≥ 0x80 as G (digits − 0x80). Update `CASES` and `BANNER_KINDS`.
   - Shrink formats (for example drop `\n` and use another separator only if the reader is updated).
   - Use another dead area (step 6) for stubs, within BL range.
9. **`emulated boot did not reach main()`** or **`emulation stopped at X, expected Y`**: X is often a
   peripheral polling loop. Disassemble X, read which register and bit it waits on, and hold that
   bit set in `Machine` (as done for USART1 SR 0xC0 and SPI SR 0x03). An address outside flash
   means a wrong stub or a bad displaced instruction.
10. **`verification failed`** (a `FAIL` line or `byte diff UNEXPECTED`): compare the two runs of the
    failing routine. Register mismatch at entry+6 points to the displaced bytes; peripheral write
    mismatch points to a hook that changes behaviour; UART mismatch points to arguments or format.
11. **`Keil reset handler not found`** / **`implausible load address`**: the toolchain or load
    address changed. Read vectors 0 and 1, check the new base in Ghidra, then revisit every check.
12. After any change: run on all versions, confirm v1.0.8 to v1.1.0 still produce the hashes in
    their `out/*.txt`, rerun both negative tests, then flash and compare screen and reader on at
    least a resistor, a capacitor, a diode and a transistor.

### Finding items in Ghidra

| Item | Route |
|---|---|
| lcd_show_string | xref to a title string such as `Resistance` (ADR or literal pool); the BL right after r2 is loaded is the call. |
| GBK routines | memory search `c5 b7` (欧), xrefs to `K欧`/`M欧`, callers in show_resistance. |
| lcd_show_num / float / float_b | BLs in show_resistance, show_transistor_npn, show_diode (via their title strings). float vs float_b: the constant 100.0f (`0x42C80000`) vs 10.0f (`0x41200000`). |
| printf | BL after the banner ADR; or xref to `%d, %d, %d\n`; prologue `0fb410b5`. |
| fputc_usart1 | printf literal pool (fputc\|1), or pool word 0x40013800. |
| calibration save | pool word 0x4B6E4564 together with 0x0800FFD0. |
| main | 115200 constant, or `__rt_entry` final BL. |
| SystemInit | first literal of the reset handler. |

## Commands (PowerShell, from `firmware-patcher`)

Patch every official image (writes `out\<stem>_serial.BIN` and `.txt`, overwriting old ones):

```powershell
Get-ChildItem "firmwares\*.bin" | ForEach-Object {
  "== $($_.Name)"
  uv run --no-project --with unicorn --with capstone python patch_firmware.py $_.FullName
}
```

Dry run without touching `out\`: add `-o "$env:TEMP\$($_.BaseName)_serial.BIN"`.

Diff two images (prints differing runs with addresses):

```powershell
@'
import sys
a, b = (open(p, "rb").read() for p in sys.argv[1:3])
base, i, n, runs = 0x08001800, 0, min(len(a), len(b)), []
print(f"sizes {len(a)} {len(b)} (delta {len(b) - len(a)})")
while i < n:
    if a[i] != b[i]:
        j = i
        while j < n and a[j] != b[j]:
            j += 1
        runs.append((i, j)); i = j
    else:
        i += 1
for s, e in runs[:40]:
    print(f"  {base + s:#010x}..{base + e:#010x}  {a[s:e][:16].hex()} -> {b[s:e][:16].hex()}")
'@ | uv run --no-project python - "firmwares\APP_LCR-P1-EN_V1.1.0_260324.BIN" "firmwares\<new>.bin"
```

Generate a masked signature (address, byte count). Output for 0x08005EB0, 32 on v1.1.0 equals the
`lcd_show_float` entry in `SIGNATURES`:

```powershell
@'
import struct, sys
data = open(sys.argv[1], "rb").read()
base, addr, n = 0x08001800, int(sys.argv[2], 16), int(sys.argv[3])
i, out = addr - base, ""
while len(out) < 2 * n:
    h1, h2 = struct.unpack_from("<HH", data, i)
    if h1 & 0xF800 == 0xF000 and h2 & 0xD000 == 0xD000:
        out += "????????"; i += 4
    else:
        out += data[i:i + 2].hex(); i += 2
print(out)
'@ | uv run --no-project python - "firmwares\<new>.bin" 0x08005EB0 32
```

Disassemble a range without Ghidra (Capstone):

```powershell
@'
import sys, capstone
data = open(sys.argv[1], "rb").read(); base = 0x08001800; a = int(sys.argv[2], 16)
md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB | capstone.CS_MODE_MCLASS)
for ins in md.disasm(data[a - base:a - base + int(sys.argv[3])], a):
    print(f"{ins.address:#010x}  {ins.bytes.hex():<8}  {ins.mnemonic} {ins.op_str}")
'@ | uv run --no-project --with capstone python - "firmwares\<new>.bin" 0x08002454 16
```

Reader (only when COM3 is free; run from `lcr-p1-mcp/`, where `lcr_serial.py` lives):

```powershell
uv run --no-project --with pyserial python lcr_serial.py COM3 --raw
```

## Reference hashes (from `out\*.txt`)

| Input | Output SHA-256 (size) |
|---|---|
| v1.0.8 `f0e5f4dd…00d3` | `dc2afc66…98fc` (59240) |
| v1.0.9 `f336c9d3…6c85` | `b5fac2d1…3e9e` (59336) |
| v1.1.0 `5ccce71c…85a5` | `830fb03d…8c07` (59336) |

The patcher reproduced all three output hashes when this file was written.

## External project cross-check: `bigtimer-dev/lcr-p1-linux`

A second, independent firmware patch for the same stock v1.1.0 image exists at
`https://github.com/bigtimer-dev/lcr-p1-linux` (MIT, Linux-oriented: GTK4 app, Linux flasher, extra IR
decoding, a purple theme, serial *commands*). It is a **different patch** from ours, built with
`arm-none-eabi-gcc` + a linker script into unused image regions, not a Keil-binary hook like ours.

We reviewed it only as a second opinion on the reverse engineering and for its PC-command idea. **Its
flasher and IR work are out of scope** (we keep the official `BootTool.exe`; IR is not wanted).

### Cross-check: every low-level fact it states agrees with ours

Same stock SHA-256 `5ccce71c…85a5` (59276 bytes); base 0x08001800; reset vector 0x080018D9;
SP 0x200018C8; `main` 0x0800B8B4; `draw_char` 0x08005C20; `draw_string` 0x080060C0; fputc→USART1
0x0800B2DC; printf 0x08008FA4; calibration `dEnK`/0x4B6E4564 at 0x0800FFD0; image end 0x0800FF8C.
No contradiction with our `SIGNATURES` or key-address table.

### New facts it adds (not independently re-verified by us)

- **Chip `N32G032C8L7`, 16 KB RAM** (see hardware table). RAM above 0x200018C8 is free.
- **Bootloader app-start sequence and the SP check** (see "Device and flashing"): important safety
  invariant for any future patch that touches the reset vector.
- **BootTool protocol from the .NET IL** (see "Device and flashing").
- Timer ISR (IRQ20) at **0x080060F4**, 200 Hz; idle counter at **0x200006F0**; tick counter at
  0x200006F4; auto power-off at 12000 ticks (= 60 s); the auto-off literal is at 0x0800615C.
- Key scanner queues `(bit+2)*10 + event`; **TEST = bit 1**: `0x21` short press (starts a test),
  `0x25` held (power off); Zener = bit 2 `0x2B`. The main loop reads the key queue by a **BL at
  0x0800B964** that calls the scanner at **0x080051E0** (`0x080051E1` as a Thumb pointer).
- Why the `Check Pin` debug prints must stay: each ~4 ms of UART inside the pin probe acts as settling
  time; removing them made a 1 MΩ resistor read as 2 pF. (We already keep that line; this is the why.)
- IR edge ISR is vector IRQ8 (EXTI line 11, image offset 0x60); stock NEC decoder 0x08004848–0x08004978;
  dead-code regions it reuses: ASCII font glyphs `{|}~ XYZ[\]^ ;<=>?@`, GBK glyph slots at 0x0800F48E/0x0800F490
  (58×26 bytes, only entry 33 "欧/ohm" used), and the NEC decoder once redirected. (IR is out of scope
  for us, but these dead regions are candidate code space if we ever run out of cave — see below.)

## PC-triggered test: the `#T` serial command (to be ported, not yet done)

Goal the user asked for: let the PC **start a measurement** (and optionally auto-repeat) instead of
pressing TEST by hand — a real help when sorting a bag of transistors. The external project implements
exactly this; the design below is what we would port. **Not implemented in our patch yet.**

### How the external project does it (recipe)

Its firmware enables USART1 **receive** and hooks the main loop's key read:

1. **Enable RX.** USART1 is TX-only in stock. In the USART init it changes two words (at 0x08008F5C
   and 0x08008F80) so GPIO pins become PA9+PA10 (`0x200`→`0x600`) and USART mode TX→TX|RX. RX is PA10.
2. **Hook the key read.** The BL at **0x0800B964** (main loop → key scanner `0x080051E0`) is retargeted
   to a `key_hook` that: calls the real scanner; if no real key, polls USART1 RX (SR bit5 `0x20` at
   0x40013800, data at 0x40013804); parses `#<letter>[number]<CR/LF>`; for `#T` returns the TEST
   code `0x21`, which the main loop then handles exactly like the button. Protocol:
   - `#T` run a test · `#R<s>` repeat every s seconds · `#A<s>` auto power-off after s idle · `#O` off
     now · `#?` status. Reply `#<letter> R=<s> A=<s> P=<page>`.
   - The USART buffers only one byte and the loop polls slowly, so the **PC must send one byte at a
     time and wait for the echo** (each received byte is echoed with bit 7 set, `byte|0x80`, which is
     unambiguous because screen text is plain ASCII). Command state lives in free RAM at 0x20001F04,
     guarded by a magic word because boot does not clear that RAM.

### Why it does not drop into our patch as-is

- **Cave space.** Our v1.1.0 patch already uses 60 of the 68 free bytes before the calibration record
  (8 bytes spare). `key_hook` is a couple hundred bytes of code plus RAM state — it does not fit in our
  cave. Fitting it needs the dead-code regions above (font/GBK/NEC), which our binary-hook patcher does
  not manage; the external project's gcc+linker approach places code there deliberately.
- **Different hook site.** Our patch only hooks the 6 LCD draw routines. This needs two more edits:
  the USART-init RX enable and the key-read BL at 0x0800B964 — both new to our patcher, each needing
  its own signature + emulator check (RX enable: assert the two init words; key hook: emulate that the
  main loop still gets a real key through, and that `#T` yields 0x21).

### If we port it

Minimal version (just `#T`, drop repeat/auto-off to save space): enable RX (2 words), hook 0x0800B964
to a small stub that `if (RX has a '#T...') return 0x21 else return realscan()`, place the stub in a
dead region (the NEC decoder at 0x08004848 is the largest clean block and IR is unwanted anyway).
Add a `send_test()` to `lcr_mcp_server.py` / `lcr_serial.py` that writes `#T\n` byte-by-byte honouring
the `|0x80` echo. Keep the one-byte-at-a-time rule. This would let the MCP offer a "run a test now"
tool so the agent can drive a sort without the user pressing TEST each time. Until then, the user
presses TEST and tells the agent when a reading is ready.
