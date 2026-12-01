"""Interpret a FNIRSI LCR-P1 measurement: explain what each value means and how the
tester obtained it, and map it to the datasheet grandeur to look up.

This module is specific to the LCR-P1. Every fact here is hardcoded on purpose: the
LCR-P1 always biases and displays a given component type the same way, so the MCP can
state it with certainty. The content is the reverse-engineering result captured in
`docs/test-bench-*.md` — not guessed. Nothing here reads a datasheet; it only names the
datasheet symbol (and the tester's own bias) so a later conformance step knows what to
search for and at which conditions, instead of re-parsing prose.

Three audiences in one block (see `interpret`):
  - `summary` / `explain` — plain language, for the human reading the card (pedagogy,
    transparency: we show the value AND how it was measured). Source: test-bench docs.
  - `datasheet` — structured {symbol, fnirsi_bias, artifact, condition_gap, note} for the
    conformance logic: which datasheet row to fetch and why the two conditions may differ.
  - `tester_spec` — the manufacturer's own view: which grandeurs the FNIRSI shows for this
    type and the acceptance range it declares. Source: FNIRSI LCR-P1 manual section 3.2
    (`FNIRSI/LCR-P1_Manual.txt`). A reading outside this declared range is itself a flag.

`interpret(record)` returns a dict to attach as `record["interpretation"]`, or None when
the type has no interpreter yet. It is purely additive: it never changes `fields`, the
one-line `display`, or the card SVG.
"""
from typing import Any, Optional


def _by_label(fields):
    """Group fields by label, preserving order: {'Id': [f0, f2], 'Vg': [f1, f3], ...}."""
    out: dict[str, list] = {}
    for f in fields:
        out.setdefault(f["label"], []).append(f)
    return out


def _shown(f):
    """The value as shown on the LCD, e.g. '1.81 mA' (unit may be empty, e.g. hFE)."""
    u = f.get("unit") or ""
    return f"{f['text']} {u}".strip()


# --------------------------------------------------------------------------- JFET / depletion
def _interpret_jfet(record, p_channel):
    """N/P-JFET (and depletion MOSFET, shown on the same screen).

    Screen draw order is Id, Vg, Id, Vg, Idss (see test-bench-fet-thyristor.md §5):
      - point 1 (Id, Vg): self-bias operating point — gate pulled to GND through 470 kOhm.
        Id is the drain current there; Vg displayed = -Vgs at that self-bias point.
      - point 2 (Id, Vg): pinch-off probe. The Id here is HARD-CODED to 0 by the firmware
        (not a measurement); the Vg is the estimate of the cutoff voltage.
      - Idss: zero-gate-voltage drain current, square-law extrapolated. DISPLAY BUG: above
        1 mA the tester shows Idss / 10, so the real value is about 10x the shown one.
    All of this is at the tester's own low rail (Vcc ~ 5 V), NOT the datasheet's V_DS.
    """
    fields = record["fields"]
    by = _by_label(fields)
    ids = by.get("Id", [])
    vgs = by.get("Vg", [])
    idss = (by.get("Idss") or [None])[0]

    sign = "positive" if p_channel else "negative"
    points = []

    # point 1 — self-bias
    if len(ids) >= 1 and len(vgs) >= 1:
        points.append({
            "role": "self-bias",
            "measured": {"Id": _shown(ids[0]), "Vg": _shown(vgs[0])},
            "explain": ("Self-bias operating point: the gate is pulled to GND through 470 kOhm so "
                        "the JFET sets its own bias. Id is the drain current there; the displayed "
                        "Vg is -Vgs at that point (how hard the channel is pinched by its own "
                        "source current)."),
            "datasheet": None,  # tester-specific operating point; no single datasheet row
        })

    # point 2 — pinch-off / cutoff
    if len(ids) >= 2 and len(vgs) >= 2:
        points.append({
            "role": "pinch-off",
            "measured": {"Id": _shown(ids[1]) + " (hard-coded 0, NOT measured)",
                         "Vg": _shown(vgs[1])},
            "explain": ("Pinch-off probe: the 'Id: 0' is hard-coded by the firmware, it is not a "
                        "current reading. The useful number is Vg, the tester's estimate of the "
                        "gate-source cutoff voltage (channel just closed)."),
            "datasheet": {
                "symbol": "VGS(off)",
                "fnirsi_bias": "gate via 470 kOhm to GND, drain at rail (~5 V), I_D ~ few uA",
                "note": (f"Shown as a magnitude; the true VGS(off) of a {'P' if p_channel else 'N'}"
                         f"-JFET is {sign}. Datasheet VGS(off) is specified at V_DS=15 V, I_D=10 nA "
                         "— a lighter cutoff criterion than the tester's, so the tester may read a "
                         "slightly different magnitude."),
            },
        })

    # Idss
    if idss is not None:
        shown_ma = idss.get("si", 0) * 1000.0 if idss.get("base") == "A" else idss["value"]
        over_1ma = shown_ma > 1.0
        real = f"~{shown_ma*10:.1f} mA (displayed x10)" if over_1ma else f"~{shown_ma:.2f} mA"
        points.append({
            "role": "idss",
            "measured": {"Idss": _shown(idss)},
            "explain": ("Idss is the drain current with the gate at 0 V (channel fully open), "
                        "square-law extrapolated by the tester. "
                        + ("DISPLAY BUG: above 1 mA the tester shows Idss/10, so the real value is "
                           f"about ten times the shown one -> {real}."
                           if over_1ma else
                           "Below 1 mA the displayed value is the real one.")),
            "datasheet": {
                "symbol": "IDSS",
                "fnirsi_bias": "V_DS at the tester rail (~5 V), V_GS=0",
                "artifact": "displayed value is divided by 10 above 1 mA; multiply by 10 to compare"
                            if over_1ma else None,
                "condition_gap": ("datasheet IDSS is specified at V_DS=15 V; the tester measures near "
                                  "~5 V. IDSS is only weakly dependent on V_DS in saturation, so the "
                                  "two are comparable but not identical."),
            },
        })

    kind = f"{'P' if p_channel else 'N'}-channel JFET (or depletion MOSFET, same screen)"
    return {
        "summary": (f"{kind}: three measurement points — self-bias, pinch-off (VGS(off)), and Idss. "
                    "The tester works at a single low bias (~5 V rail), so this screens gross "
                    "mismatches, it does not prove authenticity."),
        "points": points,
        "tester_spec": {
            "source": "FNIRSI LCR-P1 manual, section 3.2 (Component Test Parameters)",
            "fields_shown": "Cg (gate capacitance), Id at Vgs, Uf (protection-diode forward drop)",
            "range": "turn-on voltage < 5 V",
        },
    }


# --------------------------------------------------------------------------- plausibility
def plausibility(record: dict[str, Any]) -> Optional[dict[str, Any]]:
    """Flag a measurement that is internally INCOHERENT for the type the tester claims — the
    sign of a component outside the tester's domain (an IC / voltage regulator / anything that
    is not a passive or a plain discrete), for which the firmware still forces a known type.

    Returns {"ok": False, "reason": ...} only on IMPOSSIBLE inconsistencies, so a real but
    borderline part is never wrongly flagged. Returns None when nothing is wrong (the common
    case) — callers treat "no plausibility block" as "looks fine".

    Conservative checks only:
      - a 3-pin type whose pin numbers are not three distinct holes (e.g. "G 1 S 1 D 1"): a real
        3-terminal part sits in three different holes, so duplicated holes cannot happen;
      - a transistor/FET whose every numeric field is zero (a dead, flat reading).
    """
    if record.get("error"):
        return None
    t = (record.get("type") or "").lower()
    three_pin = any(k in t for k in ("npn", "pnp", "jeft", "jfet", "mos", "field-effect", "igbt"))
    if not three_pin:
        return None

    # pin holes: the numeric tokens in the pins string (e.g. "G 3 S 2 D 1" -> {3,2,1})
    holes = [tok for tok in str(record.get("pins", "")).split() if tok.isdigit()]
    # The manufacturer itself warns (LCR-P1 manual section 6, Precautions): "Testing component
    # parameters outside the specified range may result in incorrect identification of component
    # types." So a wrong type on an out-of-domain part is expected, not a bug.
    manual = ("The LCR-P1 manual (section 6) warns that testing a component outside the tester's "
              "range can give an incorrect component type, which is what this looks like.")
    if len(holes) >= 2 and len(set(holes)) < len(holes):
        return {
            "ok": False,
            "reason": (f"The tester reports a {record.get('type')} but puts more than one electrode "
                       f"on the same socket hole (pins '{record.get('pins')}'). A real 3-terminal "
                       "part occupies three different holes, so this is not a credible detection — "
                       "most likely the part is outside the tester's domain (an IC / voltage "
                       "regulator / something that is not a plain transistor or FET). " + manual),
        }

    nums = [f.get("value") for f in record.get("fields", []) if isinstance(f.get("value"), (int, float))]
    if nums and all(v == 0 for v in nums):
        return {
            "ok": False,
            "reason": (f"The tester reports a {record.get('type')} but every measured value is zero. "
                       "That is a flat, degenerate reading, not a real device curve — the part is "
                       "probably outside the tester's domain or not making contact as a 3-terminal "
                       "device. " + manual),
        }
    return None


# --------------------------------------------------------------------------- dispatch
def interpret(record: dict[str, Any]) -> Optional[dict[str, Any]]:
    """Return an interpretation block for `record`, or None if no interpreter covers its type."""
    if record.get("error"):
        return None
    t = (record.get("type") or "").lower()
    if "jeft" in t or "jfet" in t:
        return _interpret_jfet(record, p_channel="p-" in t)
    # Other families (BJT, diode, enhancement MOSFET, R/L/C, thyristor, zener) can be added
    # here as their test-bench facts are turned into interpreters.
    return None
