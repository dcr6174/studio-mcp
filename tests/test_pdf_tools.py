"""Each PDF operation against real generated PDFs."""

import pytest
from pypdf import PdfReader, PdfWriter

from studio_mcp import pdf_tools
from studio_mcp.errors import StudioError


def text_of(path, page=0):
    return PdfReader(str(path)).pages[page].extract_text()


def test_info(three_page, letter_pdf):
    info = pdf_tools.info(three_page)
    assert info["pages"] == 3
    assert info["encrypted"] is False
    assert info["has_text_layer"] is True
    assert info["metadata"]["Title"] == "Report"
    assert info["page_sizes"][0]["label"] == "A4 portrait"
    assert pdf_tools.info(letter_pdf)["page_sizes"][0]["label"] == "Letter portrait"


def test_info_outline_and_blank_pdf(root):
    writer = PdfWriter()
    writer.add_blank_page(200, 100)
    writer.add_outline_item(title="Chapter 1", page_number=0)
    path = root / "blank.pdf"
    writer.write(str(path))
    info = pdf_tools.info(path)
    assert info["has_text_layer"] is False
    assert info["outline"] == ["Chapter 1"]
    assert info["page_sizes"][0]["label"] == "custom"


def test_encrypted_with_password_is_refused(root, three_page):
    writer = PdfWriter(clone_from=str(three_page))
    writer.encrypt(user_password="hunter2", owner_password="owner")
    path = root / "locked.pdf"
    writer.write(str(path))
    with pytest.raises(StudioError, match="password"):
        pdf_tools.info(path)


def test_not_a_pdf(root):
    bad = root / "bad.pdf"
    bad.write_bytes(b"this is not a pdf")
    with pytest.raises(StudioError):
        pdf_tools.info(bad)


def test_extract_text_per_page_and_truncation(three_page):
    out = pdf_tools.extract_text(three_page, [3, 1], max_chars=10_000)
    assert [p["page"] for p in out["pages"]] == [3, 1]
    assert "charlie" in out["pages"][0]["text"]
    capped = pdf_tools.extract_text(three_page, [1, 2, 3], max_chars=20)
    assert capped["truncated"] is True
    assert sum(p["chars"] for p in capped["pages"]) == 20


def test_merge(root, three_page, letter_pdf):
    res = pdf_tools.merge([three_page, letter_pdf], root / "m.pdf")
    reader = PdfReader(str(res["output"]))
    assert len(reader.pages) == 4
    assert "delta" in reader.pages[3].extract_text()


def test_extract_pages_in_order(root, three_page):
    res = pdf_tools.extract_pages(three_page, [3, 1], root / "e.pdf")
    assert res["pages"] == 2
    assert "charlie" in text_of(res["output"], 0)
    assert "alpha" in text_of(res["output"], 1)


def test_split(root, three_page):
    out_dir = root / "parts"
    out_dir.mkdir()
    parts = pdf_tools.split(three_page, [[1, 2], [3]], out_dir, "report")
    names = [p["output"].name for p in parts]
    assert names == ["report-pages-1-2.pdf", "report-pages-3.pdf"]
    assert len(PdfReader(str(parts[0]["output"])).pages) == 2


def test_rotate(root, three_page):
    res = pdf_tools.rotate(three_page, [2], 90, root / "r.pdf")
    reader = PdfReader(str(res["output"]))
    assert [p.rotation for p in reader.pages] == [0, 90, 0]
    assert pdf_tools.rotate(three_page, [1], -90, root / "r2.pdf")["degrees"] == 270
    with pytest.raises(StudioError):
        pdf_tools.rotate(three_page, [1], 45, root / "r3.pdf")


def test_reorder_with_duplicates(root, three_page):
    res = pdf_tools.reorder(three_page, [3, 2, 1, 1], root / "o.pdf")
    reader = PdfReader(str(res["output"]))
    assert len(reader.pages) == 4
    assert "charlie" in reader.pages[0].extract_text()
    assert "alpha" in reader.pages[3].extract_text()


def test_set_and_remove_metadata(root, three_page):
    res = pdf_tools.set_metadata(three_page, {"title": "New", "author": "Me"}, root / "meta.pdf")
    assert res["metadata"]["Title"] == "New"
    assert res["metadata"]["Author"] == "Me"
    with pytest.raises(StudioError, match="Unknown"):
        pdf_tools.set_metadata(three_page, {"colour": "red"}, root / "x.pdf")
    clean = pdf_tools.remove_metadata(res["output"], root / "clean.pdf")
    assert "Title" in clean["removed_fields"]
    assert not PdfReader(str(clean["output"])).metadata
    assert "alpha" in text_of(clean["output"])


def test_watermark(root, three_page):
    assert pdf_tools.watermark_available()
    res = pdf_tools.add_watermark_text(three_page, "DRAFT", [1, 3], root / "w.pdf")
    reader = PdfReader(str(res["output"]))
    assert "DRAFT" in reader.pages[0].extract_text()
    assert "DRAFT" not in reader.pages[1].extract_text()
    assert "alpha" in reader.pages[0].extract_text()
    with pytest.raises(StudioError):
        pdf_tools.add_watermark_text(three_page, "x", [1], root / "w2.pdf", opacity=0)


def test_failed_write_leaves_no_partial_file(root, three_page, monkeypatch):
    def boom(self, stream):
        stream.write(b"partial")
        raise RuntimeError("disk full")

    monkeypatch.setattr(PdfWriter, "write", boom)
    with pytest.raises(RuntimeError):
        pdf_tools.extract_pages(three_page, [1], root / "never.pdf")
    assert not (root / "never.pdf").exists()
    assert not list(root.glob(".studio-mcp-*"))
