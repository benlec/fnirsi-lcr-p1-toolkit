"""Hardware-free tests for lcr_serial.py and lcr_mcp_server.py.

    uv run --no-project --with pytest --with pyserial --with fastmcp pytest test_lcr_mcp.py -v

No real serial port is opened: lines come from a fake port object or pyserial's loop://.
"""
import asyncio
import os
import queue
import sys
import threading
import time

import pytest
import serial

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import lcr_serial  # noqa: E402
from lcr_serial import ScreenGrouper, decode, format_screen, parse_screen, run_reader  # noqa: E402
from lcr_mcp_server import LcrMonitor, create_server  # noqa: E402

DIODE = ["SDiode", "N3", "N1", "SVf:", "N262", "SmV:", "SIr:", "G427a0000,3", "SnA", "SCap:", "N5", "SpF"]
DIODE_TEXT = "Diode  pins 3 1  Vf=262 mV  Ir=62.5 nA  Cap=5 pF"
NPN = ["STransistor(NPN)", "SB", "SC", "SE", "N2", "N3", "N1", "ShFE:", "N232", "SIe:", "F4006b852,3",
       "SmA", "SUbe:", "N647", "SmV"]
NPN_TEXT = "Transistor(NPN)  pins B2 C3 E1  hFE=232  Ie=2.10 mA  Ube=647 mV"


def wire(lines):
    """Encode protocol lines as the firmware sends them (CRLF)."""
    return b"".join(line.encode("latin-1") + b"\r\n" for line in lines)


def parse_lines(lines):
    return parse_screen([t for t in map(decode, lines) if t])


# --- parsing ------------------------------------------------------------------

def test_decode_ignores_pin_scan_and_garbage():
    assert decode("3, 1, 2") is None
    assert decode("") is None
    assert decode("Nabc") is None
    assert decode("Fzz,3") is None
    assert decode("N262") == ("N", "262", 262)


def test_example_diode():
    r = parse_lines(DIODE)
    assert format_screen(r) == DIODE_TEXT
    assert r["type"] == "Diode" and r["pins"] == "3 1" and not r["error"]
    ir = {f["label"]: f for f in r["fields"]}["Ir"]
    assert ir["text"] == "62.5" and ir["unit"] == "nA" and ir["si"] == pytest.approx(62.5e-9)


def test_example_npn():
    r = parse_lines(NPN)
    assert format_screen(r) == NPN_TEXT
    f = {f["label"]: f for f in r["fields"]}
    assert f["hFE"]["si"] == 232 and f["hFE"]["unit"] == ""
    assert f["Ie"]["si"] == pytest.approx(2.10e-3)
    assert f["Ube"]["si"] == pytest.approx(0.647)


def _f(v, digits=3):
    import struct
    return f"F{struct.unpack('<I', struct.pack('<f', v))[0]:x},{digits}"


def test_example_mosfet_title_and_pins():
    # Draw order of the N-E-MOS screen (FUN_0800D804): subtitle, "Field-Effect", symbol pins.
    lines = ["STube(N-E-MOS)", "SField-Effect", "SG", "SS", "SD", "N2", "N3", "N1",
             "SVt:", _f(2.4801), "SV", "SCg:", "N33", "SpF", "SRds:", "N1", "S.", "N9", "S\xc5\xb7",
             "SUf:", "N677", "SmV"]
    r = parse_lines(lines)
    assert r["type"] == "Field-Effect Tube(N-E-MOS)"
    assert r["pins"] == "G2 S3 D1"
    f = {f["label"]: f for f in r["fields"]}
    assert f["Vt"]["si"] == pytest.approx(2.48) and f["Rds"]["si"] == pytest.approx(1.9)


def test_voltage_regulator_title_still_joined():
    r = parse_lines(["SVoltage Regulator", "SDiode", "N1", "N3", "SVext:", _f(5.2401), "SV"])
    assert r["type"] == "Voltage Regulator Diode" and r["pins"] == "1 3"


def test_zener_progress_screens_skipped():
    # Seen on hardware (measurements 15, 16, 18): mode screen and in-progress screen.
    assert parse_lines(["SVoltage Regulation", "SDiode"]) is None
    assert parse_lines(["SVoltage Regulation", "SDiode", "STest-In-Process"]) is None
    r = parse_lines(["SVoltage Regulator", "SDiode", "SK", "SA", "SVext:", _f(5.2901), "SV"])
    assert r["type"] == "Voltage Regulator Diode" and r["fields"][0]["text"] == "5.29"


def test_skipped_screens():
    assert parse_lines(["STest-In-Process"]) is None
    assert parse_lines(["SWaiting"]) is None
    assert parse_lines(["N1", "N2", "N3"]) is None           # idle screen: pin numbers only
    assert parse_lines(["3, 1, 2"]) is None
    unknown = parse_lines(["SUnknown/No Component", "S/Or damaged"])
    assert unknown["type"] == "Unknown/No Component" and unknown["error"]


# --- grouping -----------------------------------------------------------------

def test_grouper_splits_on_gap_and_skips():
    out, raw = [], []
    g = ScreenGrouper(0.3, out.append, raw.append)
    g.feed(wire(["STest-In-Process"]), 0.0)
    g.feed(b"", 0.5)                                         # skipped screen ends
    data = wire(["3, 1, 2"] + DIODE)
    g.feed(data[:7], 1.0)                                    # a line split across reads
    g.feed(data[7:], 1.1)
    g.feed(b"", 1.3)                                         # 0.2 s < gap: same screen
    assert out == []
    g.feed(wire(NPN), 1.9)                                   # no empty read between: still one screen
    g.feed(b"", 2.5)
    assert len(out) == 1                                     # Diode+NPN tokens merged into one screen
    assert "3, 1, 2" in raw and "STest-In-Process" in raw


def test_grouper_two_screens():
    out = []
    g = ScreenGrouper(0.3, out.append)
    g.feed(wire(DIODE), 0.0)
    g.feed(b"", 0.31)
    g.feed(wire(["STest-In-Process"]), 1.0)
    g.feed(b"", 1.4)
    g.feed(wire(NPN), 2.0)
    g.feed(b"", 2.2)
    assert [format_screen(r) for r in out] == [DIODE_TEXT]
    g.feed(b"", 2.4)
    assert [format_screen(r) for r in out] == [DIODE_TEXT, NPN_TEXT]


def test_pin_scan_line_does_not_extend_screen():
    out = []
    g = ScreenGrouper(0.3, out.append)
    g.feed(wire(DIODE), 0.0)
    g.feed(wire(["1, 2, 3"]), 0.25)                          # ignored line, `last` stays 0.0
    g.feed(b"", 0.35)
    assert [format_screen(r) for r in out] == [DIODE_TEXT]


def test_reset_drops_partial_line():
    out = []
    g = ScreenGrouper(0.3, out.append)
    g.feed(wire(DIODE) + b"SCap", 0.0)
    g.reset()
    assert [format_screen(r) for r in out] == [DIODE_TEXT]
    assert g.buf == b"" and g.screen == []


# --- reconnect loop -----------------------------------------------------------

class FakePort:
    """pyserial-like port: returns the given chunks (a float = sleep then empty read), then fails."""

    def __init__(self, chunks):
        self.chunks = list(chunks)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, n):
        if not self.chunks:
            raise serial.SerialException("device unplugged")
        c = self.chunks.pop(0)
        if isinstance(c, float):
            time.sleep(c)
            return b""
        return c


def test_run_reader_reconnects():
    stop = threading.Event()
    events, out = [], []
    opens = iter([
        serial.SerialException("could not open port"),
        FakePort([wire(DIODE), 0.15, wire(NPN)]),            # NPN is flushed by the disconnect
        serial.SerialException("could not open port"),
    ])

    def open_port():
        item = next(opens, None)
        if item is None or isinstance(item, Exception):
            if item is None:
                stop.set()
                raise serial.SerialException("done")
            raise item
        return item

    run_reader("FAKE", out.append, gap=0.1, on_status=lambda e, d="": events.append(e), stop=stop,
               open_port=open_port)
    assert [format_screen(r) for r in out] == [DIODE_TEXT, NPN_TEXT]
    assert events == ["waiting", "connected", "disconnected", "waiting"]


class _PortInfo:
    def __init__(self, device, vid=None, pid=None):
        self.device, self.vid, self.pid = device, vid, pid


def test_find_port_picks_the_ch340(monkeypatch):
    from serial.tools import list_ports
    ports = [_PortInfo("COM3"), _PortInfo("COM7"), _PortInfo("COM9", 0x1A86, 0x7523),
             _PortInfo("COM12", 0x0403, 0x6001)]
    monkeypatch.setattr(list_ports, "comports", lambda: ports)
    assert lcr_serial.find_port() == "COM9"
    monkeypatch.setattr(list_ports, "comports", lambda: ports[:2])
    assert lcr_serial.find_port() is None


def test_run_reader_auto_follows_the_ch340(monkeypatch):
    """port='auto': no CH340 -> waiting; once it appears, its device is opened and reported."""
    stop = threading.Event()
    found = iter([None, "COM9"])
    monkeypatch.setattr(lcr_serial, "find_port", lambda: next(found, None))
    opened, events, devices, out = [], [], [], []

    def fake_open(device, baud, timeout):
        opened.append(device)
        stop.set()
        return FakePort([wire(DIODE)])

    monkeypatch.setattr(serial, "serial_for_url", fake_open)
    monkeypatch.setattr(lcr_serial.time, "sleep", lambda s: None)
    stop_wait = stop.wait
    monkeypatch.setattr(stop, "wait", lambda t=None: stop_wait(0))
    run_reader("auto", out.append, gap=0.1, on_status=lambda e, d="": events.append(e),
               stop=stop, on_port=devices.append)
    assert opened == ["COM9"] and devices == ["COM9"]
    assert events[:2] == ["waiting", "connected"]


def test_run_reader_loop_url():
    port = serial.serial_for_url("loop://", timeout=0.05)
    port.write(wire(["STest-In-Process"]))
    stop = threading.Event()
    q = queue.Queue()
    t = threading.Thread(target=run_reader, args=("loop://", q.put),
                         kwargs=dict(gap=0.1, stop=stop, open_port=lambda: port), daemon=True)
    t.start()
    time.sleep(0.3)
    port.write(wire(DIODE))
    try:
        assert format_screen(q.get(timeout=3)) == DIODE_TEXT
    finally:
        stop.set()
        t.join(3)
    assert not t.is_alive() and q.empty()


# --- monitor ------------------------------------------------------------------

def test_latest_and_age():
    m = LcrMonitor("FAKE")
    assert m.latest() is None                                # nothing yet
    rec = m.add(parse_lines(NPN))
    assert m.latest()["id"] == rec["id"]
    age = m.age_s(rec["id"])
    assert age is not None and 0 <= age < 1.0
    assert m.age_s(999) is None                              # unknown id


def test_batch_returns_last_n():
    m = LcrMonitor("FAKE")
    for _ in range(3):
        m.add(parse_lines(NPN))
    last2 = m.list(limit=2)                                   # what measure_batch reads
    assert [r["id"] for r in last2] == [2, 3]                 # oldest-first, last 2


def test_history_limit_and_ids():
    m = LcrMonitor("FAKE", history=3)
    for _ in range(5):
        m.add(parse_lines(DIODE))
    assert [r["id"] for r in m.list(10)] == [3, 4, 5]
    assert m.clear() == 3
    assert m.add(parse_lines(NPN))["id"] == 6


def test_delete_keeps_others_and_persists(tmp_path):
    path = str(tmp_path / "h.json")
    m = LcrMonitor("FAKE", history_path=path)
    for _ in range(5):
        m.add(parse_lines(DIODE))
    m.set_part_number("1N5817", record_id=1)
    assert m.delete([2, 3, 4, 99]) == ([2, 3, 4], [99])
    assert [r["id"] for r in m.list(10)] == [1, 5]
    assert m.get(1)["part_number"] == "1N5817"
    assert m.delete([]) == ([], [])
    m2 = LcrMonitor("FAKE", history_path=path)                # restart
    assert [r["id"] for r in m2.list(10)] == [1, 5]
    m2.delete([5])                                            # drop the newest id
    m3 = LcrMonitor("FAKE", history_path=path)
    assert m3.add(parse_lines(NPN))["id"] == 6                # ids never reused


def test_clear_then_restart_keeps_ids_increasing(tmp_path):
    path = str(tmp_path / "h.json")
    m = LcrMonitor("FAKE", history_path=path)
    m.add(parse_lines(DIODE)); m.add(parse_lines(DIODE))
    m.clear()
    assert LcrMonitor("FAKE", history_path=path).add(parse_lines(NPN))["id"] == 3


def test_restart_reapplies_current_rules_to_old_records(tmp_path):
    """Records saved by an older version: a progress screen stored as a measurement, and a
    G 1 S 1 D 1 JFET saved before plausibility existed. A restart drops the first, flags the
    second, keeps part numbers, ids and next_id, and rewrites the file."""
    import json
    path = tmp_path / "h.json"
    zero = {"text": "0", "value": 0, "unit": "mA", "si": 0.0, "si_unit": "A"}
    old = [
        {"id": 7, "timestamp": "t", "type": "Field-Effect Tube(P-JEFT)", "pins": "G 1 S 1 D 1",
         "error": False, "part_number": "J175", "note": None,
         "fields": [dict(zero, label="Id"), dict(zero, label="Idss")], "display": "x"},
        {"id": 18, "timestamp": "t", "type": "Voltage Regulation Diode", "pins": "Test-In-Process",
         "error": False, "part_number": None, "note": None, "fields": [], "display": "x"},
        {"id": 19, "timestamp": "t", "type": "Voltage Regulator Diode", "pins": "K A",
         "error": False, "part_number": None, "note": None,
         "fields": [{"label": "Vext", "text": "5.29", "value": 5.29, "unit": "V", "si": 5.29,
                     "si_unit": "V"}], "display": "x"},
    ]
    path.write_text(json.dumps({"version": 1, "max": 200, "next_id": 30, "measurements": old}),
                    encoding="utf-8")
    m = LcrMonitor("FAKE", history_path=str(path))
    assert [r["id"] for r in m.list(10)] == [7, 19]
    jfet = m.get(7)
    assert jfet["plausibility"]["ok"] is False and jfet["part_number"] == "J175"
    assert "interpretation" in jfet
    assert "plausibility" not in m.get(19)
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert [r["id"] for r in saved["measurements"]] == [7, 19] and saved["next_id"] == 30
    assert m.add(parse_lines(NPN))["id"] == 30


def test_monitor_thread_end_to_end():
    port = serial.serial_for_url("loop://", timeout=0.05)
    m = LcrMonitor("loop://", gap=0.1, open_port=lambda: port)
    m.start()
    try:
        port.write(wire(NPN))
        deadline = time.monotonic() + 3
        while m.latest() is None and time.monotonic() < deadline:
            time.sleep(0.05)
        r = m.latest()
        assert r is not None and r["display"] == NPN_TEXT and r["pins"] == "B2 C3 E1"
        assert m.status()["connected"] is True
    finally:
        m.stop()


# --- MCP tools ----------------------------------------------------------------

def call(mcp, coro_fn):
    from fastmcp import Client

    async def run():
        async with Client(mcp) as c:
            return await coro_fn(c)
    return asyncio.run(run())


def data(result):
    return result.structured_content


def test_tool_list():
    mcp = create_server(LcrMonitor("FAKE"))
    tools = call(mcp, lambda c: c.list_tools())
    assert {t.name for t in tools} == {"get_status", "show_last_measurement",
                                       "measure_batch", "list_measurements", "clear_measurements",
                                       "draw_measurement", "set_part_number", "delete_measurements"}
    assert all(t.description for t in tools)


def test_tools_outputs():
    m = LcrMonitor("FAKE")
    mcp = create_server(m)

    async def scenario(c):
        res = {}
        res["show_empty"] = data(await c.call_tool("show_last_measurement", {}))
        m.add(parse_lines(DIODE))
        m.add(parse_lines(NPN))
        res["show"] = data(await c.call_tool("show_last_measurement", {}))
        res["batch"] = data(await c.call_tool("measure_batch", {"count": 2}))
        res["list"] = data(await c.call_tool("list_measurements", {"limit": 10}))
        res["filtered"] = data(await c.call_tool("list_measurements", {"type_filter": "transistor"}))
        res["status"] = data(await c.call_tool("get_status", {}))
        m.add(parse_lines(DIODE))
        res["delete"] = data(await c.call_tool("delete_measurements", {"measurement_ids": [3, 42]}))
        res["clear"] = data(await c.call_tool("clear_measurements", {}))
        res["after"] = data(await c.call_tool("get_status", {}))
        return res

    r = call(mcp, scenario)
    # show_last_measurement with nothing stored
    assert r["show_empty"]["found"] is False and r["show_empty"]["svg"] is None and r["show_empty"]["display"] is False

    # show_last_measurement with the latest (NPN) stored: card + display flag + age
    sh = r["show"]
    assert sh["found"] is True and sh["display"] is True
    assert sh["svg"].startswith("<svg") and sh["age_s"] is not None and sh["age_s"] >= 0
    rec = sh["measurement"]
    assert rec["id"] == 2 and rec["type"] == "Transistor(NPN)" and rec["pins"] == "B2 C3 E1"
    assert rec["display"] == NPN_TEXT and rec["error"] is False and "T" in rec["timestamp"]
    ie = {f["label"]: f for f in rec["fields"]}["Ie"]
    assert ie == {"label": "Ie", "text": "2.10", "value": 2.1, "unit": "mA",
                  "si": pytest.approx(2.1e-3), "si_unit": "A"}
    hfe = {f["label"]: f for f in rec["fields"]}["hFE"]
    assert hfe["unit"] == "" and hfe["si_unit"] == "" and hfe["si"] == 232

    # measure_batch: last 2, no cards, display false
    b = r["batch"]
    assert b["display"] is False and b["count"] == 2 and b["requested"] == 2
    assert [x["id"] for x in b["measurements"]] == [1, 2]
    assert "svg" not in b

    assert [x["id"] for x in r["list"]["measurements"]] == [1, 2] and r["list"]["total_stored"] == 2
    assert [x["type"] for x in r["filtered"]["measurements"]] == ["Transistor(NPN)"]
    s = r["status"]
    assert s["port"] == "FAKE" and s["measurement_count"] == 2 and s["last_measurement_id"] == 2
    assert s["last_measurement_time"] == rec["timestamp"] and s["connected"] is False
    assert r["delete"] == {"deleted": [3], "not_found": [42]}
    assert r["clear"] == {"cleared": 2}
    assert r["after"]["measurement_count"] == 0


def test_draw_measurement():
    m = LcrMonitor("FAKE")
    mcp = create_server(m)

    async def scenario(c):
        res = {}
        res["empty"] = data(await c.call_tool("draw_measurement", {}))
        m.add(parse_lines(NPN))
        res["latest"] = data(await c.call_tool("draw_measurement", {}))
        res["iec"] = data(await c.call_tool("draw_measurement", {"style": "iec"}))
        res["unknown_id"] = data(await c.call_tool("draw_measurement", {"measurement_id": 999}))
        return res

    r = call(mcp, scenario)
    # No measurement stored yet -> found false, no svg.
    assert r["empty"]["found"] is False and r["empty"]["svg"] is None
    # Latest measurement -> a well-formed SVG card of the right type.
    assert r["latest"]["found"] is True and r["latest"]["type"] == "Transistor(NPN)"
    svg = r["latest"]["svg"]
    assert svg.startswith("<svg") and svg.rstrip().endswith("</svg>")
    assert r["iec"]["style"] == "iec"
    # Unknown id -> found false, not an error.
    assert r["unknown_id"]["found"] is False and r["unknown_id"]["svg"] is None


def test_stdio_server_process():
    """Start the real script over stdio (port loop://): proves stdout carries only MCP traffic."""
    from fastmcp import Client
    from fastmcp.client.transports import PythonStdioTransport

    # --history-file "" disables persistence so the test never reads or writes the real cache.
    transport = PythonStdioTransport(os.path.join(HERE, "lcr_mcp_server.py"),
                                     args=["--port", "loop://", "--history-file", ""],
                                     python_cmd=sys.executable)

    async def run():
        async with Client(transport) as c:
            names = {t.name for t in await c.list_tools()}
            for _ in range(50):
                status = data(await c.call_tool("get_status", {}))
                if status["connected"]:
                    break
                await asyncio.sleep(0.1)
            show = data(await c.call_tool("show_last_measurement", {}))
            return names, status, show

    names, status, show = asyncio.run(run())
    assert "show_last_measurement" in names and "measure_batch" in names
    assert status["port"] == "loop://" and status["connected"] is True
    assert show["found"] is False and show["display"] is False
