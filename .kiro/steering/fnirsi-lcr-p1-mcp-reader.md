---
inclusion: fileMatch
fileMatchPattern: ["lcr-p1-mcp/**/*.py", "lcr-p1-mcp/**/*.md"]
---

# LCR-P1 PC side: serial reader and MCP server

Use this file when working on `lcr-p1-mcp/` (reader, MCP server, interpretation, persistence).
The firmware side that produces the serial lines is in steering `fnirsi-lcr-p1-serial-patch.md`.

## Files

| Path | Role |
|---|---|
| `lcr-p1-mcp/lcr_serial.py` | PC reader of the serial protocol. Prints one line per screen, optional CSV. |
| `lcr-p1-mcp/lcr_draw.py` | Renders a measurement as a "component card" SVG (symbols per type). |
| `lcr-p1-mcp/lcr_interpret.py` | Hardcoded LCR-P1 knowledge: per-measurement `interpretation` (value meaning + FNIRSI bias + datasheet grandeur + condition gap), `tester_spec` (manual section 3.2), and `plausibility` (flags a reading incoherent for its claimed type = out-of-domain IC). Source is the test-bench docs, not guesses. |
| `lcr-p1-mcp/lcr_store.py` | Disk persistence of the measurement history (JSON, versioned envelope, capped at 200). |
| `lcr-p1-mcp/lcr_history.json` | Persisted cache (git-ignored): last 200 correctly-detected measurements, with user-declared `part_number`/`note`. Reloaded at startup so history survives an MCP-server restart. Bad contacts and SVG are not stored. |

`lcr-p1-mcp/lcr_mcp_server.py` (FastMCP, stdio) reuses `lcr_serial.py` through
`ScreenGrouper` and `run_reader`; its tests are in `test_lcr_mcp.py` (no hardware needed). Each stored
record is enriched by `lcr_interpret.py` (`interpretation`, `tester_spec`, `plausibility`) and
persisted by `lcr_store.py`. `Unknown/No Component` readings are dropped (not stored). The tool
`set_part_number(part_number, note=None, measurement_id=None)` attaches the user-declared reference to
a measurement. Non-persistent flag: `--history-file ''` disables the cache (used by the tests).

## Serial protocol (sent by the patched firmware)


| Line | Source | Arguments |
|---|---|---|
| `S%s\n` | lcd_show_string and both GBK routines | r2 = string (GBK bytes kept raw) |
| `N%d\n` | lcd_show_num | r2 = value |
| `F%x,%d\n` | lcd_show_float | r2 = float32 bits, r3 = digits |
| `G%x,%d\n` | lcd_show_float_b | r2 = float32 bits, r3 = digits |

The original pin-scan line `%d, %d, %d\n` is still sent.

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

Reader command (only when COM3 is free; never open COM3 while another process holds it):

```powershell
uv run --no-project --with pyserial python lcr_serial.py COM3 --raw
```
