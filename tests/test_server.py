"""End-to-end through the MCP protocol: in-process client, and a real stdio subprocess."""

import json
import sys

import pytest
from mcp import Client, StdioServerParameters

from studio_mcp.server import ServerConfig, build_server

WRITE_TOOLS = {
    "pdf_merge",
    "pdf_split",
    "pdf_extract_pages",
    "pdf_rotate",
    "pdf_reorder",
    "pdf_set_metadata",
    "pdf_remove_metadata",
    "pdf_add_watermark_text",
}
READ_TOOLS = {"pdf_info", "pdf_extract_text", "index_folder", "search_documents", "list_indexed"}

pytestmark = pytest.mark.anyio


def data(result):
    assert not result.is_error, result.content
    return result.structured_content


async def test_list_tools_has_descriptions_and_schemas(root):
    async with Client(build_server(ServerConfig(roots=[root]))) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
    assert set(tools) == READ_TOOLS | WRITE_TOOLS
    for tool in tools.values():
        assert tool.description and len(tool.description) > 30
    assert tools["pdf_info"].annotations.read_only_hint is True
    assert tools["pdf_merge"].annotations.read_only_hint is False
    assert "description" in tools["pdf_extract_text"].input_schema["properties"]["pages"]


async def test_read_only_hides_write_tools(root):
    async with Client(build_server(ServerConfig(roots=[root], read_only=True))) as client:
        names = {t.name for t in (await client.list_tools()).tools}
    assert names == READ_TOOLS


async def test_pdf_tools_over_protocol(root, three_page):
    async with Client(build_server(ServerConfig(roots=[root]))) as client:
        info = data(await client.call_tool("pdf_info", {"path": "report.pdf"}))
        assert info["pages"] == 3
        text = data(await client.call_tool("pdf_extract_text", {"path": "report.pdf", "pages": "2-3"}))
        assert [p["page"] for p in text["pages"]] == [2, 3]
        merged = data(await client.call_tool("pdf_merge", {"paths": ["report.pdf", "report.pdf"]}))
        assert merged["output"] == "report-merged.pdf" and merged["pages"] == 6
        extracted = data(await client.call_tool("pdf_extract_pages", {"path": "report.pdf", "pages": "1-2"}))
        assert extracted["output"] == "report-pages-1-2.pdf"
        split = data(await client.call_tool("pdf_split", {"path": "report.pdf", "ranges": ["1", "2-3"]}))
        assert [f["output"] for f in split["files"]] == [
            "report-split/report-pages-1.pdf",
            "report-split/report-pages-2-3.pdf",
        ]
        rotated = data(await client.call_tool("pdf_rotate", {"path": "report.pdf", "degrees": 90}))
        assert rotated["output"] == "report-rotated.pdf"
        reordered = data(await client.call_tool("pdf_reorder", {"path": "report.pdf", "order": "last-1"}))
        assert reordered["order"] == [3, 2, 1]
        meta = data(await client.call_tool("pdf_set_metadata", {"path": "report.pdf", "title": "T"}))
        assert meta["metadata"]["Title"] == "T"
        wm = data(await client.call_tool("pdf_add_watermark_text", {"path": "report.pdf", "text": "DRAFT"}))
        assert wm["output"] == "report-watermarked.pdf"


async def test_inputs_never_overwritten_and_overwrite_rules(root, three_page):
    original = three_page.read_bytes()
    async with Client(build_server(ServerConfig(roots=[root]))) as client:
        res = data(
            await client.call_tool(
                "pdf_rotate", {"path": "report.pdf", "degrees": 90, "output": "report.pdf"}
            )
        )
        assert res["output"] == "report-2.pdf"
        bad = await client.call_tool(
            "pdf_rotate", {"path": "report.pdf", "degrees": 90, "output": "report.pdf", "overwrite": True}
        )
        assert bad.is_error
        # A file the server made may be replaced when asked explicitly.
        first = data(await client.call_tool("pdf_remove_metadata", {"path": "report.pdf"}))
        again = data(
            await client.call_tool(
                "pdf_remove_metadata", {"path": "report.pdf", "output": first["output"], "overwrite": True}
            )
        )
        assert again["output"] == first["output"] == "report-clean.pdf"
    assert three_page.read_bytes() == original


async def test_errors_are_readable_tool_errors(root, outside, three_page):
    (outside / "x.pdf").write_bytes(b"%PDF-1.4")
    async with Client(build_server(ServerConfig(roots=[root]))) as client:
        escape = await client.call_tool("pdf_info", {"path": str(outside / "x.pdf")})
        assert escape.is_error and "outside the allowed roots" in escape.content[0].text
        bad_range = await client.call_tool("pdf_extract_text", {"path": "report.pdf", "pages": "9"})
        assert bad_range.is_error and "3 pages" in bad_range.content[0].text
        not_indexed = await client.call_tool("search_documents", {"query": "x"})
        assert not_indexed.is_error and "index_folder" in not_indexed.content[0].text


async def test_search_resources_and_prompts(root, three_page):
    (root / "notes.txt").write_text("The quarterly budget is 42000 dollars.")
    async with Client(build_server(ServerConfig(roots=[root]))) as client:
        summary = data(await client.call_tool("index_folder", {"path": "."}))
        assert summary["documents"] == 2
        hits = data(await client.call_tool("search_documents", {"query": "charlie", "top_k": 3}))["results"]
        assert hits[0]["citation"] == "report.pdf, p. 3"
        listed = data(await client.call_tool("list_indexed", {}))["documents"]
        assert {d["file"] for d in listed} == {"report.pdf", "notes.txt"}

        resources = (await client.list_resources()).resources
        assert {r.name for r in resources} == {"report.pdf", "notes.txt"}
        pdf_uri = next(r.uri for r in resources if r.name == "report.pdf")
        contents = (await client.read_resource(pdf_uri)).contents
        assert "--- page 3 ---" in contents[0].text

        prompts = {p.name for p in (await client.list_prompts()).prompts}
        assert prompts == {"summarise-pdf", "find-in-my-documents"}
        prompt = await client.get_prompt("find-in-my-documents", {"question": "What is the budget?"})
        assert "search_documents" in prompt.messages[0].content.text


async def test_stdio_subprocess(root, three_page, tmp_path):
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "studio_mcp", "--root", str(root), "--read-only", "--cache-dir", str(tmp_path / "cache")],
    )
    async with Client(params) as client:
        names = {t.name for t in (await client.list_tools()).tools}
        assert names == READ_TOOLS
        result = await client.call_tool("pdf_info", {"path": "report.pdf"})
        assert json.loads(result.content[0].text)["pages"] == 3
        data(await client.call_tool("index_folder", {}))
    assert (tmp_path / "cache" / "index.json").is_file()


def test_cli_rejects_missing_root(tmp_path, capsys):
    from studio_mcp.cli import main

    assert main(["--root", str(tmp_path / "missing")]) == 2
    assert "not an existing directory" in capsys.readouterr().err
