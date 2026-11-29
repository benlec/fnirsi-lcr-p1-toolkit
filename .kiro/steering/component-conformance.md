---
inclusion: always
---

# Component conformance checking (FNIRSI LCR-P1)

Read this before working on component conformance / counterfeit-screening: the skills in
`.kiro/skills/` (`check-bjt-consistency`, `match-transistors`), the test-bench docs, or anything that
compares a FNIRSI measurement to a part's specifications.

## Goal, and what it is NOT

The user buys electronic components that are sometimes fake or out of spec. The goal is a repeatable
way to **flag a measured component whose values are incoherent with the datasheet of the part the
user believes they have, under the FNIRSI's own test conditions.**

It is explicitly NOT a proof of authenticity. The FNIRSI LCR-P1 tests at a **single low-current bias
point**. That is enough to catch gross mismatches (wrong type, gain far out of range, wrong Vf), not
enough to prove a part is genuine. Proving authenticity needs multi-point curve tracing or decapping.
Every verdict MUST carry this limitation. Do not try to engineer around it; it is inherent to the tester.

## Architecture: procedure, not profiles

The user chose a **procedure**, not a database of per-part profiles. Do not build or ship JSON
"conformance profiles" per part number. The knowledge lives in:
- a **Kiro skill** per component family at `.kiro/skills/<name>/SKILL.md` (e.g. `check-bjt-consistency`):
  the repeatable steps, loaded when the user's request matches the skill's `description`;
- the test-bench docs (`lcr-p1-mcp/docs/test-bench-*.md`): how the FNIRSI biases and measures
  each type (the reverse-engineering result), which is what makes the comparison meaningful;
- the datasheet, supplied by the user at check time (see below).

Skills, not a repo-root `agent-sops/` folder: Kiro does not load `agent-sops/` or `.sop.md` files. A
procedure Kiro can find on its own MUST be a skill (`.kiro/skills/<name>/SKILL.md`, `name` matching the
folder, a `description` that triggers loading).

A measurement is read through the `lcr-p1` MCP server, never from the serial port or `measurements.csv`.

## Why SPICE was tried and abandoned

A long detour simulated each component in ngspice at the FNIRSI bias and compared to the reading.
**It was dropped. Do not revive it** unless the premise below changes. Reasons, proven on hardware:
- **hFE / Ie (BJT):** the FNIRSI reads gain at the current its own bench imposes (~2 mA), not the
  datasheet current. A generic SPICE model's gain is a nominal `BF` that does not match a real
  specimen at that point. Measured vs simulated: 2N2222 221 vs 147; 2N5089 439 vs 744. Unusable.
- **Vf (diode):** sensitive to the exact model `IS`; a generic 1N5817 model gave 183 mV vs 263 mV
  measured (80 mV off).
- **Vbe:** simulates to ~2%, but that only confirms "~0.65 V silicon", which is known without SPICE.
- **R, L, C:** trivial; an ideal SPICE part just returns its own value. No added information.

Conclusion: SPICE simulates an *ideal* part, but counterfeit detection lives in the *deviation from a
real specimen at the tester's bias*, which SPICE does not know. ngspice and PySpice were uninstalled.

## The reference values come from the datasheet, at check time

- Datasheets are NOT shipped with the project and are NOT committed. The folder `datasheets/` is a
  user-supplied drop zone (the earlier auto-scraped folder was renamed `datasheets-external/`, which
  is out of scope — do not use or ship it).
- **First source: the `datasheets` MCP server (datasheets.md, `https://api.datasheets.md/mcp`).**
  Before looking for a PDF or searching the web, call `search_component` (public + private library)
  to get the component uuid, then `get_unified_datasheet(component_uuid=...)` for the spec rows
  (min/typ/max with their source excerpt) or `get_pdf_datasheet(component_uuid=...)` for the PDF link.
  `get_unified_datasheet(part_number=...)` often misses an exact reference, so search first. The
  rows are BETA LLM output: take test conditions from the row's `source` excerpt or the PDF. Equivalent
  REST: `GET https://api.datasheets.md/api/v1/public/components/?part_number=<exact>`. If that server
  is not connected (its tools are missing, or a call fails with an access error such as 401),
  tell the user before falling back: for best results the agent needs datasheets.md; add
  `"datasheets": { "url": "https://api.datasheets.md/mcp" }` to `.kiro/settings/mcp.json`, connect it
  and log in. Never fall back silently; mention it once per conversation, and say in the verdict
  that datasheets.md was not used.
- Then a local PDF in `datasheets/`.
- When a datasheet is still missing, the skill: (1) web-searches the official manufacturer URL and shows it,
  (2) asks the user to download it themselves and drop it into `datasheets/`. Automated download is
  blocked by anti-bot protection (SourceForge 403, Mouser "access denied", manufacturer CDNs block
  the fetch tool), so never rely on downloading a datasheet or a PDF directly.
- Read a local datasheet PDF by extracting its text with a `uv run --with pymupdf` script. The
  `web_fetch` tool cannot read PDFs.
- Never invent datasheet numbers. Every expected range traces to datasheet text actually read, or is
  labelled "general knowledge, unverified".

## The comparison must apply the FNIRSI bench knowledge

The whole point is to compare at matching conditions. Key facts (full detail in the test-bench docs):
- **BJT:** bench is rail 4.94 V, base via 470 kΩ, collector via 712 Ω, emitter direct. hFE is read at
  Ic ~ 2 mA. Datasheet hFE is often specified at 1 mA (or much higher, e.g. 150 mA for a 2N2222).
  hFE falls as Ic rises past a few mA, so a reading slightly **below** the 1 mA datasheet minimum is
  normal. Treat ~10% below minimum as **borderline-consistent**, not inconsistent. The FNIRSI is not
  calibrated, so add tolerance. Ube is a silicon-junction sanity check (~0.6–0.7 V). Ie just tracks
  gain (Ie = hFE·Ib); do not judge it independently. Pin numbers follow socket holes, not package
  order, so pin order is never an inconsistency.
- **Diode:** Vf is read at ~6 mA. The displayed "Cap" is a pulse artefact, NOT junction capacitance —
  do not use it. Ir is shown ÷10 vs the physical reverse current. Serial sends cathode first, then anode.
- **JFET:** Idss above 1 mA is shown ÷10 (firmware display bug) — a MPF4393 reading "1.87 mA" is
  really ~18.7 mA. The tester draws source on top, drain on bottom.
- **Zener:** the firmware never exposes the Zener test current, so a Zener reading cannot be placed on
  the knee. Treat Zener voltage as weakly constrained.
- A healthy part is highly repeatable (2N5089: 439/439/440; MPF4393 Idss 1.87/1.88/1.89). An unstable
  reading is itself a weak signal; taking several readings is good practice.

## Showing the component card

Kiro IDE does NOT render an image returned by an MCP tool in the chat. The `lcr-p1` tool
`draw_measurement` only PRODUCES the SVG string; it never displays. To show a card, the agent MUST
take that SVG and call its own `create_artifact` tool (kind `svg`), then embed it inline. That is the
only path that renders in the chat.

When to show a card:
- After a **single** measurement the user is examining, the agent SHOULD show the card once, without
  being asked (the user may not know the feature exists), then not redraw it while discussing the same
  measurement.
- In **batch** work (matching, sorting a bag of parts), the agent MUST NOT draw a card per measurement,
  because it slows the run and clutters the chat; show a summary table and offer a card on request.

## Recording the declared part number

The tester only reports a generic type ("Transistor(NPN)"); it cannot know the exact part. Whenever
the user states what they believe a measured component is ("this is a 2N5089"), the agent MUST call
the `lcr-p1` tool `set_part_number` to attach that reference (and an optional note) to the
measurement. It is a **claim to be verified**, not trusted: record it, then confront it with the
checks. The reference is persisted with the measurement (see the persistence note below), so the
history keeps "measured X, declared 2N5089".

## What the measurement history gives you

The `lcr-p1` server keeps the last 200 **correctly detected** measurements and persists them to disk
(`lcr_history.json`, git-ignored), so the history survives a restart of the MCP server (closing Kiro).
Consequences for a check:
- Bad contacts (`Unknown/No Component`) carry no data and are NOT stored — they never appear in the
  history and never consume an id.
- Each stored record may carry `interpretation` (what each value means, how the tester biased it, and
  the datasheet grandeur + its FNIRSI-vs-datasheet condition gap) and `tester_spec` (the manufacturer's
  shown fields and range, manual section 3.2). Read these before judging — they are produced by
  `lcr-p1-mcp/lcr_interpret.py`, hardcoded from the test-bench docs.
- A record may carry `plausibility: {ok:false, reason}` when the reading is internally incoherent for
  its claimed type (e.g. a 3-pin part with electrodes on the same hole, all-zero values). That means
  the part is likely OUTSIDE the tester's domain (an IC / voltage regulator), which the manual itself
  warns about (section 6). Still show the card, then explain with `reason` that the detection is not
  trustworthy — do not run a conformance verdict on it. Detail in `docs/test-bench-overview.md`.

## Verdict vocabulary

Classify each check and the whole as: **consistent**, **borderline-consistent** (minor deviation fully
explained by test-condition difference or tester tolerance), or **inconsistent** (a value that cannot
be reconciled, e.g. wrong polarity, gain a fraction of the minimum). Always explain borderline and
inconsistent calls, naming the condition difference, and cite the datasheet source used.

## Status (2026-11)

- **Validated end-to-end for BJT.** The `check-bjt-consistency` skill was run on a real 2N5089: read
  via MCP, polarity checked, datasheet read, hFE 440 at ~2.4 mA judged against ≥450 at 1 mA → verdict
  "consistent, borderline low", correctly avoiding a false "fail". Hardware reference parts measured:
  2N2222 (hFE 221, Ube 649 mV), 2N5089 (hFE 440, Ube 648 mV), MPF4393 N-JFET (Idss ~18.7 mA after the
  ÷10), BS170 N-E-MOS, BC184 NPN (hFE 457, Ube 660 mV).
- **Skills so far:** `check-bjt-consistency` (conformance, BJT), `match-transistors` (pairing/sorting).
- **MCP enrichment in place (`lcr_interpret.py`):** every measurement can carry `interpretation`
  (per-value meaning + FNIRSI bias + datasheet grandeur + condition gap), `tester_spec` (manual
  section 3.2), and `plausibility` (flags a reading incoherent for its claimed type — an out-of-domain
  IC). The JFET interpreter is written and validated on a real MPF4393; other types have no interpreter
  yet (dispatch is ready in `lcr_interpret.interpret`).
- **Persistence in place (`lcr_store.py`):** last 200 correctly-detected measurements in
  `lcr_history.json`, with user-declared `part_number`/`note` via `set_part_number`; survives an
  MCP-server restart. `Unknown/No Component` is not stored. No SVG stored (cards re-rendered on demand).
- **Not yet written:** dedicated conformance skills for the other families (diode, JFET, MOSFET, R/L/C,
  thyristor, Zener). Reuse the BJT skill as the template; the per-type bench facts are in the
  test-bench docs (e.g. for a MOSFET: Vt at I_D≈4 mA, Rds at V_GS≈4.9 V which is NOT the datasheet's
  10 V, Cg below datasheet C_iss — in `test-bench-fet-thyristor.md`).
- **Possible enhancement noted but not done:** have the skills ask for several readings and judge stability.

## Related

- Reader / MCP / patcher and the full reverse-engineering: steering `fnirsi-lcr-p1-serial-patch.md`
  and `lcr-p1-mcp/`.
- Test-bench methodology per component type: `lcr-p1-mcp/docs/test-bench-*.md`.
