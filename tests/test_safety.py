"""The sandbox is the security boundary; these tests are the contract."""

import os
from pathlib import Path

import pytest

from studio_mcp.cli import parse_roots
from studio_mcp.errors import PathNotAllowedError, StudioError
from studio_mcp.safety import Sandbox


def test_relative_path_resolves_inside_first_root(sandbox, three_page):
    assert sandbox.resolve("report.pdf") == three_page


def test_dotdot_traversal_rejected(sandbox, outside):
    (outside / "secret.pdf").write_bytes(b"%PDF-1.4")
    with pytest.raises(PathNotAllowedError):
        sandbox.resolve("../outside/secret.pdf")
    with pytest.raises(PathNotAllowedError):
        sandbox.resolve("sub/../../outside/secret.pdf")


def test_absolute_path_outside_root_rejected(sandbox):
    with pytest.raises(PathNotAllowedError):
        sandbox.resolve("/etc/passwd")


def test_sibling_with_shared_prefix_rejected(tmp_path, sandbox, root):
    # /tmp/x/root-evil must not pass a naive startswith("/tmp/x/root") check
    evil = tmp_path / (root.name + "-evil")
    evil.mkdir()
    with pytest.raises(PathNotAllowedError):
        sandbox.resolve(evil / "a.pdf")


def test_symlinked_file_escaping_root_rejected(sandbox, root, outside):
    target = outside / "secret.pdf"
    target.write_bytes(b"%PDF-1.4")
    (root / "innocent.pdf").symlink_to(target)
    with pytest.raises(PathNotAllowedError):
        sandbox.read_file("innocent.pdf")


def test_symlinked_directory_escaping_root_rejected(sandbox, root, outside):
    (outside / "secret.pdf").write_bytes(b"%PDF-1.4")
    (root / "linkdir").symlink_to(outside, target_is_directory=True)
    with pytest.raises(PathNotAllowedError):
        sandbox.read_file("linkdir/secret.pdf")


def test_symlink_inside_root_allowed(sandbox, root, three_page):
    (root / "alias.pdf").symlink_to(three_page)
    assert sandbox.read_file("alias.pdf") == three_page


def test_output_via_symlinked_dir_rejected(sandbox, root, outside, three_page):
    (root / "out").symlink_to(outside, target_is_directory=True)
    with pytest.raises(PathNotAllowedError):
        sandbox.output_path("out/x.pdf", default_from=three_page, suffix="-x")


def test_null_byte_and_empty_rejected(sandbox):
    for bad in ["", "a\x00.pdf"]:
        with pytest.raises(PathNotAllowedError):
            sandbox.resolve(bad)


def test_multiple_roots(tmp_path, root):
    second = tmp_path / "second"
    second.mkdir()
    sb = Sandbox.from_paths([root, second])
    assert sb.resolve(second / "a.pdf") == (second / "a.pdf").resolve()
    assert sb.display((second / "a.pdf").resolve()) == "second/a.pdf"


def test_size_limit(root):
    sb = Sandbox.from_paths([root], max_file_mb=0.001)
    (root / "big.pdf").write_bytes(b"0" * 5000)
    with pytest.raises(StudioError, match="limit"):
        sb.read_file("big.pdf")


def test_wrong_suffix_and_missing_file(sandbox, root):
    (root / "x.txt").write_text("hi")
    with pytest.raises(StudioError, match="Expected"):
        sandbox.read_file("x.txt")
    with pytest.raises(StudioError, match="not found"):
        sandbox.read_file("nope.pdf")


def test_root_must_exist(tmp_path):
    with pytest.raises(StudioError):
        Sandbox.from_paths([tmp_path / "missing"])
    with pytest.raises(StudioError):
        Sandbox.from_paths([])


def test_default_output_name_and_never_clobber(sandbox, root, three_page):
    first = sandbox.output_path(None, default_from=three_page, suffix="-merged", inputs=[three_page])
    assert first == root / "report-merged.pdf"
    first.write_bytes(b"existing")
    second = sandbox.output_path(None, default_from=three_page, suffix="-merged", inputs=[three_page])
    assert second == root / "report-merged-2.pdf"


def test_output_equal_to_input_is_renamed_or_refused(sandbox, root, three_page):
    renamed = sandbox.output_path("report.pdf", default_from=three_page, suffix="-x", inputs=[three_page])
    assert renamed != three_page
    with pytest.raises(StudioError, match="input"):
        sandbox.output_path(
            "report.pdf", default_from=three_page, suffix="-x", inputs=[three_page], overwrite=True
        )


def test_overwrite_only_for_server_created_files(sandbox, root, three_page):
    user_file = root / "mine.pdf"
    user_file.write_bytes(b"user data")
    with pytest.raises(StudioError, match="only applies"):
        sandbox.output_path("mine.pdf", default_from=three_page, suffix="", overwrite=True)
    made = root / "made.pdf"
    made.write_bytes(b"server data")
    sandbox.mark_created(made)
    assert sandbox.output_path("made.pdf", default_from=three_page, suffix="", overwrite=True) == made


def test_output_into_directory_and_missing_parent(sandbox, root, three_page):
    (root / "out").mkdir()
    assert (
        sandbox.output_path("out", default_from=three_page, suffix="-rot") == root / "out" / "report-rot.pdf"
    )
    with pytest.raises(StudioError, match="does not exist"):
        sandbox.output_path("nodir/x.pdf", default_from=three_page, suffix="")


def test_parse_roots_cli_beats_env(tmp_path):
    env = os.pathsep.join([str(tmp_path / "a"), str(tmp_path / "b")])
    assert parse_roots(None, env) == [tmp_path / "a", tmp_path / "b"]
    assert parse_roots(["~/docs"], env) == [Path("~/docs").expanduser()]
    assert parse_roots(None, None) == []
