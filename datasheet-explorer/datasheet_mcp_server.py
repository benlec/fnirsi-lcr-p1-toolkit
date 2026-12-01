# /// script
# requires-python = ">=3.10"
# dependencies = ["fastmcp", "pymupdf"]
# ///
"""MCP server (stdio) that explores the figures of a datasheet PDF.

The datasheets.md MCP gives a datasheet's text, tables and figure *images*, but not the
*data* behind a plotted curve. This server turns a datasheet curve back into numbers so a
measured value can be placed on it ("is my part in the clear?"). It works on a local PDF
path (download the PDF first, e.g. via the datasheets.md MCP get_pdf_datasheet link).

stdout carries MCP traffic; logs go to stderr.

    uv run datasheet_mcp_server.py

Capability status (honest):
  - list_figures  : implemented, proven on real datasheets.
  - render_figure : implemented, proven (returns the figure as a PNG the agent can show).
  - extract_curve : implemented for VECTOR PDFs, bench-validated on BJT (hFE vs Ic) and JFET
                    (Id vs Vgs / Rds vs Vgs) figures with log/linear axis calibration. Does not
                    handle scanned/raster datasheets. See docs/extract_curve-known-limitations.md.
"""
import argparse
import base64
import logging
import os
import sys
from typing import Any, Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import datasheet_pdf as dpdf  # noqa: E402

log = logging.getLogger("datasheet-explorer")

READ_ONLY = {"readOnlyHint": True, "idempotentHint": True, "openWorldHint": False}

INSTRUCTIONS = """\
Explore the figures of a local datasheet PDF, to place a measured value on a datasheet curve.

Workflow:
1. Have the PDF on disk (download it first; the datasheets.md MCP get_pdf_datasheet gives a link).
2. list_figures(pdf_path) -> every "Figure N" with its title and page.
3. render_figure(pdf_path, number) -> the figure as a PNG (base64). Show it with your artifact
   tool so the user sees the real figure from the datasheet.
4. extract_curve(pdf_path, number) -> the calibrated (x, y) data series of the figure's curve(s).
   Vector PDFs only. A normalized Y axis (multiplier around 1) gives the shape only — multiply by
   the datasheet's specced value for an absolute number.

This server reads curves; it does not judge conformance. Placing a measurement on a curve is an
indicator (the curve is the manufacturer's TYPICAL part), never a proof of authenticity.
"""


def create_server():
    from fastmcp import FastMCP
    from fastmcp.exceptions import ToolError

    mcp = FastMCP("datasheet-explorer", instructions=INSTRUCTIONS)

    def _require_pdf(pdf_path: str) -> str:
        p = os.path.abspath(os.path.expanduser(pdf_path))
        if not os.path.isfile(p):
            raise ToolError(f"PDF not found: {pdf_path}")
        return p

    @mcp.tool(annotations=READ_ONLY)
    def list_figures(pdf_path: str) -> dict[str, Any]:
        """List every 'Figure N' in a datasheet PDF, in document order.

        pdf_path: path to a local datasheet PDF.
        Returns {count, figures:[{number, title, page, caption_x, caption_y}]}. Use the number
        with render_figure / extract_curve. Proven on real datasheets (e.g. the 2N5089 has 12).
        """
        figures = dpdf.list_figures(_require_pdf(pdf_path))
        return {"count": len(figures), "figures": figures}

    @mcp.tool(annotations=READ_ONLY)
    def render_figure(pdf_path: str, number: int, zoom: float = 3.0) -> dict[str, Any]:
        """Render one figure's graph region as a PNG (base64), so the agent can show it.

        pdf_path: local PDF. number: the N in "Figure N" (see list_figures). zoom: raster scale.
        Returns {found, number, png_base64, bytes}. The agent should write the PNG to a file and
        register it with its artifact tool (an MCP result is not shown as an image by itself).
        """
        png = dpdf.render_figure(_require_pdf(pdf_path), number, zoom=zoom)
        if png is None:
            return {"found": False, "number": number, "png_base64": None, "bytes": 0}
        return {"found": True, "number": number,
                "png_base64": base64.b64encode(png).decode("ascii"), "bytes": len(png)}

    @mcp.tool(annotations=READ_ONLY)
    def extract_curve(pdf_path: str, number: int) -> dict[str, Any]:
        """Extract the data series (x, y) of the curve(s) in 'Figure N' of a datasheet PDF.

        pdf_path: local PDF. number: the N in "Figure N" (see list_figures).
        Returns {found, number, axes:{x:{kind},y:{kind}}, curves:[{n, points:[[x,y],...]}], note}.
        Points are in the figure's own axis units; `axes[*].kind` is "log" or "linear". Curves are
        largest-first and unlabelled — map them to conditions (temperature, Idss class) via the
        figure's legend. If a curve's Y axis is NORMALIZED (a multiplier around 1, e.g. an hFE-vs-Ic
        plot), the points give only the shape; multiply by the datasheet's specced value for an
        absolute number.

        Vector PDFs only (scanned/raster datasheets are not handled). Placing a reading on a curve
        is an indicator against the manufacturer's TYPICAL part, never a proof of authenticity.
        """
        return dpdf.extract_curve(_require_pdf(pdf_path), number)

    return mcp


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.parse_args(argv)
    logging.basicConfig(stream=sys.stderr, level=logging.INFO,
                        format="%(asctime)s %(name)s %(levelname)s %(message)s")
    create_server().run(transport="stdio", show_banner=False)


if __name__ == "__main__":
    main()
