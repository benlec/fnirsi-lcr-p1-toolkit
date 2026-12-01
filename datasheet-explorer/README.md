# datasheet-explorer

An MCP server that turns the **curves** of a datasheet PDF back into data, so a measured value
can be placed on a datasheet curve ("is my part in the clear?" — like a growth chart).

## Why it exists

The `datasheets.md` MCP gives a datasheet's text, tables (min/typ/max) and figure **images** —
but not the **data points** behind a plotted curve. For the conformance/"carnet de santé" idea we
need the curve as numbers. This server does that, from a **local PDF** (download it first; the
`datasheets.md` MCP `get_pdf_datasheet` returns a link).

## Tools

| Tool | Status | What it does |
|---|---|---|
| `list_figures(pdf_path)` | ✅ done, proven | Every "Figure N" + title + page (2N5089 → 12 figures). |
| `render_figure(pdf_path, number)` | ✅ done, proven | The figure's graph region as a PNG (base64). The agent writes it to a file and shows it via its artifact tool. |
| `extract_curve(pdf_path, number)` | ✅ done (vector PDFs) | The calibrated (x, y) series of the figure's curve(s), with per-axis log/linear kind. Bench-validated on BJT hFE-vs-Ic and JFET transfer figures. Vector PDFs only; a normalized Y axis gives the shape only. See `docs/extract_curve-known-limitations.md`. |

## Files

| Path | Role |
|---|---|
| `datasheet_pdf.py` | Pure PDF-figure logic (PyMuPDF): `list_figures`, `render_figure`, `_figure_region`. Unit-testable without the MCP. |
| `datasheet_mcp_server.py` | FastMCP stdio server exposing the tools. `uv run datasheet_mcp_server.py`. |
| `test_datasheet_mcp.py` | Tests. PDF-dependent ones use `DATASHEET_TEST_PDF`; skipped if unset. |
| `pdf_map.py` | PDF maps: `check <pdf>` verifies a map (`<pdf>.map.json` next to the PDF or in `../datasheets/`) against the PDF by SHA-256, captions and curve counts; `validate <map>` rejects any spec value or curve reading. See `../datasheets/README.md`. |
| `test_pdf_map.py` | Tests for `pdf_map.py` (same `DATASHEET_TEST_PDF` rule). |

## What is proven, and the honest limits

Proven on real datasheets (2N5089, MPF4393): listing figures, delimiting a figure's region by its
caption, and rendering it. Curve **extraction** is only demonstrated in spirit — vector curves come
out of PyMuPDF `get_drawings` and the grid can be dropped by x-monotonicity, but **axis calibration
(log scales) and the raster path (numpy/Pillow) are not built yet**.

Key facts learned while prototyping (see the conversation / future steering):
- vector vs raster depends on the **manufacturer's PDF**, not the part (onsemi = vector, Diotec = raster) — the extractor must handle both;
- a page holds **several figures**; delimit each by its caption;
- a figure holds **several curves** (identify by legend/conditions);
- axes are often **log**; the curve may be **normalised** (variation, not absolute value);
- a datasheet curve is the manufacturer's **typical** part → an indicator, never proof of authenticity.

## Dependencies (minimalist, on purpose)

`pymupdf` (PDF read + vector + render), and later `numpy`/`Pillow` for the raster path. No OpenCV,
no third-party plot-digitiser vendored in.

## Not related to

`firmware-patcher/` and `lcr-p1-mcp/` — this block only reads datasheet PDFs.
