"""Read the patched FNIRSI LCR-P1 serial output and print one line per measurement.

The patched firmware sends one line per LCD text/unit/number draw call:
    S<text>   N<integer>   F<float hex>,<digits> (2 decimals)   G<float hex>,<digits> (1 decimal)
plus the original pin-scan debug trace ("a, b, c"), which is ignored.
Draw calls arriving within --gap seconds of each other form one screen. Result
screens are parsed into fields; the idle screen and "Test-In-Process" are skipped.

    16:12:55  Diode  pins 3 1  Vf=265 mV  Ir=51.7 nA  Cap=5 pF

With --csv, each result is appended as one row. Field columns hold SI values
(V, A, F, ohm, H, %), so they can be used directly in a spreadsheet.

Usage:
    uv run --no-project --with pyserial python lcr_serial.py            (finds the CH340 itself)
    uv run --no-project --with pyserial python lcr_serial.py COM9 --csv measurements.csv --raw
"""
import argparse
import csv
import os
import struct
import sys
import time

# Screen titles drawn by the firmware. A title made of two draw calls is joined.
TITLES = {
    "Resistance", "Two Resistance", "Capacitance", "Inductor", "Diode", "Two diode", "Battery",
    "Transistor(NPN)", "Transistor(PNP)", "Thyristor(one way)", "Thyristor(bothway)",
    "Infrared Decoding", "Calibration", "Calibration page",
}
TITLE_PREFIXES = {"Field-Effect", "Voltage Regulator", "Voltage Regulation"}
# FET screens name the device in a second string, e.g. "Tube(N-E-MOS)". The MOSFET screen
# draws it BEFORE "Field-Effect" (FUN_0800D804, v1.1.0), so it is searched in the whole screen.
FET_SUBTITLE = "Tube"
# Pin letters drawn next to the symbol; never part of a title.
PIN_LETTERS = {"G", "S", "D", "A", "K", "B", "C", "E", "T1", "T2"}
SKIP = {"Test-In-Process", "Waiting"}
ERRORS = {"Unknown/No Component", "/Or damaged", "/Damaged"}

# Field labels (without the trailing colon) in CSV column order.
LABELS = ["R", "L", "C", "Vf", "Vf1", "Vf2", "Ir", "Cap", "esr", "vloss", "hFE", "Ie", "Ube",
          "Id", "Vg", "Idss", "Vt", "Cg", "Rds", "Uf", "Vext", "Bat", "R_value", "L_value",
          "Address Code", "Command Code"]
# "value:" means R on the resistance screen and L on the inductor screen.
VALUE_ALIAS = {"Resistance": "R", "Inductor": "L"}

PREFIX = {"p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "m": 1e-3, "": 1.0, "k": 1e3, "K": 1e3, "M": 1e6}
BASE_UNITS = ("Ω", "F", "H", "V", "A", "%")


def parse_unit(text):
    """'mV' -> (1e-3, 'V'); 'KΩ' -> (1e3, 'Ω'); None if text is not a unit."""
    t = text.rstrip(":").strip()
    for base in BASE_UNITS:
        if t.endswith(base) and t[:-len(base)] in PREFIX:
            return PREFIX[t[:-len(base)]], base, t
    return None


def f32(x):
    """Round a Python float to the nearest float32 (ties to even), as the firmware's soft-float does."""
    return struct.unpack("<f", struct.pack("<f", x))[0]


def firmware_decimal(bits, digits, tag):
    """Reproduce the LCD text of lcd_show_float (F) and lcd_show_float_b (G).

    F: n = trunc(v * 100) as uint16, shown as the last `digits` digits with 2 decimals
       (digits 1 or 2 are raised to 3).
    G: same with v * 10 and 1 decimal (digits 1 is raised to 2).
    """
    value = struct.unpack("<f", struct.pack("<I", bits))[0]
    scale, decimals, min_digits = (100.0, 2, 3) if tag == "F" else (10.0, 1, 2)
    n = max(digits, min_digits)
    raw = int(f32(value * scale)) & 0xFFFF
    shown = str(raw % 10 ** n).zfill(n)
    return f"{shown[:-decimals]}.{shown[-decimals:]}"


def decode(line):
    """Return (kind, text, value) for one protocol line, or None to ignore it."""
    if not line:
        return None
    tag, body = line[0], line[1:]
    if tag == "S":
        # Unit strings are GBK; the firmware draws "欧" (ohm) as the Ohm sign.
        text = body.encode("latin-1").decode("gbk", errors="replace").replace("欧", "Ω").strip()
        return ("S", text, None) if text else None
    if tag == "N" and body.lstrip("-").isdigit():
        return ("N", body, int(body))
    if tag in "FG":
        try:
            bits, digits = body.split(",")
            text = firmware_decimal(int(bits, 16), int(digits), tag)
            return ("N", text, float(text))
        except ValueError:
            return None
    return None  # pin-scan trace and anything unknown


def merge_decimal_points(tokens):
    """The firmware draws 998.4 as N'998', S'.', N'4': join them."""
    out = []
    for tok in tokens:
        if (len(out) >= 2 and tok[0] == "N" and out[-1][:2] == ("S", ".") and out[-2][0] == "N"):
            out.pop()
            whole = out.pop()
            text = f"{whole[1]}.{tok[1]}"
            out.append(("N", text, float(text)))
        else:
            out.append(tok)
    return out


def parse_screen(tokens):
    """Return None for screens to skip, else dict(type, pins, fields, error)."""
    tokens = merge_decimal_points(tokens)
    texts = [t[1] for t in tokens if t[0] == "S"]
    if not texts or all(t in SKIP for t in texts):
        return None
    if any(t in ERRORS for t in texts):
        return {"type": "Unknown/No Component", "pins": "", "fields": [], "error": True}

    # Title.
    i = 0
    while i < len(tokens) and not (tokens[i][0] == "S" and (tokens[i][1] in TITLES or tokens[i][1] in TITLE_PREFIXES)):
        i += 1
    if i == len(tokens):
        return None  # idle screen (pin labels only) or a screen we do not know
    title = tokens[i][1]
    i += 1
    if title == "Field-Effect":
        subtitle = next((t for t in texts if t.startswith(FET_SUBTITLE)), None)
        if subtitle:
            title = f"{title} {subtitle}"
    elif title in TITLE_PREFIXES and i < len(tokens) and tokens[i][0] == "S" \
            and tokens[i][1] not in PIN_LETTERS:
        title = f"{title} {tokens[i][1]}"
        i += 1

    # Pins: numbers and pin letters before the first label.
    pins = []
    while i < len(tokens) and not (tokens[i][0] == "S" and tokens[i][1].endswith(":") and parse_unit(tokens[i][1]) is None):
        if not (tokens[i][0] == "S" and tokens[i][1].startswith(FET_SUBTITLE)):
            pins.append(tokens[i][1])
        i += 1

    # label -> number -> optional unit.
    fields = []
    label = None
    for kind, text, value in tokens[i:]:
        if kind == "S" and text.endswith(":") and parse_unit(text) is None:
            label = text[:-1].strip()
            if label == "value":
                label = VALUE_ALIAS.get(title, label)
        elif kind == "N" and label is not None:
            fields.append({"label": label, "text": text, "value": value, "unit": "", "si": value})
        elif kind == "S" and fields and fields[-1]["label"] == label and not fields[-1]["unit"]:
            unit = parse_unit(text)
            if unit:
                scale, base, shown = unit
                fields[-1].update(unit=shown, si=fields[-1]["value"] * scale, base=base)
    # Zener mode draws progress screens with a title but no value: the mode screen
    # "Voltage Regulation Diode", and the same title above "Test-In-Process". The result
    # screen is titled "Voltage Regulator Diode" and carries Vext. Seen on hardware.
    if not fields and (title.startswith("Voltage Regulation") or any(t in SKIP for t in texts)):
        return None
    return {"type": title, "pins": pair_pins(pins), "fields": fields, "error": False}


def pair_pins(pins):
    """Three-pin screens draw the letters first, then the numbers: 'B C E 2 3 1' -> 'B2 C3 E1'."""
    half = len(pins) // 2
    letters, numbers = pins[:half], pins[half:]
    if half and len(pins) % 2 == 0 and all(p.isalpha() or p in ("T1", "T2") for p in letters) \
            and all(p.isdigit() for p in numbers):
        return " ".join(f"{a}{b}" for a, b in zip(letters, numbers))
    return " ".join(pins)


def format_screen(s):
    parts = [s["type"]]
    if s["pins"]:
        parts.append(f"pins {s['pins']}")
    parts += [f"{f['label']}={f['text']}{(' ' + f['unit']) if f['unit'] else ''}" for f in s["fields"]]
    return "  ".join(parts)


class ScreenGrouper:
    """Split the byte stream into lines, decode them and group the tokens into screens.

    A screen ends after `gap` seconds without a protocol line. It is then parsed and
    passed to on_screen(result), unless parse_screen skips it. on_raw(line), if given,
    gets every received line, including the ignored ones.
    """

    def __init__(self, gap, on_screen, on_raw=None):
        self.gap, self.on_screen, self.on_raw = gap, on_screen, on_raw
        self.screen, self.last, self.buf = [], 0.0, b""

    def feed(self, chunk, now):
        """Process one read() result. An empty chunk means the read timed out."""
        if not chunk:
            if self.screen and now - self.last > self.gap:
                self.flush()
            return
        self.buf += chunk
        while b"\n" in self.buf:
            raw, self.buf = self.buf.split(b"\n", 1)
            line = raw.decode("latin-1").rstrip("\r")
            if self.on_raw:
                self.on_raw(line)
            tok = decode(line)
            if tok:
                self.screen.append(tok)
                self.last = now

    def flush(self):
        tokens, self.screen = self.screen, []
        result = parse_screen(tokens) if tokens else None
        if result is not None:
            self.on_screen(result)

    def reset(self):
        """Port lost: finish the current screen and drop any partial line."""
        self.flush()
        self.buf = b""


# The tester's USB-serial bridge is a WCH CH340 (VID 1A86, PID 7523). The COM number Windows
# gives it changes with the USB socket, so "auto" finds it by its USB ids instead.
AUTO_PORT = "auto"
CH340_IDS = {(0x1A86, 0x7523)}


def find_port():
    """Return the device name of the first connected CH340 (e.g. 'COM9'), or None."""
    from serial.tools import list_ports
    for p in sorted(list_ports.comports(), key=lambda p: p.device):
        if (p.vid, p.pid) in CH340_IDS:
            return p.device
    return None


def run_reader(port, on_screen, baud=115200, gap=0.3, on_raw=None, on_status=None, stop=None,
               open_port=None, on_port=None):
    """Read `port` and call on_screen(result) for each parsed screen.

    The tester's auto power-off also unpowers the CH340, so the port vanishes and
    comes back at the next power-on: keep reopening it. on_status(event, detail) gets
    "waiting" (open failed, detail = error), "connected" and "disconnected".
    Runs until `stop` (a threading.Event) is set, or forever if stop is None.
    open_port() returns an open pyserial-like object; the default opens `port` with
    serial.serial_for_url, so URLs such as loop:// also work.
    port="auto" looks for the CH340 by USB id before each open attempt, so the reader
    follows the tester to another COM number when it is replugged; on_port(device) is
    called with the device actually opened.
    """
    import serial

    if open_port is None:
        def open_port():
            device = port
            if port == AUTO_PORT:
                device = find_port()
                if device is None:
                    raise serial.SerialException(
                        "no CH340 (USB 1A86:7523) found: tester off or unplugged?")
            ser = serial.serial_for_url(device, baud, timeout=0.05)
            if on_port:
                on_port(device)
            return ser
    status = on_status or (lambda event, detail="": None)
    stopped = stop.is_set if stop else (lambda: False)
    grouper = ScreenGrouper(gap, on_screen, on_raw)
    waiting = False
    try:
        while not stopped():
            try:
                ser = open_port()
            except serial.SerialException as e:
                if not waiting:
                    status("waiting", str(e))
                    waiting = True
                if stop:
                    stop.wait(1)
                else:
                    time.sleep(1)
                continue
            waiting = False
            status("connected", "")
            try:
                with ser:
                    while not stopped():
                        grouper.feed(ser.read(256), time.monotonic())
            except serial.SerialException as e:
                grouper.reset()
                status("disconnected", str(e))
    finally:
        grouper.flush()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("port", nargs="?", default=AUTO_PORT,
                    help="serial port, e.g. COM9; default 'auto' finds the tester's CH340 by USB id")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--gap", type=float, default=0.3, help="seconds of silence that end a screen")
    ap.add_argument("--csv", help="append each result to this CSV file")
    ap.add_argument("--raw", action="store_true", help="also print every raw protocol line")
    args = ap.parse_args()
    # Windows consoles default to cp1252, which has no Ω.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    writer = None
    if args.csv:
        new = not os.path.exists(args.csv) or os.path.getsize(args.csv) == 0
        csv_file = open(args.csv, "a", newline="", encoding="utf-8")
        writer = csv.writer(csv_file)
        if new:
            writer.writerow(["time", "type", "pins", *LABELS, "display"])
            csv_file.flush()

    def on_screen(result):
        text = format_screen(result)
        print(f"{time.strftime('%H:%M:%S')}  {text}", flush=True)
        if writer:
            si = {f["label"]: f"{f['si']:.6g}" for f in result["fields"]}
            writer.writerow([time.strftime("%Y-%m-%d %H:%M:%S"), result["type"], result["pins"],
                             *[si.get(label, "") for label in LABELS], text])
            csv_file.flush()

    current = {"port": args.port}

    def on_port(device):
        current["port"] = device

    def on_status(event, detail=""):
        p = current["port"]
        messages = {
            "waiting": f"waiting for {p}... (Ctrl+C to stop)" + (f" [{detail}]" if detail else ""),
            "connected": f"listening on {p} @ {args.baud} (Ctrl+C to stop)",
            "disconnected": f"{p} disconnected (tester off?)",
        }
        print(messages[event], file=sys.stderr, flush=True)

    def on_raw(line):
        print(f"    raw {line!r}", file=sys.stderr, flush=True)

    try:
        # run_reader flushes the last screen on its way out, including on Ctrl+C.
        run_reader(args.port, on_screen, baud=args.baud, gap=args.gap,
                   on_raw=on_raw if args.raw else None, on_status=on_status, on_port=on_port)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
