# /// script
# requires-python = ">=3.10"
# dependencies = ["fastmcp", "pyserial"]
# ///
"""MCP server (stdio) that exposes FNIRSI LCR-P1 measurements read over USB serial.

A background thread reads the tester with lcr_serial.run_reader (same parsing and
reconnect logic as the CLI reader) and keeps the last measurements in memory.
stdout carries the MCP traffic, so every log goes to stderr.

    uv run lcr_mcp_server.py               (finds the tester's CH340 by USB id)
    uv run lcr_mcp_server.py --port COM9   (forces a port)
"""
import argparse
import logging
import os
import sys
import threading
import time
from collections import deque
from datetime import datetime
from typing import Any, Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lcr_serial import AUTO_PORT, SKIP, format_screen, run_reader  # noqa: E402
import lcr_draw  # noqa: E402
import lcr_interpret  # noqa: E402
import lcr_store  # noqa: E402

log = logging.getLogger("lcr_mcp")

def _norm_style(style):
    """Normalize a style arg to 'iec'/'ieee', falling back to the locale default on anything else."""
    if style is not None:
        s = style.strip().lower()
        if s in ("iec", "ieee"):
            return s
    return lcr_draw.default_style()


class LcrMonitor:
    """Thread-safe store of parsed measurements, fed by a background reader thread."""

    def __init__(self, port, baud=115200, gap=0.3, history=200, open_port=None, history_path=None):
        self.port, self.baud, self.gap, self.history = port, baud, gap, history
        self.device = None          # device actually opened (e.g. COM9 when port is "auto")
        self._open_port = open_port
        self.history_path = history_path
        self._items = deque(maxlen=history)
        self._mono = {}             # record id -> monotonic receipt time, for reliable age
        self._next_id = 1
        # Restore the persisted cache so the history survives an MCP-server restart.
        if history_path:
            restored, next_id = lcr_store.load(history_path, history)
            # Apply today's rules to records saved by an older version: drop what would no
            # longer be stored, and recompute interpretation/plausibility. Ids are kept.
            original = [dict(r) for r in restored]   # _enrich edits top-level keys in place
            refreshed = [_enrich(r) for r in restored if _storable(r)]
            self._items.extend(refreshed)
            self._next_id = next_id
            if refreshed != original:
                lcr_store.save(history_path, refreshed, history, next_id=next_id)
        self._cond = threading.Condition()
        self._stop = threading.Event()
        self._thread = None
        self.state = "stopped"      # stopped | starting | waiting | connected | disconnected
        self.state_detail = ""
        self.state_since = _now()

    # --- reader thread -----------------------------------------------------
    def start(self):
        self._stop.clear()
        self._set_state("starting", "")
        self._thread = threading.Thread(target=self._run, name="lcr-reader", daemon=True)
        self._thread.start()

    def stop(self, timeout=2.0):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout)
        self._set_state("stopped", "")

    def _run(self):
        while not self._stop.is_set():
            try:
                run_reader(self.port, self.add, baud=self.baud, gap=self.gap,
                           on_status=self._set_state, stop=self._stop, open_port=self._open_port,
                           on_port=self._set_device)
            except Exception as e:  # keep serving even if something unexpected breaks
                log.exception("reader crashed, restarting in 1 s")
                self._set_state("disconnected", f"reader error: {e!r}")
                self._stop.wait(1)

    def _set_state(self, event, detail=""):
        with self._cond:
            changed = event != self.state
            self.state, self.state_detail = event, detail
            if changed:
                self.state_since = _now()
        if changed:
            log.info("%s: %s%s", self.device or self.port, event, f" ({detail})" if detail else "")

    def _set_device(self, device):
        with self._cond:
            self.device = device

    # --- store -------------------------------------------------------------
    def add(self, result):
        """Store one parse_screen() result and wake up waiters. Returns the stored record,
        or None for a non-detection (Unknown/No Component = a bad contact): those carry no
        data, so they are not stored, do not consume an id, and are not persisted.
        """
        if result.get("error"):
            return None
        with self._cond:
            record = _record(self._next_id, result)
            self._mono[record["id"]] = time.monotonic()
            self._next_id += 1
            self._items.append(record)
            # Drop monotonic entries for records that fell out of the bounded history.
            if len(self._mono) > self.history * 2:
                live = {r["id"] for r in self._items}
                self._mono = {k: v for k, v in self._mono.items() if k in live}
            self._cond.notify_all()
            snapshot = list(self._items)
            next_id = self._next_id
        self._persist(snapshot, next_id)
        log.info("#%d %s", record["id"], record["display"])
        return record

    def _persist(self, snapshot, next_id):
        """Write the given snapshot to disk, best-effort (never break serving on an I/O error)."""
        if not self.history_path:
            return
        try:
            lcr_store.save(self.history_path, snapshot, self.history, next_id=next_id)
        except OSError as e:
            log.warning("could not persist history to %s: %r", self.history_path, e)

    def set_part_number(self, part_number, note=None, record_id=None):
        """Attach a user-declared part number (and optional note) to a stored measurement.

        record_id=None targets the latest measurement. Returns the updated record, or None
        if there is nothing to tag / the id is unknown.
        """
        with self._cond:
            if not self._items:
                return None
            if record_id is None:
                rec = self._items[-1]
            else:
                rec = next((r for r in self._items if r["id"] == record_id), None)
                if rec is None:
                    return None
            rec["part_number"] = part_number
            if note is not None:
                rec["note"] = note
            snapshot = list(self._items)
            updated = dict(rec)
            next_id = self._next_id
        self._persist(snapshot, next_id)
        return updated

    def delete(self, record_ids):
        """Remove the stored measurements with these ids. Ids are never reused afterwards.

        Returns (deleted, not_found): sorted lists of ids. Persists only if something changed.
        """
        wanted = set(record_ids)
        with self._cond:
            present = {r["id"] for r in self._items}
            deleted = sorted(wanted & present)
            if deleted:
                keep = [r for r in self._items if r["id"] not in wanted]
                self._items.clear()
                self._items.extend(keep)
                for rid in deleted:
                    self._mono.pop(rid, None)
            snapshot = list(self._items)
            next_id = self._next_id
        if deleted:
            self._persist(snapshot, next_id)
        return deleted, sorted(wanted - present)

    def age_s(self, record_id):
        """Seconds since this record was received, or None if unknown."""
        with self._cond:
            t = self._mono.get(record_id)
        return None if t is None else round(time.monotonic() - t, 1)

    def last_id(self):
        with self._cond:
            return self._next_id - 1

    def latest(self):
        with self._cond:
            return self._items[-1] if self._items else None

    def get(self, record_id):
        """Return the stored record with this id, or None (unknown, cleared or out of history)."""
        with self._cond:
            return next((r for r in self._items if r["id"] == record_id), None)

    def list(self, limit=20, type_filter=None):
        with self._cond:
            items = list(self._items)
        if type_filter:
            needle = type_filter.strip().lower()
            items = [r for r in items if needle in r["type"].lower()]
        limit = max(1, min(int(limit), self.history))
        return items[-limit:]

    def clear(self):
        with self._cond:
            n = len(self._items)
            self._items.clear()
            next_id = self._next_id
        self._persist([], next_id)
        return n

    def status(self):
        with self._cond:
            last = self._items[-1] if self._items else None
            return {
                "port": self.port,
                "device": self.device,
                "connected": self.state == "connected",
                "state": self.state,
                "state_detail": self.state_detail,
                "state_since": self.state_since,
                "measurement_count": len(self._items),
                "history_size": self.history,
                "last_measurement_id": last["id"] if last else None,
                "last_measurement_time": last["timestamp"] if last else None,
                "gap_s": self.gap,
            }


def _now():
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def _record(record_id, result):
    """Turn a parse_screen() dict into the structured record returned by the tools."""
    fields = [{
        "label": f["label"],
        "text": f["text"],
        "value": f["value"],
        "unit": f["unit"],
        "si": f["si"],
        "si_unit": f.get("base", ""),
    } for f in result["fields"]]
    record = {
        "id": record_id,
        "timestamp": _now(),
        "type": result["type"],
        "pins": result["pins"],
        "error": result["error"],
        "part_number": None,   # user-declared reference ("2N5089"); null until set_part_number
        "note": None,          # user free-text note; null until set
        "fields": fields,
        "display": format_screen(result),
    }
    return _enrich(record)


def _storable(record):
    """False for a record the reader no longer stores: a bad contact, or a progress screen
    with no value (e.g. "Voltage Regulation Diode" above "Test-In-Process")."""
    if record.get("error"):
        return False
    if not record.get("fields") and (str(record.get("type", "")).startswith("Voltage Regulation")
                                     or any(t in SKIP for t in str(record.get("pins", "")).split())):
        return False
    return True


def _enrich(record):
    """(Re)compute the derived blocks of a record from its measured data, in place."""
    record.pop("interpretation", None)
    record.pop("plausibility", None)
    # Additive: explain what each value means and how the tester got it, and name the
    # datasheet grandeur to look up. Absent for types with no interpreter yet.
    interpretation = lcr_interpret.interpret(record)
    if interpretation is not None:
        record["interpretation"] = interpretation
    # Additive: flag a reading that is internally incoherent for its claimed type (a component
    # outside the tester's domain). Present only when something is wrong.
    plausibility = lcr_interpret.plausibility(record)
    if plausibility is not None:
        record["plausibility"] = plausibility
    return record


INSTRUCTIONS = """\
Live measurements from a FNIRSI LCR-P1 component tester connected over USB serial. The server logs
every test continuously into a 200-deep in-memory history; the user tests at their own pace and you
read what is stored — never wait or block.

Pick the tool by intent:
- One part the user just tested: call show_last_measurement. It returns the latest record AND its
  component-card SVG with display=true; you MUST then show that SVG (via your artifact tool), because
  an MCP result is not rendered as an image in the chat. Check age_s so you do not show a stale card.
- Several parts (matching, sorting): call measure_batch(count). It returns the last N records with
  display=false and no SVG; present a table, not cards.
- A card already shown in this conversation: re-embed its existing artifact; do not call any tool.
  draw_measurement(id) renders a card not shown yet (e.g. one part of a batch, on request). get_status when nothing arrives (tester
  off or port busy). delete_measurements(ids) removes specific entries the user asks to drop;
  clear_measurements empties the whole history.

A bad contact ("Unknown/No Component") carries no data and is NOT stored: it never appears in the
history and never consumes an id. Only correctly detected components are kept (and persisted).

Field values: `value`+`unit` are as shown on the LCD, `si`+`si_unit` are in base SI units
(V, A, F, H, Ω, %), or the plain number when the field has no unit (hFE)."""

READ_ONLY = {"readOnlyHint": True, "idempotentHint": True, "openWorldHint": False}


def create_server(monitor):
    from fastmcp import FastMCP
    from fastmcp.exceptions import ToolError

    mcp = FastMCP("lcr-p1", instructions=INSTRUCTIONS)

    @mcp.tool(annotations=READ_ONLY)
    def get_status() -> dict[str, Any]:
        """Report the reader state.

        Returns the configured serial port (`auto` = found by the CH340's USB id), `device`
        (the port actually opened, e.g. COM9, or null before the first connection), `connected` (true while the port is open), `state`
        (starting, waiting = port missing or busy, connected, disconnected), `state_detail`
        (last error, e.g. access denied when another program holds the port), the number of
        stored measurements, and the id and time of the last one. The tester's auto power-off
        removes the port; the reader reconnects by itself when the tester is switched on.
        """
        return monitor.status()

    @mcp.tool(annotations=READ_ONLY)
    def show_last_measurement(style: Optional[str] = None) -> dict[str, Any]:
        """Get the most recent measurement AND its component-card SVG, ready to display.

        Use this for a SINGLE component the user just tested: the server logs every test
        continuously, so this reads the latest stored record without waiting — the user tests
        at their own pace, then you call this. It is non-blocking.

        The result sets `display: true` and includes `svg`: the calling agent MUST show that SVG
        as a component card (e.g. via its artifact tool), because an MCP result is not rendered
        as an image in the chat. `age_s` is how many seconds ago the measurement was received —
        if it is large, the "latest" record may be a previous part, so say so rather than showing
        a stale card. If the card is already shown in this conversation, re-embed that artifact
        instead of calling this again.
        style: "iec" (rectangle resistor, as the tester draws it) or "ieee" (zigzag); omitted =
        locale default. Result: {found, display, age_s, connected, measurement, svg}.

        A measurement has id (increasing integer), timestamp (ISO 8601, local time), type (e.g.
        "Diode", "Transistor(NPN)", "Resistance"), pins (e.g. "3 1" or "B2 C3 E1"), part_number
        and note (user-declared, null until set via set_part_number), fields (list of {label,
        text, value, unit, si, si_unit}) and display (the one-line text as on the LCD, e.g.
        "Diode  pins 3 1  Vf=262 mV"). Bad contacts ("Unknown/No Component") are never stored.

        Some types also carry `interpretation`: what each value means and how the tester
        obtained it (plain-language `explain`), plus a structured `datasheet` hint per point
        ({symbol, fnirsi_bias, artifact, condition_gap}) naming the datasheet grandeur to look
        up and why the tester's bias may differ. Use it to search the right datasheet row and
        to compare at matching conditions. Not present for types without an interpreter yet.

        A record MAY carry `plausibility` {ok:false, reason}: the reading is internally
        incoherent for its claimed type (e.g. a 3-pin part with electrodes on the same hole),
        meaning the component is likely outside the tester's domain (an IC / voltage regulator).
        When present, STILL show the card, then explain to the user why the detection is not
        trustworthy, using `reason`. Absent = nothing suspect.
        """
        r = monitor.latest()
        if r is None:
            return {"found": False, "display": False, "age_s": None,
                    "connected": monitor.state == "connected", "measurement": None, "svg": None}
        svg = None if r.get("error") else lcr_draw.render_card(r, style=_norm_style(style))
        return {"found": True, "display": True, "age_s": monitor.age_s(r["id"]),
                "connected": monitor.state == "connected", "measurement": r, "svg": svg}

    @mcp.tool(annotations=READ_ONLY)
    def measure_batch(count: int) -> dict[str, Any]:
        """Return the last `count` measurements for batch work (matching, sorting), WITHOUT cards.

        Use this when the user tested several parts and said they are done (e.g. "I tested the 4").
        The server already logged them; this reads the last `count` records from memory. It sets
        `display: false` and returns NO svg, because drawing a card per part would slow the batch
        and clutter the chat — present a summary table instead, and use draw_measurement only if
        the user asks to see one specific part.

        Result: {count, requested, display, measurements}. `measurements` is oldest-first, same
        record format as show_last_measurement. It MAY include a different type than the batch
        (e.g. a diode among transistors); flag and exclude those when matching rather than
        trusting the raw last-N blindly.
        """
        requested = max(1, int(count))
        items = monitor.list(limit=requested)
        return {"count": len(items), "requested": requested, "display": False, "measurements": items}

    @mcp.tool(annotations=READ_ONLY)
    def list_measurements(limit: int = 20, type_filter: Optional[str] = None) -> dict[str, Any]:
        """List the most recent stored measurements, oldest first: 20 by default (`limit`).

        Keep the default unless you need older records; prefer type_filter to narrow the list.
        type_filter keeps only types containing that text, case-insensitive
        ("transistor" matches NPN and PNP, "diode" matches "Diode" and "Two diode").
        Result: {count, total_stored, measurements}. `total_stored` is the size of the whole
        history (up to 200 kept on disk), not the number returned. Same record format as
        show_last_measurement.
        """
        items = monitor.list(limit, type_filter)
        return {"count": len(items), "total_stored": monitor.status()["measurement_count"],
                "measurements": items}

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": True, "idempotentHint": True,
                           "openWorldHint": False})
    def clear_measurements() -> dict[str, Any]:
        """Delete all stored measurements from the server's memory (the tester is not affected).

        Ids keep increasing after a clear, so an id never refers to two measurements.
        Result: {cleared} = number of measurements removed.
        """
        return {"cleared": monitor.clear()}

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": True, "idempotentHint": True,
                           "openWorldHint": False})
    def delete_measurements(measurement_ids: list[int]) -> dict[str, Any]:
        """Delete specific stored measurements by id (e.g. wrong readings the user wants gone).

        Only the listed ids are removed, from memory and from the persisted history; the others
        and their declared part numbers are kept. Ids are never reused. Use list_measurements to
        find ids. Result: {deleted: [ids removed], not_found: [ids not in the history]}.
        """
        deleted, not_found = monitor.delete(measurement_ids)
        return {"deleted": deleted, "not_found": not_found}

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True,
                           "openWorldHint": False})
    def set_part_number(part_number: str, note: Optional[str] = None,
                        measurement_id: Optional[int] = None) -> dict[str, Any]:
        """Attach the part number YOU believe a measured component is (e.g. "2N5089"), plus an
        optional free-text note, to a stored measurement.

        The tester only reports a generic type (e.g. "Transistor(NPN)"); it cannot know the exact
        part. This records your declaration so the history and any later conformance check can say
        "measured X, declared 2N5089". It is a claim to be verified, not trusted blindly.

        measurement_id: which stored measurement to tag; omitted = the latest one. Use
        list_measurements to find an id. Persisted to disk with the rest of the history.
        Result: {updated: bool, measurement: <record or null>}.
        """
        rec = monitor.set_part_number(part_number, note=note, record_id=measurement_id)
        return {"updated": rec is not None, "measurement": rec}

    @mcp.tool(annotations=READ_ONLY)
    def draw_measurement(measurement_id: Optional[int] = None, style: Optional[str] = None) -> dict[str, Any]:
        """Render one stored measurement as an SVG "component card" and return the SVG string.

        The card mirrors the LCR-P1 screen: the type as title, the component symbol (green on
        black), the tester's numbered pins as coloured squares (1 blue, 2 red, 3 yellow) wired
        to the symbol, and the measured values underneath.
        measurement_id: a record id (see list_measurements); omitted = the latest measurement.
        style: "iec" (rectangle resistor, as the tester draws it) or "ieee" (zigzag resistor);
        omitted = IEEE for US/Canada system locales, IEC elsewhere. Only the resistor differs.
        Result: {found, measurement_id, type, style, svg}. found=false (svg null) when no
        measurement is stored or the id is unknown or cleared.

        This tool only PRODUCES the SVG; it does not display it. The calling agent is
        responsible for showing the card to the user (e.g. via its artifact tool), because an
        MCP tool result is not rendered as an image in the chat.
        """
        if style is not None:
            style = style.strip().lower()
            if style not in ("iec", "ieee"):
                raise ToolError(f'style must be "iec", "ieee" or omitted, got {style!r}')
        style = style or lcr_draw.default_style()
        r = monitor.latest() if measurement_id is None else monitor.get(measurement_id)
        if r is None:
            return {"found": False, "measurement_id": measurement_id, "type": None,
                    "style": style, "svg": None}
        return {"found": True, "measurement_id": r["id"], "type": r["type"],
                "style": style, "svg": lcr_draw.render_card(r, style=style)}

    return mcp


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", default=os.environ.get("LCR_PORT", AUTO_PORT),
                    help="serial port, pyserial URL, or 'auto' to find the tester's CH340 by USB id "
                         "(default: $LCR_PORT or auto)")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--gap", type=float, default=0.3, help="seconds of silence that end a screen")
    ap.add_argument("--history", type=int, default=200, help="number of measurements kept in memory")
    ap.add_argument("--history-file",
                    default=os.environ.get("LCR_HISTORY_FILE",
                                           os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                        "lcr_history.json")),
                    help="JSON cache persisted across restarts (default: lcr_history.json next to "
                         "this script; set to '' to disable persistence)")
    args = ap.parse_args(argv)

    logging.basicConfig(stream=sys.stderr, level=logging.INFO,
                        format="%(asctime)s %(name)s %(levelname)s %(message)s")
    monitor = LcrMonitor(args.port, args.baud, args.gap, args.history,
                         history_path=(args.history_file or None))
    mcp = create_server(monitor)
    monitor.start()
    try:
        mcp.run(transport="stdio", show_banner=False)
    finally:
        monitor.stop()


if __name__ == "__main__":
    main()
