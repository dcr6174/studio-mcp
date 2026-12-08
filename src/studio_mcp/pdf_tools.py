"""PDF operations on already-validated paths.

These functions know nothing about MCP or the sandbox: they take resolved
``Path`` objects (the server checks them first) and return plain dicts that
serialise cleanly to JSON. Every write goes to a temporary file in the target
directory and is moved into place, so a crash never leaves half a PDF behind.
"""

from __future__ import annotations

import importlib.util
import io
import os
import tempfile
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

from pypdf import PdfReader, PdfWriter
from pypdf.errors import PdfReadError

from .errors import StudioError

# Common paper sizes in PostScript points (1/72 inch), portrait orientation.
_PAPER_SIZES = {
    "A3": (842, 1191),
    "A4": (595, 842),
    "A5": (420, 595),
    "Letter": (612, 792),
    "Legal": (612, 1008),
    "Tabloid": (792, 1224),
}

METADATA_FIELDS = ("title", "author", "subject", "keywords", "creator", "producer")


def watermark_available() -> bool:
    """The watermark tool needs reportlab to draw text; it is an optional extra."""
    return importlib.util.find_spec("reportlab") is not None


def open_pdf(path: Path) -> PdfReader:
    try:
        reader = PdfReader(str(path))
    except (PdfReadError, OSError, ValueError) as exc:
        raise StudioError(f"Could not read {path.name} as a PDF: {exc}") from exc
    if reader.is_encrypted:
        try:
            ok = reader.decrypt("")
        except Exception as exc:  # pypdf raises several types for unsupported crypto
            raise StudioError(f"{path.name} is encrypted and could not be opened: {exc}") from exc
        if not ok:
            raise StudioError(f"{path.name} is password-protected; this server does not take passwords.")
    return reader


def _write(writer: PdfWriter, target: Path) -> None:
    fd, tmp = tempfile.mkstemp(prefix=".studio-mcp-", suffix=".pdf", dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as fh:
            writer.write(fh)
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _paper_label(width: float, height: float) -> str:
    w, h = sorted((round(width), round(height)))
    for name, (pw, ph) in _PAPER_SIZES.items():
        if abs(w - pw) <= 3 and abs(h - ph) <= 3:
            orientation = "portrait" if height >= width else "landscape"
            return f"{name} {orientation}"
    return "custom"


def _outline_titles(reader: PdfReader, limit: int = 200) -> list[str]:
    titles: list[str] = []

    def walk(items: Any, depth: int) -> None:
        for item in items:
            if len(titles) >= limit:
                return
            if isinstance(item, list):
                walk(item, depth + 1)
            else:
                title = getattr(item, "title", None)
                if title:
                    titles.append("  " * depth + str(title))

    try:
        walk(reader.outline, 0)
    except Exception:  # malformed outlines are common and never worth failing over
        return titles
    return titles


def _clean_metadata(reader: PdfReader) -> dict[str, str]:
    meta: Any = reader.metadata or {}
    return {str(k).lstrip("/"): str(v) for k, v in meta.items() if v is not None}


def info(path: Path) -> dict[str, Any]:
    """Page count, metadata, encryption, page sizes, text layer, outline."""
    try:
        raw_encrypted = PdfReader(str(path)).is_encrypted
    except Exception:
        raw_encrypted = False
    reader = open_pdf(path)
    sizes: dict[tuple[float, float, int], list[int]] = {}
    for i, page in enumerate(reader.pages, start=1):
        box = page.mediabox
        key = (round(float(box.width), 1), round(float(box.height), 1), int(page.rotation or 0) % 360)
        sizes.setdefault(key, []).append(i)
    page_sizes = [
        {
            "width_pt": w,
            "height_pt": h,
            "rotation": rot,
            "label": _paper_label(w, h),
            "page_count": len(pages),
            "first_page": pages[0],
        }
        for (w, h, rot), pages in sizes.items()
    ]
    probe = min(len(reader.pages), 5)
    has_text = any((reader.pages[i].extract_text() or "").strip() for i in range(probe))
    return {
        "file": path.name,
        "pages": len(reader.pages),
        "encrypted": raw_encrypted,
        "metadata": _clean_metadata(reader),
        "page_sizes": page_sizes,
        "has_text_layer": has_text,
        "outline": _outline_titles(reader),
        "pdf_version": reader.pdf_header.replace("%PDF-", ""),
        "size_bytes": path.stat().st_size,
    }


def page_count(path: Path) -> int:
    return len(open_pdf(path).pages)


def iter_page_text(path: Path, pages: Sequence[int] | None = None) -> Iterator[tuple[int, str]]:
    """Yield ``(page_number, text)`` for the requested 1-based pages."""
    reader = open_pdf(path)
    numbers = pages if pages is not None else range(1, len(reader.pages) + 1)
    for n in numbers:
        try:
            text = reader.pages[n - 1].extract_text() or ""
        except Exception:  # one broken content stream should not sink the document
            text = ""
        yield n, text


def extract_text(path: Path, pages: Sequence[int], max_chars: int) -> dict[str, Any]:
    out: list[dict[str, Any]] = []
    used = 0
    truncated = False
    for n, text in iter_page_text(path, pages):
        text = text.strip()
        if used + len(text) > max_chars:
            text = text[: max(0, max_chars - used)]
            truncated = True
        out.append({"page": n, "text": text, "chars": len(text)})
        used += len(text)
        if truncated:
            break
    return {
        "file": path.name,
        "pages": out,
        "truncated": truncated,
        "note": (
            f"Output capped at {max_chars} characters; request fewer pages to see the rest."
            if truncated
            else ""
        ),
    }


def merge(inputs: Sequence[Path], target: Path) -> dict[str, Any]:
    writer = PdfWriter()
    for path in inputs:
        writer.append(open_pdf(path))
    _write(writer, target)
    return {"output": target, "pages": len(writer.pages), "inputs": len(inputs)}


def extract_pages(path: Path, pages: Sequence[int], target: Path) -> dict[str, Any]:
    reader = open_pdf(path)
    writer = PdfWriter()
    for n in pages:
        writer.add_page(reader.pages[n - 1])
    _write(writer, target)
    return {"output": target, "pages": len(writer.pages)}


def rotate(path: Path, pages: Sequence[int], degrees: int, target: Path) -> dict[str, Any]:
    if degrees % 90 != 0:
        raise StudioError("Rotation must be a multiple of 90 degrees.")
    writer = PdfWriter(clone_from=open_pdf(path))
    for n in pages:
        writer.pages[n - 1].rotate(degrees % 360)
    _write(writer, target)
    return {"output": target, "rotated_pages": list(pages), "degrees": degrees % 360}


def reorder(path: Path, order: Sequence[int], target: Path) -> dict[str, Any]:
    reader = open_pdf(path)
    writer = PdfWriter()
    for n in order:
        writer.add_page(reader.pages[n - 1])
    _write(writer, target)
    return {"output": target, "pages": len(writer.pages), "order": list(order)}


def set_metadata(path: Path, fields: dict[str, str], target: Path) -> dict[str, Any]:
    unknown = set(fields) - set(METADATA_FIELDS)
    if unknown:
        raise StudioError(f"Unknown metadata fields: {sorted(unknown)}. Allowed: {list(METADATA_FIELDS)}.")
    writer = PdfWriter(clone_from=open_pdf(path))
    writer.add_metadata({f"/{k.capitalize()}": v for k, v in fields.items()})
    _write(writer, target)
    return {"output": target, "metadata": _clean_metadata(PdfReader(str(target)))}


def remove_metadata(path: Path, target: Path) -> dict[str, Any]:
    reader = open_pdf(path)
    removed = sorted(_clean_metadata(reader))
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    writer.metadata = None
    had_xmp = "/Metadata" in reader.root_object
    _write(writer, target)
    return {"output": target, "removed_fields": removed, "removed_xmp": had_xmp}


def _watermark_overlay(
    text: str, width: float, height: float, font_size: int, opacity: float, angle: float
) -> Any:
    from reportlab.pdfgen import canvas  # optional dependency, checked by watermark_available()

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(width, height))
    c.setFillAlpha(opacity)
    c.setFillGray(0.4)
    c.setFont("Helvetica-Bold", font_size)
    c.translate(width / 2, height / 2)
    c.rotate(angle)
    c.drawCentredString(0, -font_size / 3, text)
    c.save()
    buf.seek(0)
    return PdfReader(buf).pages[0]


def add_watermark_text(
    path: Path,
    text: str,
    pages: Sequence[int],
    target: Path,
    *,
    font_size: int = 48,
    opacity: float = 0.15,
    angle: float = 45.0,
) -> dict[str, Any]:
    if not watermark_available():
        raise StudioError("Watermarking needs reportlab: pip install 'studio-mcp[watermark]'.")
    if not text.strip():
        raise StudioError("Watermark text is empty.")
    if not 0.0 < opacity <= 1.0:
        raise StudioError("Opacity must be between 0 (exclusive) and 1.")
    writer = PdfWriter(clone_from=open_pdf(path))
    overlays: dict[tuple[float, float], Any] = {}
    for n in pages:
        page = writer.pages[n - 1]
        w, h = float(page.mediabox.width), float(page.mediabox.height)
        if (w, h) not in overlays:
            overlays[(w, h)] = _watermark_overlay(text, w, h, font_size, opacity, angle)
        page.merge_page(overlays[(w, h)])
    _write(writer, target)
    return {"output": target, "watermarked_pages": list(pages), "text": text}


def split(path: Path, groups: Sequence[Sequence[int]], out_dir: Path, stem: str) -> list[dict[str, Any]]:
    """Write one PDF per page group into ``out_dir``. Returns ``[{output, pages}]``."""
    from .pages import format_pages

    reader = open_pdf(path)
    results: list[dict[str, Any]] = []
    for group in groups:
        label = format_pages(list(group)).replace(",", "_")
        target = out_dir / f"{stem}-pages-{label}.pdf"
        n = 2
        while target.exists():
            target = out_dir / f"{stem}-pages-{label}-{n}.pdf"
            n += 1
        writer = PdfWriter()
        for p in group:
            writer.add_page(reader.pages[p - 1])
        _write(writer, target)
        results.append({"output": target, "pages": list(group)})
    return results
