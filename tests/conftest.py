"""Shared fixtures: real PDFs generated on the fly with reportlab."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path

import pytest
from reportlab.lib.pagesizes import A4, letter
from reportlab.pdfgen import canvas

from studio_mcp.safety import Sandbox

MakePdf = Callable[..., Path]


def write_pdf(
    path: Path,
    pages: Sequence[str],
    *,
    pagesize: tuple[float, float] = A4,
    title: str | None = None,
    author: str | None = None,
) -> Path:
    c = canvas.Canvas(str(path), pagesize=pagesize)
    if title:
        c.setTitle(title)
    if author:
        c.setAuthor(author)
    for text in pages:
        y = pagesize[1] - 72
        for line in text.splitlines() or [""]:
            c.drawString(72, y, line)
            y -= 14
        c.showPage()
    c.save()
    return path


@pytest.fixture
def root(tmp_path: Path) -> Path:
    r = tmp_path / "root"
    r.mkdir()
    return r.resolve()


@pytest.fixture
def outside(tmp_path: Path) -> Path:
    o = tmp_path / "outside"
    o.mkdir()
    return o.resolve()


@pytest.fixture
def sandbox(root: Path) -> Sandbox:
    return Sandbox.from_paths([root])


@pytest.fixture
def make_pdf(root: Path) -> MakePdf:
    def _make(name: str, pages: Sequence[str], **kwargs) -> Path:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        return write_pdf(path, pages, **kwargs)

    return _make


@pytest.fixture
def three_page(make_pdf: MakePdf) -> Path:
    return make_pdf("report.pdf", ["alpha page one", "bravo page two", "charlie page three"], title="Report")


@pytest.fixture
def letter_pdf(make_pdf: MakePdf) -> Path:
    return make_pdf("letter.pdf", ["delta letter page"], pagesize=letter)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"
