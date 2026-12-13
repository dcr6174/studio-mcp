"""Page-range parsing. Pure functions, no PDF library involved.

Accepted syntax (1-based, comma separated, whitespace ignored)::

    "all" or ""     every page
    "5"             a single page
    "1-3"           an inclusive range
    "8-"  "-3"      open-ended ranges (to the end / from the start)
    "last"          the final page; also usable in ranges ("3-last")
    "5-3"          a descending range (5, 4, 3) - useful for reordering

Parsing never silently clamps: a page past the end is an error, because a
model that asks for page 40 of a 12-page file has misunderstood something.
"""

from __future__ import annotations

from .errors import PageRangeError


def _page_number(token: str, n_pages: int) -> int:
    token = token.strip().lower()
    if token in ("last", "end"):
        return n_pages
    if not token.isdecimal():
        raise PageRangeError(f"Not a page number: {token!r}")
    page = int(token)
    if page < 1:
        raise PageRangeError("Page numbers start at 1.")
    if page > n_pages:
        raise PageRangeError(f"Page {page} is past the end of the document ({n_pages} pages).")
    return page


def parse_pages(spec: str | None, n_pages: int, *, allow_duplicates: bool = False) -> list[int]:
    """Turn a page specification into an ordered list of 1-based page numbers.

    Order is preserved ("3,1,2" -> [3, 1, 2]). Duplicates are dropped unless
    ``allow_duplicates`` is set (reordering may legitimately repeat a page).
    """
    if n_pages < 1:
        raise PageRangeError("The document has no pages.")
    if spec is None or spec.strip().lower() in ("", "all", "*"):
        return list(range(1, n_pages + 1))

    pages: list[int] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            start_s, _, end_s = part.partition("-")
            if not start_s.strip() and not end_s.strip():
                raise PageRangeError("A range needs a start or end page. Use 'all' for every page.")
            start = _page_number(start_s, n_pages) if start_s.strip() else 1
            end = _page_number(end_s, n_pages) if end_s.strip() else n_pages
            step = 1 if end >= start else -1
            pages.extend(range(start, end + step, step))
        else:
            pages.append(_page_number(part, n_pages))

    if not pages:
        raise PageRangeError(f"No pages selected by {spec!r}.")
    if allow_duplicates:
        return pages
    seen: set[int] = set()
    unique: list[int] = []
    for p in pages:
        if p not in seen:
            seen.add(p)
            unique.append(p)
    return unique


def format_pages(pages: list[int]) -> str:
    """Compact, filename-friendly rendering: [1, 2, 3, 5] -> "1-3,5"."""
    if not pages:
        return ""
    parts: list[str] = []
    start = prev = pages[0]
    for p in pages[1:]:
        if p == prev + 1:
            prev = p
            continue
        parts.append(str(start) if start == prev else f"{start}-{prev}")
        start = prev = p
    parts.append(str(start) if start == prev else f"{start}-{prev}")
    return ",".join(parts)
