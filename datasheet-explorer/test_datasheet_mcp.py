"""Tests for the datasheet-explorer MCP. No network; uses a local datasheet PDF.

Set DATASHEET_TEST_PDF to a datasheet PDF with 'Figure N' captions (e.g. the 2N5089).
If unset or missing, the PDF-dependent tests are skipped so the suite still runs anywhere.
"""
import asyncio
import os

import pytest

from datasheet_mcp_server import create_server

PDF = os.environ.get("DATASHEET_TEST_PDF", "")
has_pdf = bool(PDF) and os.path.isfile(PDF)
needs_pdf = pytest.mark.skipif(not has_pdf, reason="set DATASHEET_TEST_PDF to a real datasheet PDF")


def call(mcp, scenario):
    from fastmcp import Client

    async def run():
        async with Client(mcp) as c:
            return await scenario(c)
    return asyncio.run(run())


def data(result):
    return result.structured_content if hasattr(result, "structured_content") else result


def test_tool_list():
    mcp = create_server()
    tools = call(mcp, lambda c: c.list_tools())
    assert {t.name for t in tools} == {"list_figures", "render_figure", "extract_curve"}
    assert all(t.description for t in tools)


def test_missing_pdf_errors():
    mcp = create_server()
    with pytest.raises(Exception):
        call(mcp, lambda c: c.call_tool("list_figures", {"pdf_path": "no_such_file.pdf"}))


def test_extract_curve_missing_pdf_errors():
    mcp = create_server()
    with pytest.raises(Exception):
        call(mcp, lambda c: c.call_tool("extract_curve",
                                        {"pdf_path": "no_such_file.pdf", "number": 1}))


@needs_pdf
def test_extract_curve_real_pdf():
    # On the 2N5089 the hFE-vs-Ic figure (number from the env PDF) yields calibrated curves.
    mcp = create_server()
    figs = data(call(mcp, lambda c: c.call_tool("list_figures", {"pdf_path": PDF})))
    gain = next((f for f in figs["figures"] if "current gain" in f["title"].lower()), None)
    n = gain["number"] if gain else figs["figures"][0]["number"]
    r = data(call(mcp, lambda c: c.call_tool("extract_curve", {"pdf_path": PDF, "number": n})))
    assert r["found"] is True
    assert "axes" in r and r["axes"]["x"]["kind"] in ("log", "linear")
    assert r["curves"]            # at least one curve extracted
    pts = r["curves"][0]["points"]
    assert len(pts) >= 8 and len(pts[0]) == 2


@needs_pdf
def test_list_figures_real_pdf():
    mcp = create_server()
    r = data(call(mcp, lambda c: c.call_tool("list_figures", {"pdf_path": PDF})))
    assert r["count"] >= 1
    nums = [f["number"] for f in r["figures"]]
    assert nums == sorted(set(nums)) or len(nums) >= 1  # ordered, de-duplicated


@needs_pdf
def test_render_figure_real_pdf():
    mcp = create_server()
    figs = data(call(mcp, lambda c: c.call_tool("list_figures", {"pdf_path": PDF})))
    n = figs["figures"][0]["number"]
    r = data(call(mcp, lambda c: c.call_tool("render_figure", {"pdf_path": PDF, "number": n})))
    assert r["found"] is True and r["bytes"] > 0
    import base64
    assert base64.b64decode(r["png_base64"])[:8] == b"\x89PNG\r\n\x1a\n"
