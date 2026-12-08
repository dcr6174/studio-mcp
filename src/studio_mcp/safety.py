"""The sandbox: every path a tool touches goes through here.

A model holding filesystem tools should not be trusted with the filesystem.
The rules, in order:

1. Paths are resolved with symlinks followed (``Path.resolve``) *before* the
   containment check, so ``../../etc/passwd`` and a symlink pointing out of a
   root are both caught. Relative paths are taken relative to the first root.
2. The resolved path must sit inside at least one allowed root.
3. Inputs are never overwritten. Outputs that already exist get a numeric
   suffix (``report-merged-2.pdf``) unless ``overwrite=True`` *and* the
   existing file was written by this server process.
4. Inputs larger than ``max_file_bytes`` are refused before they are parsed.
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from .errors import PathNotAllowedError, StudioError

DEFAULT_MAX_FILE_MB = 100


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


@dataclass
class Sandbox:
    """Confines reads and writes to a set of allowed root directories."""

    roots: list[Path]
    max_file_bytes: int = DEFAULT_MAX_FILE_MB * 1024 * 1024
    created: set[Path] = field(default_factory=set)

    @classmethod
    def from_paths(
        cls, roots: Iterable[str | os.PathLike[str]], max_file_mb: float = DEFAULT_MAX_FILE_MB
    ) -> Sandbox:
        resolved: list[Path] = []
        for raw in roots:
            root = Path(raw).expanduser().resolve()
            if not root.is_dir():
                raise StudioError(f"Allowed root is not an existing directory: {raw}")
            if root not in resolved:
                resolved.append(root)
        if not resolved:
            raise StudioError("At least one allowed root directory is required (--root or STUDIO_MCP_ROOTS).")
        return cls(roots=resolved, max_file_bytes=int(max_file_mb * 1024 * 1024))

    # -- resolution -------------------------------------------------------

    def resolve(self, path: str | os.PathLike[str]) -> Path:
        """Resolve ``path`` (following symlinks) and require it to be inside a root."""
        raw = os.fspath(path)
        if not raw or "\x00" in raw:
            raise PathNotAllowedError("Empty or invalid path.")
        candidate = Path(raw).expanduser()
        if not candidate.is_absolute():
            candidate = self.roots[0] / candidate
        resolved = candidate.resolve()
        if not any(_is_within(resolved, root) for root in self.roots):
            raise PathNotAllowedError(f"Path is outside the allowed roots: {raw}")
        return resolved

    def display(self, path: Path) -> str:
        """Render a resolved path relative to its root when that is unambiguous."""
        for root in self.roots:
            if _is_within(path, root):
                rel = path.relative_to(root).as_posix()
                return rel if len(self.roots) == 1 else f"{root.name}/{rel}"
        return str(path)

    def read_file(self, path: str | os.PathLike[str], suffixes: Sequence[str] | None = (".pdf",)) -> Path:
        """Resolve an input file: inside a root, exists, right type, under the size limit."""
        resolved = self.resolve(path)
        if not resolved.is_file():
            raise StudioError(f"File not found: {path}")
        if suffixes and resolved.suffix.lower() not in suffixes:
            raise StudioError(f"Expected a {'/'.join(suffixes)} file, got: {path}")
        size = resolved.stat().st_size
        if size > self.max_file_bytes:
            raise StudioError(
                f"File is {size / 1_048_576:.1f} MB, over the "
                f"{self.max_file_bytes / 1_048_576:.0f} MB limit: {path}"
            )
        return resolved

    def read_dir(self, path: str | os.PathLike[str]) -> Path:
        resolved = self.resolve(path)
        if not resolved.is_dir():
            raise StudioError(f"Directory not found: {path}")
        return resolved

    # -- outputs ----------------------------------------------------------

    def output_path(
        self,
        requested: str | os.PathLike[str] | None,
        *,
        default_from: Path,
        suffix: str,
        inputs: Iterable[Path] = (),
        overwrite: bool = False,
    ) -> Path:
        """Pick a safe output path.

        ``requested`` may be ``None`` (derive ``<input-stem><suffix>.pdf`` next to
        ``default_from``), a directory (derive the name inside it), or a file path.
        """
        if requested is None or os.fspath(requested) == "":
            target = default_from.with_name(f"{default_from.stem}{suffix}.pdf")
        else:
            target = self.resolve(requested)
            if target.is_dir():
                target = target / f"{default_from.stem}{suffix}.pdf"
        if target.suffix.lower() != ".pdf":
            target = target.with_name(target.name + ".pdf")
        target = self.resolve(target)  # re-check after any renaming
        if not target.parent.is_dir():
            raise StudioError(f"Output directory does not exist: {self.display(target.parent)}")

        input_set = {p.resolve() for p in inputs}
        if target in input_set:
            if overwrite:
                raise StudioError("Refusing to overwrite an input file; choose a different output name.")
            return self._unique(target)
        if target.exists():
            if overwrite:
                if target in self.created:
                    return target
                raise StudioError(
                    f"Refusing to overwrite {self.display(target)}: overwrite=true only applies to files "
                    "this server created."
                )
            return self._unique(target)
        return target

    def output_dir(self, requested: str | os.PathLike[str] | None, *, default_from: Path) -> Path:
        """Resolve (and create, inside a root) a directory for multi-file outputs."""
        if requested is None or os.fspath(requested) == "":
            target = default_from.with_name(f"{default_from.stem}-split")
        else:
            target = self.resolve(requested)
        target = self.resolve(target)
        if target.exists() and not target.is_dir():
            raise StudioError(f"Output path exists and is not a directory: {self.display(target)}")
        target.mkdir(parents=True, exist_ok=True)
        # mkdir could in theory follow a racing symlink; re-check the real location.
        return self.resolve(target)

    def mark_created(self, path: Path) -> None:
        self.created.add(path.resolve())

    @staticmethod
    def _unique(target: Path) -> Path:
        n = 2
        while True:
            candidate = target.with_name(f"{target.stem}-{n}{target.suffix}")
            if not candidate.exists():
                return candidate
            n += 1
