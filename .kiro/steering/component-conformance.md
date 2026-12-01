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

**PDF maps are allowed; they are not profiles.** A PDF map (`<pdf name>.map.json`) records how to
read one PDF's figures: which figure serves a check, what each curve is, which axis it uses, the
axis scale factor. It holds no spec value, no value read off a curve, no verdict, and
`datasheet-explorer/pdf_map.py validate` rejects any key outside its allowlist. It is tied to one
PDF by SHA-256 and re-checked on every use (`pdf_map.py check`: same hash, or same captions and
curve counts). Maps live in ONE place, next to the PDFs in `datasheets/`, and are shipped with
the project; the PDFs and their `.txt` extracts there stay git-ignored (user decision, 2026-12: a
single cache, no separate shared folder). The user approved maps (2026-11) after explicitly
rejecting stored datasheet numbers. A map is
an index, never values: do NOT add curve coordinates, axis calibration or a cropped figure image
to a map or next to it, even "to save time". The four designs weighed and why "map only" was kept
are in `datasheets/README.md`, "Design decisions".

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
- **Lookup order** (stop at the first source that yields the needed values; tested 2026-11 on 14
  project parts and the local MPF4393 PDF):
  1. **Local PDF in `datasheets/`**, or the `.txt` extract next to it. It is the real datasheet,
     the user put it there for that part, and it carries the test conditions. Read a PDF by
     extracting its text with a `uv run --with pymupdf` script, and save the extract as a `.txt`
     next to the PDF on first read (git-ignored), so the next check reads the `.txt`. `web_fetch`
     cannot read PDFs. Two traps in extracted text: tables covering several grades interleave
     their columns (`MPF4392 | MPF4393 | VGS | -2.0 | -0.5 | - | - | -5.0 | -3.0`), so map each
     column to its part; and a row's label can differ from its symbol (MPF4393's VGS(off) row is
     "Gate Source Voltage ... VGS", while searching "VGS(off)" first lands on a switching-time
     condition), so read the whole electrical table rather than searching one keyword.
  2. **datasheets.md, by part number:** `get_unified_datasheet(part_number=..., section=
     "electrical_characteristics", fields="min,typ,max,unit,source")`. It returns the exact public
     record with its rows (9 of 14 parts tested). `source` carries the excerpt with the test
     conditions (`_source` carries only an id). Rows are BETA LLM output (`review: unchecked`):
     take test conditions from the excerpt or the PDF, and trust the PDF if they disagree.
  3. **datasheets.md fallback, only when step 2 returns "No component found":** `search_component`.
     Keep only hits whose `category` matches the family (it matches substrings: "BC184" returns
     RS-485 ICs, "J201" returns jumpers). Prefer public records with an `electrical_characteristics`
     section. A private hit is a clone of a public record, often without electrical rows: follow its
     `public_component_uuid` (from `list_library`) and query that uuid. A variant or sibling
     (2N2222A for 2N2222) is a substitute: name it as such in the verdict. Do NOT search first:
     `search_component` shows the user's private clone instead of the public record, which lost the
     specs of 2N5089, 1N5817 and 1N34A in the test. `get_pdf_datasheet(component_uuid=...)` gives
     the PDF link of a hit.
  3b. **Import from DigiKey, automatically (user decision 2026-11: no confirmation):** when step 3
     finds no catalogue record but `search_component` returns `digikey_components` of the right
     part, call `add_to_library(part_number=<DigiKey part_number>, manufacturer=<its manufacturer>,
     datasheet_url=<its datasheet_url, prefixed "https:" when it starts with "//">)`. It downloads
     the PDF, creates a PUBLIC catalogue entry (and a private copy) and starts extraction; it is the
     same action as clicking a "From DigiKey" result on datasheets.md. Pick the hit by manufacturer:
     onsemi first (its PDFs are vector and captioned "Figure N"), then Central / Fairchild-layout,
     Diotec last (its PDFs have no "Figure N" captions, so no curve map). A different orderable
     suffix (2N3906BU for 2N3906) is the same die; an SMD sibling (MMBFJ201 for J201) is a
     substitute: say so. The PDF is readable at once (`get_pdf_datasheet(public uuid)`); the
     electrical rows need `wait_for_extraction(private uuid, until="parameters")` (45 s per call,
     call again while `state` is "extracting"). Seen 2026-11: 17 of 17 imports succeeded; one PDF
     download then returned HTTP 500 (BC182A), so retry once and move on.
     **Prefer `batch_import` as the resolver** (tested 2026-11): `batch_import(parts=[{part_number,
     manufacturer?}], dry_run=true)` writes nothing and returns, per part, a verdict (`digitise` =
     distributor datasheet found, `mint` = family match, `defer` = unresolved) plus the plan quota.
     It found onsemi datasheets for BC184 and PF5102 that `search_component` missed (it shows only
     5 substring hits). Then run it with `dry_run=false` on the rows worth importing and follow
     with `batch_import_status(job_uuid)`. You MUST check the resolved manufacturer and category
     before importing: a `mint` can be a false family match (AC128, a germanium transistor, was
     matched to SiTime oscillators). **Quota:** each digitised datasheet costs one unit of the
     plan's monthly allowance (100 public per month; library links and mints are free), so import
     only parts a check needs. Before a `digitise`, look for a catalogue variant of the same
     datasheet: the dry run proposed digitising 1N34A although the public "1N34A TR" (Central)
     already carries it; `search_component` finds such variants for free.
     **Unresolved parts** (`defer`, no distributor datasheet): web-search a direct PDF link
     (manufacturer, distributor or a datasheet archive), then run the import for real and call
     `batch_attach_datasheet(job_uuid, row_index, datasheet_url)` on the deferred row (worked for
     BC108 and 2SC828). If no PDF link is found, go to step 4.
     **PDF download:** after any import, get the PDF with `get_pdf_datasheet(component_uuid)` and a
     plain GET. It returned 404 for BC182 and BC239C (onsemi rows); then GET the distributor
     `datasheet_url` directly (some manufacturer sites return an HTML page instead of a PDF: check
     the file starts with `%PDF`).
  3c. **Wrong manufacturer's PDF, for a curve check (BJT, JFET):** if the PDF found by steps 1–3
     has no usable figure (`list_figures` finds no hFE-vs-Ic / transfer figure, typical of Diotec
     PDFs), look for another manufacturer's datasheet: `search_component(part_number,
     manufacturer="onsemi")`. `search_component` only asks DigiKey when the catalogue has no exact
     match, so the plain search hides other makers once one version is imported; adding
     `manufacturer` removes that exact match and brings back DigiKey's onsemi hits (2N3904 → onsemi
     2N3904BU, `2N3904-D.pdf`). Import the hit as in step 3b and use its PDF for the curve. Keep the
     number check on whichever datasheet has the rows.
  3d. **Figure triage before PDF work (curve checks):** `get_md_datasheet(component_uuid)` lists
     every figure of the datasheet in document order as `[Figure: <title> {id: ...}]`, with its page,
     including figures our `list_figures` cannot find (no "Figure N." caption, raster PDFs). Read it
     first. A titled hFE-vs-Ic / transfer figure → use the PDF on that page for `extract_curve`. Only
     package, pinout or logo pictures → the datasheet has NO curve (seen: Diotec 2N3904, Central
     2SC1815, onsemi BF256B, Philips BC107-109): skip the curve check and say so, then try step 3c.
     Generic titles ("Figure 2") → `get_figure_image(figure_id, component_uuid)` returns a cropped
     PNG (single-use URL, 10 min) to look at. That PNG is also the image to show the user, with
     "read by eye", when the PDF is raster or uncaptioned. It holds no vector data: it cannot carry
     the calibrated red mark, which still needs our crop of the PDF.
  4. **Still missing:** (1) web-search the official manufacturer URL and show it, (2) ask the user to
     download it and drop it into `datasheets/`. The `web_fetch` tool is blocked by anti-bot
     protection (SourceForge 403, Mouser "access denied", manufacturer CDNs), so never rely on it
     to download a datasheet.
- If the datasheets.md server is not connected (its tools are missing, or a call fails with an
  access error such as 401), tell the user before falling back: for best results the agent needs
  datasheets.md; add `"datasheets": { "url": "https://api.datasheets.md/mcp" }` to
  `.kiro/settings/mcp.json`, connect it and log in. Never fall back silently; mention it once per
  conversation, and say in the verdict that datasheets.md was not used.
- Never invent datasheet numbers. Every expected range traces to datasheet text actually read, or is
  labelled "general knowledge, unverified".

## The comparison must apply the FNIRSI bench knowledge

The whole point is to compare at matching conditions. Key facts (full detail in the test-bench docs):
- **BJT:** bench is rail 4.94 V, base via 470 kΩ, collector via 712 Ω, emitter direct. hFE is read at
  Ic ~ 2 mA. Datasheet hFE is often specified at 1 mA (or much higher, e.g. 150 mA for a 2N2222).
  hFE falls as Ic rises past a few mA, so a reading slightly **below** the 1 mA datasheet minimum is
  normal. Treat ~10% below minimum as **borderline-consistent**, not inconsistent. A reading **above**
  the maximum: up to ~25 % over for a lone part is borderline-consistent (the tester's VCE is ~4 V,
  higher than most datasheet rows); beyond ~25 %, or with a second independent sign (well above the
  25 °C typical curve, a Ube offset from a reference group, a whole batch over the max), it is
  inconsistent. Full rule in the `check-bjt-consistency` skill, step 5. The FNIRSI is not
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

- Serial reader and MCP server internals: steering `fnirsi-lcr-p1-mcp-reader.md` and `lcr-p1-mcp/`.
- Firmware patcher and the full reverse-engineering: steering `fnirsi-lcr-p1-serial-patch.md`
  (auto-included for firmware work).
- Test-bench methodology per component type: `lcr-p1-mcp/docs/test-bench-*.md`.
