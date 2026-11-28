# Test-bench definitions (data)

One JSON file per FNIRSI LCR-P1 component type. Each file freezes, as machine-readable data, the
electrical test the tester runs for that type, so a SPICE simulation can reproduce it at the same
bias and the simulated value can be compared with the real reading.

These files are derived from the reverse-engineering notes in `../docs/` (step 1). They are the
single source of truth for the SPICE server (steps 4–5). The SPICE MCP server will expose them as
MCP resources.

## Schema

```jsonc
{
  "type": "Transistor(NPN)",       // exact firmware screen title this bench serves
  "aliases": ["npn"],               // lowercase substrings that also map here (from the reader)
  "source_doc": "test-bench-bjt.md",
  "status": "validated|from-code|blocked",  // validated = reconciled with a real reading
  "rail_v": 4.94,                   // Vcc the firmware uses (volts)
  "pins": { ... },                  // role -> how the firmware wires that probe (resistor, to-rail)
  "bias": "one-line description of the operating point SPICE must hit",
  "measurements": [                 // one per value the screen shows (and the reader emits)
    {
      "label": "hFE",               // reader field label
      "unit": "",                   // SI-ish unit as the card shows ("", "V", "A", "F", "ohm", "%")
      "firmware_formula": "...",    // raw -> value, with the constants, as a string
      "sim": {                      // how to get the same quantity from a SPICE .op/.tran
        "analysis": "op",
        "expr": "..."               // expression over node voltages / branch currents
      },
      "tolerance": { "rel": 0.15, "abs": null },  // default accept window for conformance
      "modelable": "good|fair|poor|blocked",
      "notes": "caveats"
    }
  ],
  "spice_bench": "netlist sketch reproducing the bench",
  "unresolved": ["things from code we could not pin down"]
}
```

Rules:
- Resistor values are the **effective** ones the firmware assumes: `r_low = 712` ohm, `r_high = 470000` ohm, pin output resistance `~18–32` ohm. Record them as the firmware uses them, not ideal 680/470k.
- `tolerance` is the default conformance window; per-part profiles (later) may override it.
- `status: "blocked"` means the bench cannot be simulated faithfully yet (e.g. Zener: test current unknown). Keep the file with `unresolved` filled in.
- Every number here must trace to a doc section; do not invent values.
