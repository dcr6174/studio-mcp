"""Chunking, BM25 ranking, page citations, persistence."""

from conftest import write_pdf

from studio_mcp.search import BM25, DocumentIndex, chunk_text, tokenize


def test_tokenize_stems_and_drops_stopwords():
    assert tokenize("The Invoices are Overdue") == ["invoice", "overdue"]
    assert tokenize("INV-2041 total") == ["inv", "2041", "total"]


def test_bm25_prefers_rare_terms_and_shorter_docs():
    docs = [
        tokenize("payment terms net thirty days"),
        tokenize("the warranty covers parts and labour for two years"),
        tokenize("payment payment payment schedule with many many extra filler words here and there"),
    ]
    bm = BM25(docs)
    scores = bm.scores(tokenize("warranty"))
    assert scores[1] > 0 and scores[0] == 0 and scores[2] == 0
    pay = bm.scores(tokenize("payment terms"))
    assert pay[0] > pay[2] > pay[1]


def test_chunk_text_overlap_and_lines():
    text = "\n".join(f"word{i}" for i in range(100))
    chunks = chunk_text(text, max_words=40, overlap=10)
    assert chunks[0][0] == 1
    assert chunks[1][0] == 31  # starts 10 words before the previous window ended
    assert "word99" in chunks[-1][1]


def test_chunk_text_prefers_paragraph_breaks():
    para1 = " ".join(["alpha"] * 30)
    para2 = " ".join(["bravo"] * 30)
    chunks = chunk_text(f"{para1}\n\n{para2}", max_words=40, overlap=0)
    assert chunks[0][1] == para1
    assert chunks[1][1].startswith("bravo")


def test_index_is_page_aware_with_citations(root, sandbox):
    write_pdf(root / "contract.pdf", ["intro text", "termination requires ninety days notice", "signatures"])
    (root / "notes.md").write_text("# Meeting\n\nWe agreed the budget is 42000.\n")
    idx = DocumentIndex()
    summary = idx.index_folder(root, sandbox)
    assert summary["added"] == 2
    hits = idx.search("termination notice")
    assert hits[0]["file"] == "contract.pdf"
    assert hits[0]["page"] == 2
    assert hits[0]["citation"] == "contract.pdf, p. 2"
    md = idx.search("budget")[0]
    assert md["file"] == "notes.md" and md["line"] == 1 and md["page"] is None
    assert idx.search("zzzz-nothing") == []


def test_index_skips_symlink_escapes_hidden_and_unsupported(root, outside, sandbox):
    (outside / "secret.txt").write_text("classified password list")
    (root / "leak.txt").symlink_to(outside / "secret.txt")
    (root / ".hidden").mkdir()
    (root / ".hidden" / "h.txt").write_text("classified")
    (root / "image.png").write_bytes(b"\x89PNG")
    (root / "ok.txt").write_text("public info")
    idx = DocumentIndex()
    summary = idx.index_folder(root, sandbox)
    assert summary["documents"] == 1
    assert any("outside" in s["reason"] for s in summary["skipped"])
    assert idx.search("classified") == []


def test_reindex_detects_changes(root, sandbox):
    f = root / "a.txt"
    f.write_text("first version")
    idx = DocumentIndex()
    idx.index_folder(root, sandbox)
    again = idx.index_folder(root, sandbox)
    assert again["unchanged"] == 1 and again["added"] == 0
    f.write_text("second version with zebra")
    import os

    os.utime(f, (f.stat().st_atime, f.stat().st_mtime + 5))
    third = idx.index_folder(root, sandbox)
    assert third["updated"] == 1
    assert idx.search("zebra")


def test_persisted_index_reloads_and_drops_stale(root, sandbox, tmp_path):
    cache = tmp_path / "cache"
    (root / "keep.txt").write_text("persistent penguin")
    (root / "gone.txt").write_text("vanishing walrus")
    DocumentIndex(cache_dir=cache).index_folder(root, sandbox)
    assert (cache / "index.json").is_file()
    (root / "gone.txt").unlink()
    fresh = DocumentIndex(cache_dir=cache)
    assert fresh.load(sandbox) == 1
    assert fresh.search("penguin")[0]["file"] == "keep.txt"
    assert fresh.search("walrus") == []


def test_full_text_has_page_markers(root, sandbox):
    write_pdf(root / "two.pdf", ["first", "second"])
    idx = DocumentIndex()
    idx.index_folder(root, sandbox)
    doc = next(iter(idx.docs.values()))
    assert "--- page 2 ---\nsecond" in doc.full_text()
