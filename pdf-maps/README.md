# pdf-maps

Shared **PDF maps**: reading notes for a datasheet PDF, so a check does not have to explore the
PDF again. One file per PDF, `<pdf name>.map.json`.

A map says **how to read** a PDF's figures: which figure serves which check, what each curve is,
which axis it uses, the axis scale factor. It never says **what a part should measure**: no
min/typ/max, no value read off a curve, no verdict. The numbers are always read from the datasheet
at check time. `datasheet-explorer/pdf_map.py validate` rejects any key outside the allowed list.

## No vendor content

The PDFs themselves are vendor-copyrighted and are **never** stored here (nor anywhere in this
repo). A map only names the PDF and says where to download it.

## Same PDF, guaranteed

Each map records the PDF's **SHA-256** and where to get it (`pdf.get_it`: the datasheets.md uuid
and/or the manufacturer URL). Download from there and you get the exact file the map was built from.
On every use, the map is re-checked against the PDF you have:

| Your PDF | Result |
|---|---|
| same SHA-256 | `exact`: usable (captions and curve counts are re-checked anyway) |
| different SHA-256 (another revision or mirror) | `compatible` only if every mapped figure has the same caption at the same number and the same curve count; otherwise rejected, and the agent explores the PDF again |

```powershell
uv run --no-project --with pymupdf python datasheet-explorer/pdf_map.py check datasheets/MPF4393.pdf
```

## Where maps come from

The agent writes a **local** map next to the PDF (`datasheets/<pdf name>.map.json`, git-ignored)
the first time a curve check explores that PDF. A map is shared by copying it here, after a check
you trust. Local maps are read first, then the ones here.

## Design decisions (2026-11)

A map is an **index** of the PDF: where things are and what they mean. It never holds the values a
verdict is computed from. Four designs were weighed; the project keeps the first.

| Design | Stored | Decision |
|---|---|---|
| **A. Map only** | figure, caption, curve meanings, axes, scale factor | **Kept.** Every value is read from the user's PDF at check time; nothing from the vendor is stored. |
| B. Map + local crop | A + the figure PNG next to the PDF | Rejected: re-rendering takes ~50 ms, and the red dot still needs the PDF (see below). |
| C. Map + shared crop | B, in this folder | Rejected: the PNG is a copy of the vendor's copyrighted figure. |
| D. Self-contained profile | crop + axis calibration + curve points | Rejected: it is a per-part profile of stored values, which the project does not do. |

Why curve coordinates are not stored:
- **A PDF revision could go unnoticed.** A map is accepted on a different PDF when the captions and
  curve counts match, but a manufacturer can redraw a curve and keep both. Stored points would then
  be wrong for the user's PDF. Re-extracting always reads the PDF actually in hand.
- **Traceability.** Every number in a verdict must come from the datasheet read at check time.
- **Extraction errors would be frozen** and shared, and fixes to `extract_curve` would not reach them.
- **Vendor content.** A digitised curve is the manufacturer's data, redistributed without the PDF.
- **No speed gain:** `extract_curve` takes ~40 ms.

Why the PDF is needed anyway:
- The figure shown to the user is a crop of the PDF page, keeping the datasheet's own look; only
  the red mark is drawn on it.
- The red mark is placed with the axis calibration, computed from the PDF's vector content; a
  PNG alone cannot place it.
- The number check needs the datasheet's tables (PDF or datasheets.md), and datasheets.md also
  serves the PDF, so a check rarely has the numbers without the PDF.

Possible later addition, not built: store curve points **only as a cross-check** (re-extract, compare,
warn on drift), never as the source of a value.

## Contributing a map

1. Run a curve check (BJT or JFET skill) on the PDF, so the agent writes the local map.
2. Look at the rendered figure and confirm each curve's `meaning` and the axis scale.
3. `pdf_map.py validate <map>` and `pdf_map.py check <pdf> --map <map>` must both print `"ok": true`.
4. Make sure `pdf.get_it` points to a public source of the identical file (same SHA-256).
5. Copy the map here and open a pull request. Never add the PDF.
