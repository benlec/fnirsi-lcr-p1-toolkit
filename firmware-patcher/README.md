# firmware-patcher

Patches an official FNIRSI LCR-P1 firmware image so the meter streams every value it draws on
its LCD over the USB-C serial port (115200 8N1). This is what makes the `lcr-p1-mcp` reader
possible: stock firmware sends nothing.

## Contents

| Path | Role |
|---|---|
| `patch_firmware.py` | Locates the hook points by content, builds the patch, emulates both the original and patched images (Unicorn, Cortex-M), and writes the patched `.BIN` + a report **only if every check passes**. |
| `firmwares/` | Official FNIRSI images (v1.0.8, v1.0.9, v1.1.0) + `Update log.txt`. Not produced here; downloaded from FNIRSI. |
| `out/` | Patched images (`*_serial.BIN`) and per-version reports (`*_serial.txt`: addresses found, cave usage, emulation results, SHA-256). |

## Usage

```powershell
# patch one image (writes into out/)
uv run --no-project --with unicorn --with capstone python patch_firmware.py "firmwares\APP_LCR-P1-EN_V1.1.0_260324.BIN"

# dry run elsewhere
uv run --no-project --with unicorn --with capstone python patch_firmware.py "firmwares\<image>.bin" -o "$env:TEMP\out.BIN"
```

`patch_firmware.py` resolves paths relative to itself and takes the image as an argument, so it
has no hard-coded paths. Reference output hash for v1.1.0: `830fb03d…8c07` (59336 bytes).

## Reverse-engineering reference

The full RE of the firmware — flash layout, key addresses, the hook/stub design, the serial
protocol, the per-version differences, and the **playbook for when a new official image breaks the
patcher** — lives in the Kiro steering document:

> `.kiro/steering/fnirsi-lcr-p1-serial-patch.md`

That steering is the single source of truth for firmware knowledge; update it (not a copy here)
when a new firmware version is reverse-engineered. Flashing uses FNIRSI's `BootTool.exe`.

## Relationship to the other blocks

- **`lcr-p1-mcp/`** — consumes the serial stream this patch produces (reader + MCP server + cards).
- **`datasheet-explorer/`** — unrelated (reads datasheet PDFs); no dependency either way.
