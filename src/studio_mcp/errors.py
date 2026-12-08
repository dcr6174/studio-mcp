"""The one exception type the tools raise on purpose.

Everything a caller can get wrong - a path outside the allowed roots, a page
range that does not exist, an oversized file - raises ``StudioError``. The MCP
layer turns it into a tool error the model can read; anything else is a bug.
"""

from __future__ import annotations


class StudioError(ValueError):
    """An anticipated, user-facing failure with a readable message."""


class PathNotAllowedError(StudioError):
    """A path resolved outside every allowed root (traversal, symlink, absolute path)."""


class PageRangeError(StudioError):
    """A page specification is malformed or points past the end of the document."""
