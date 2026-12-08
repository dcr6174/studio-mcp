# Changelog

All notable changes to this project are documented here. Format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [0.1.0] - 2026-12-08

### Added
- MCP server (`studio-mcp` console script) on the official MCP Python SDK's
  `MCPServer`, over stdio by default or streamable HTTP with `--http`.
- Sandbox: reads and writes confined to `--root` / `STUDIO_MCP_ROOTS`
  directories, with real-path resolution so `..` traversal and symlink
  escapes are rejected; inputs are never overwritten; `overwrite=true` only
  replaces files the server itself created; per-file size limit; `--read-only`
  hides every write tool.
- PDF tools: `pdf_info`, `pdf_extract_text`, `pdf_merge`, `pdf_split`,
  `pdf_extract_pages`, `pdf_rotate`, `pdf_reorder`, `pdf_set_metadata`,
  `pdf_remove_metadata`, and `pdf_add_watermark_text` (offered only when
  reportlab is installed).
- Document search: `index_folder`, `search_documents`, `list_indexed` - BM25
  over page-aware chunks of PDFs, `.txt` and `.md`, with file + page
  citations; optional JSON persistence via `--cache-dir`.
- `doc://` resources for indexed documents; `summarise-pdf` and
  `find-in-my-documents` prompts.
- 77 pytest tests (sandbox, page ranges, every PDF tool, BM25/chunking,
  in-process MCP client, real stdio subprocess), ruff + black + mypy, CI on
  Python 3.10 and 3.12.
