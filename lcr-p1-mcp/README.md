# lcr-p1-mcp

An MCP server that exposes the measurements of a **FNIRSI LCR-P1** component tester to an agent
(Kiro). The tester talks over USB serial (CH340 bridge, USB id `1A86:7523`) once it runs the
patched firmware from `../firmware-patcher/`. The server finds that port by itself.

The server logs every test continuously in the background. The user tests parts at their own pace,
and the agent reads what is stored. No tool waits or blocks.

## Prerequisites

- A LCR-P1 flashed with a patched image (`../firmware-patcher/out/*_serial.BIN`). The stock firmware
  sends nothing useful on the serial port.
- [uv](https://docs.astral.sh/uv/). Dependencies (`fastmcp`, `pyserial`) are declared inline in
  `lcr_mcp_server.py`, so `uv run` installs them. No pip, no manual venv.
- Only one process can hold the serial port at a time. Close the CLI reader before starting the
  server, and the reverse.

## Run

As an MCP server, in `.kiro/settings/mcp.json` (start from `../.kiro/settings/mcp.json.sample`):

```json
"lcr-p1": {
  "command": "uv",
  "args": ["run", "C:\\path\\to\\fnirsi-lcr-p1-toolkit\\lcr-p1-mcp\\lcr_mcp_server.py"]
}
```

Without `--port`, the server looks for the CH340 by USB id before each connection attempt. Windows
gives it a different COM number depending on the USB socket, so this avoids a hardcoded port that
silently reads nothing (for example an Intel AMT `COM3`). `get_status` reports the device actually
opened in `device`. Add `"--port", "COM9"` only to force a port.

Options:

| Option | Default | Meaning |
|---|---|---|
| `--port` | `$LCR_PORT` or `auto` | `auto` (find the CH340 by USB id), a serial port, or a pyserial URL. |
| `--baud` | 115200 | Must match the patched firmware. |
| `--gap` | 0.3 | Seconds of silence that end a screen. |
| `--history` | 200 | Measurements kept in memory. |
| `--history-file` | `$LCR_HISTORY_FILE` or `lcr_history.json` here | JSON cache persisted across restarts. `''` disables it. |

The port is reopened every second when it disappears (auto power-off also unpowers the CH340).

Standalone reader, without MCP (prints one line per measurement, optional CSV in SI units):

```powershell
uv run --no-project --with pyserial python lcr_serial.py
uv run --no-project --with pyserial python lcr_serial.py COM9 --csv measurements.csv --raw
```

## Tools

| Tool | Use |
|---|---|
| `show_last_measurement(style)` | One part the user just tested: latest record plus its component-card SVG. Check `age_s` to avoid a stale card. |
| `measure_batch(count)` | Several parts (matching, sorting): the last `count` records, without cards. |
| `list_measurements(limit, type_filter)` | Stored records, oldest first. `type_filter="transistor"` matches NPN and PNP. |
| `draw_measurement(measurement_id, style)` | Render one record as an SVG card (a card not shown yet). To show a card already in the chat again, re-embed its artifact instead. |
| `set_part_number(part_number, note, measurement_id)` | Attach the part the user believes it is ("2N5089"). A claim to verify, not a fact. |
| `delete_measurements(measurement_ids)` | Remove only the listed records (memory and `lcr_history.json`). Ids are never reused. |
| `clear_measurements()` | Empty the history. Ids keep increasing, also across a restart. |
| `get_status()` | Reader state (`waiting` = port missing or busy, `connected`, ...). |

`style` is `iec` (rectangle resistor) or `ieee` (zigzag); the default follows the locale.

Kiro IDE does not render an image returned by an MCP tool. To show a card, the agent passes the SVG
string to its own artifact tool.

### What a record contains

- `id`, `timestamp`, `type` (the firmware screen title, e.g. `Transistor(NPN)`), `pins`, and the
  fields with `value`/`unit` as shown on the LCD and `si`/`si_unit` in base SI units.
- `interpretation`: what each value means, how the tester biased it, and how that differs from the
  datasheet test condition (from `lcr_interpret.py`).
- `tester_spec`: the fields and range the manufacturer documents for that type (manual section 3.2).
- `plausibility: {ok: false, reason}` when the reading is incoherent for its type, usually an IC
  outside the tester's domain. Do not run a conformance check on such a record.
- `part_number` / `note` when declared with `set_part_number`.

Bad contacts (`Unknown/No Component`) are not stored and do not consume an id.

## Files

| Path | Role |
|---|---|
| `lcr_mcp_server.py` | FastMCP stdio server. A background thread runs the reader and fills the history. Logs go to stderr. |
| `lcr_serial.py` | Serial protocol reader: groups draw calls into screens, parses titles, fields, units and pins. Also a CLI. |
| `lcr_interpret.py` | Hardcoded tester knowledge: `interpretation`, `tester_spec`, `plausibility`. |
| `lcr_draw.py` | Component-card SVG (symbols match the FNIRSI screen). |
| `lcr_store.py` | JSON persistence of the history (versioned envelope, capped at 200). |
| `lcr_history.json` | The persisted history. User data, git-ignored. |
| `test_lcr_mcp.py` | Tests, no hardware needed (fake port or pyserial `loop://`). |
| `docs/test-bench-*.md` | Reverse-engineered test conditions per component type (bias, currents, firmware display quirks). |

## Tests

```powershell
uv run --no-project --with pytest --with pyserial --with fastmcp pytest test_lcr_mcp.py -v
```

## Limits

The LCR-P1 measures at a single low-current bias point (for example hFE at Ic of about 2 mA). It can
flag a part whose values are incoherent with its datasheet, but it cannot prove a part is genuine.
Some values need correcting before use (JFET Idss above 1 mA is shown ÷10, diode `Cap` is not
junction capacitance). See `docs/`.
