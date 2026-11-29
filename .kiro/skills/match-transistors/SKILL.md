---
name: match-transistors
description: Find the closest-matched group of N transistors in a batch measured on the FNIRSI LCR-P1, for a hobbyist building guitar effect pedals. Use when the user wants a matched pair/trio/quad, to pair transistors, or to sort a bag by gain. Reads the batch from the lcr-p1 MCP server and reports the tightest group on hFE or Vbe. Bipolar transistors only.
---

# Match Transistors

Finds the closest-matched group of N transistors in a batch, measured on the FNIRSI LCR-P1, for a
hobbyist building guitar effect pedals. The user tests several transistors; this reads the batch and
reports the tightest group of the requested size on the chosen parameter, without drawing a card per
part.

Matching compares specimens **against each other at the same bench**, so it needs no datasheet and
suits the FNIRSI well: the bias is identical for every specimen, so systematic error largely cancels.
This is different from conformance checking (see the `check-bjt-consistency` skill).

Scope: bipolar transistors (NPN or PNP). All specimens in one run must be the same type.

## Inputs

- **match_count** (required): how many transistors to match together (2 for a pair, 4, 5…). Integer ≥ 2. If missing, ask for it first.
- **match_by** (optional, default `hfe`): `hfe` = DC current gain (general sorting, fuzz builds); `vbe` = base-emitter voltage at the tester's fixed current (differential / long-tailed pairs, where equal Vbe minimises offset).
- **repeat** (optional, default 1): measure each specimen this many times and average; > 1 tightens the match at the cost of more handling.

## Procedure

### 1. Set up the batch
- You MUST tell the user to keep the specimens in a fixed physical order (a row, or numbered), because the report refers to them by test order (#1, #2, …) and they must find the matched ones again.
- You MUST ask how many specimens are in the batch and confirm it is at least `match_count`.
- You MUST confirm `match_by`: for a fuzz or general sorting suggest `hfe`; for a differential/long-tailed pair suggest `vbe`. You MAY note that hFE and Vbe are independent, so matching one does not match the other.

### 2. Collect the batch
- You MUST use the `lcr-p1` MCP server. The server logs every test continuously, so the user tests all specimens in order at their own pace and then says they are done; You MUST then call `measure_batch(count)` to read the last N records at once. Do NOT call a per-measurement tool in a loop, and do NOT read the serial port or `measurements.csv` directly.
- You MUST NOT draw a component card during collection, because a card per part slows the batch and clutters the output.
- You MUST verify every specimen has the same `type` (all NPN or all PNP). Flag and exclude any that differ, because a different polarity cannot be in the matched group.
- An `Unknown/No Component` reading is a bad contact: ask the user to reseat and retest, and do NOT count it as a specimen.
- If `repeat` > 1, take that many readings per specimen and average the chosen parameter. If one specimen's readings vary by more than a few percent, note it as unstable, because an unstable part is a poor match candidate.
- You MUST keep, per specimen, its order number and the chosen value (hFE unitless, or Ube in mV). You MUST NOT round the raw values before computing, because small differences are exactly what a tight match is about.

### 3. Compute the tightest group
- You MUST sort the specimens by the chosen parameter, slide a window of size `match_count`, and pick the window with the smallest spread (max − min). This is the tightest group; it is NOT the top-N by value.
- You MUST compute, for the best group, the spread (max − min) and the spread relative to the group mean (hFE) or in mV (Vbe).
- You SHOULD also give the second-best group if the user may want a choice.
- You MUST compute this faithfully on the recorded values; do NOT eyeball the grouping.

### 4. Report
- You MUST show a table of all specimens: order number, type, the chosen value (plus hFE, Ube, Ie for context), with the matched ones marked.
- You MUST state the best group by specimen number (e.g. "closest 4: #2, #5, #6, #9") with its spread, so the user can pick those physical parts.
- You MUST give the bias context: the FNIRSI measures hFE at ~2 mA and Ube at that same fixed current, so the match holds at this operating point, not necessarily at the currents in the final circuit.
- If the transistors are germanium (user says so, or a known Ge type), You MUST warn that (a) the FNIRSI does not report leakage for a transistor, and leakage matters as much as gain for fuzz circuits, and (b) germanium leakage corrupts the hFE reading, so hFE matching on germanium is only approximate; do NOT present it as precise.
- You MAY offer the component cards of the matched specimens afterwards, one at a time on request (via the `lcr-p1` `draw_measurement` tool, shown with your artifact tool), but You MUST NOT draw them automatically, because the batch result is the table.

## Worked examples

- **Matched quad** — match_count 4, match_by hfe, 8 silicon NPN tested in order: read the 8 with `measure_batch(8)`, sort by hFE, slide a window of 4, report the tightest quad by number with its spread and a full table. Note the match holds at the ~2 mA bias.
- **Differential pair** — match_count 2, match_by vbe, repeat 2: measure each twice, average Ube, report the pair with the closest Ube in mV.
- **Germanium fuzz** — match_count 2, match_by hfe, germanium PNP: report the closest hFE pair but warn that leakage is not measured and germanium leakage makes the hFE approximate, so the match is indicative only.

## Troubleshooting

- **A specimen reads a different type**: exclude it and tell the user its order number so they set it aside.
- **Every window is loosely matched**: the batch is simply spread out. Report the best group and its spread honestly; suggest measuring more specimens for a tighter set.
- **hFE drifts between repeats**: it changes with die temperature and contact. Use `repeat` ≥ 2 and averaging; if one specimen keeps drifting, flag it unstable rather than trusting a single reading.
