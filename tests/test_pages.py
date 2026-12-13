import pytest

from studio_mcp.errors import PageRangeError
from studio_mcp.pages import format_pages, parse_pages


@pytest.mark.parametrize(
    "spec, expected",
    [
        ("all", [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]),
        ("", [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]),
        (None, [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]),
        ("5", [5]),
        ("1-3,5", [1, 2, 3, 5]),
        (" 1 - 3 , 5 ", [1, 2, 3, 5]),
        ("8-", [8, 9, 10]),
        ("-3", [1, 2, 3]),
        ("last", [10]),
        ("9-last", [9, 10]),
        ("3,1,2", [3, 1, 2]),
        ("5-3", [5, 4, 3]),
        ("1-3,2-4", [1, 2, 3, 4]),
    ],
)
def test_parse_pages_valid(spec, expected):
    assert parse_pages(spec, 10) == expected


@pytest.mark.parametrize("spec", ["0", "11", "1-11", "abc", "1-x", ",", "2.5"])
def test_parse_pages_invalid(spec):
    with pytest.raises(PageRangeError):
        parse_pages(spec, 10)


def test_parse_pages_duplicates_kept_when_allowed():
    assert parse_pages("1,1,2", 3, allow_duplicates=True) == [1, 1, 2]
    assert parse_pages("1,1,2", 3) == [1, 2]


def test_reverse_whole_document():
    assert parse_pages("last-1", 4, allow_duplicates=True) == [4, 3, 2, 1]


def test_empty_document_rejected():
    with pytest.raises(PageRangeError):
        parse_pages("all", 0)


def test_error_message_names_page_count():
    with pytest.raises(PageRangeError, match="12 pages"):
        parse_pages("40", 12)


@pytest.mark.parametrize(
    "pages, expected",
    [([1, 2, 3, 5], "1-3,5"), ([7], "7"), ([], ""), ([3, 2, 1], "3,2,1"), ([1, 2, 4, 5], "1-2,4-5")],
)
def test_format_pages(pages, expected):
    assert format_pages(pages) == expected


@pytest.mark.parametrize("spec", ["-", " - ", "²", "1, -"])
def test_invalid_page_selectors_are_reported_as_page_errors(spec):
    with pytest.raises(PageRangeError):
        parse_pages(spec, 3)
