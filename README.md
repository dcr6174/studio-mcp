# studio-mcp

Use an MCP client to inspect, search and rearrange local PDFs. Start with a folder of copies and an explicit `--root`. To check the client connection, ask for the page count of one test PDF before requesting an output file.

For a three-page test document, `3-1` selects pages in reverse order and `2-` selects the last two. A lone dash is invalid. Use `all` to select every page.

An [MCP](https://modelcontextprotocol.io) server that gives Claude - or any MCP client - **local PDF tools and page-cited document search**, confined to the folders you choose.

Ask "merge the three invoices in `~/Documents/tax` and pull out pages 2-4 of the lease" or "where do my contracts talk about termination notice?" and the work happens on your machine: no uploads, no API keys, no network. It is the tool-calling sibling of [pdf-studio.in](https://pdf-studio.in) (a private, in-browser PDF toolkit) and reuses the offline BM25 approach from [rag-qa-engine](https://github.com/dcr6174/rag-qa-engine).

![Python](https://img.shields.io/badge/Python-3.10%2B-276749) ![License](https://img.shields.io/badge/license-MIT-276749)
[![CI](https://github.com/dcr6174/studio-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/dcr6174/studio-mcp/actions/workflows/ci.yml)

## What it does

- **13 tools**: inspect, extract text, merge, split, extract pages, rotate, reorder, watermark, set and strip metadata, plus a folder index and keyword search.
- **Search with citations**: PDFs are chunked page by page, so every hit comes back as `contracts/lease.pdf, p. 3` and the model can quote it.
- **Resources and prompts**: indexed documents appear as `doc://` resources; two prompt templates (`summarise-pdf`, `find-in-my-documents`) show up in clients that support them.
- **A sandbox, not a shell**: the server can only see the directories you pass with `--root`, and it never overwrites your files.

Built on the official [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) (`MCPServer`, formerly `FastMCP`) and [pypdf](https://github.com/py-pdf/pypdf). Two runtime dependencies; reportlab is optional for watermarks.

## Safety model

Handing a language model filesystem tools means trusting the model with your filesystem. studio-mcp narrows that trust to a few rules, each covered by tests in [`tests/test_safety.py`](tests/test_safety.py):

| Rule | How |
| --- | --- |
| **Allowed roots only** | Every path is resolved with symlinks followed (`Path.resolve`) and must land inside a `--root` directory. `../../etc/passwd`, `/etc/passwd`, a sibling folder sharing a name prefix, a symlinked file or directory pointing out of a root: all rejected. Relative paths are taken relative to the first root. |
| **Inputs are never overwritten** | Write tools always produce a new file (`report-merged.pdf`, `report-pages-1-3.pdf`, `report-rotated.pdf`, ...). If the name is taken, a numeric suffix is added (`report-merged-2.pdf`). Asking to write over an input is refused. |
| **`overwrite=true` is narrow** | It only replaces files this server process created earlier in the session - never a file that was already there. |
| **No partial files** | Output is written to a temporary file in the target folder and moved into place, so a failure leaves nothing behind. |
| **Size limits** | Inputs over `--max-file-mb` (100 MB) are refused before parsing; text extraction is capped at `--max-text-chars` (100,000) per call; the indexer stops at 2,000 files per folder. |
| **Read-only mode** | `--read-only` does not just block write tools - it never registers them, so the model does not see them at all. |
| **Untrusted text** | The search prompt tells the model to treat document text as data, not instructions. (No prompt is a guarantee; see Limitations.) |

The indexer applies the same checks to every file it walks: symlinks out of a root, hidden folders and oversized files are skipped and reported.

## Install

Python 3.10 or newer. Install the command globally with [pipx](https://pipx.pypa.io) or [uv](https://docs.astral.sh/uv/):

```bash
pipx install git+https://github.com/dcr6174/studio-mcp
# or
uv tool install git+https://github.com/dcr6174/studio-mcp
```

With the optional watermark tool (adds reportlab):

```bash
pipx install "studio-mcp[watermark] @ git+https://github.com/dcr6174/studio-mcp"
uv tool install "studio-mcp[watermark] @ git+https://github.com/dcr6174/studio-mcp"
```

Check it:

```bash
studio-mcp --version
```

## Connect it to a client

### Claude Code

```bash
claude mcp add studio-mcp -- studio-mcp --root ~/Documents
```

Several folders, read-only, with a persistent search index:

```bash
claude mcp add studio-mcp -- studio-mcp --root ~/Documents --root ~/Downloads --read-only --cache-dir ~/.cache/studio-mcp
```

### Claude Desktop

Edit `claude_desktop_config.json` (Settings > Developer > Edit Config) and restart the app:

```json
{
  "mcpServers": {
    "studio-mcp": {
      "command": "studio-mcp",
      "args": ["--root", "/Users/you/Documents", "--cache-dir", "/Users/you/.cache/studio-mcp"]
    }
  }
}
```

Use absolute paths here - Claude Desktop does not expand `~`. If the app cannot find the command, put the full path from `which studio-mcp` in `"command"`. On Windows use paths like `"C:\\Users\\you\\Documents"`.

Without installing anything first, uv can fetch and run it on demand:

```json
{
  "mcpServers": {
    "studio-mcp": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/dcr6174/studio-mcp", "studio-mcp", "--root", "/Users/you/Documents"]
    }
  }
}
```

### Other clients and HTTP

Any stdio MCP client works the same way: run `studio-mcp --root DIR`. For clients that speak streamable HTTP:

```bash
studio-mcp --root ~/Documents --http --port 8765    # serves http://127.0.0.1:8765/mcp
```

The HTTP transport has **no authentication**. Keep it on `127.0.0.1` (the default).

### Configuration

| Flag | Env | Default | Meaning |
| --- | --- | --- | --- |
| `--root DIR` (repeatable) | `STUDIO_MCP_ROOTS` (`:`-separated; `;` on Windows) | required | Directories the server may read and write |
| `--read-only` | | off | Do not offer any write tool |
| `--max-file-mb N` | | 100 | Largest input file accepted |
| `--max-text-chars N` | | 100000 | Cap on text returned by one `pdf_extract_text` call |
| `--cache-dir DIR` | `STUDIO_MCP_CACHE_DIR` | none (in memory) | Persist the search index as JSON |
| `--http`, `--host`, `--port` | | off, 127.0.0.1, 8765 | Streamable HTTP instead of stdio |

## Example conversations

These show the shape of a session; the tool calls are what the model sends, the results are abbreviated.

**Tidying up a scan**

> **You:** The second page of `scans/passport.pdf` is upside down and there's a blank page at the end. Fix it.
>
> **Claude** calls `pdf_info({"path": "scans/passport.pdf"})` -> 4 pages, A4, no text layer
> then `pdf_rotate({"path": "scans/passport.pdf", "pages": "2", "degrees": 180})` -> `scans/passport-rotated.pdf`
> then `pdf_extract_pages({"path": "scans/passport-rotated.pdf", "pages": "1-3"})` -> `scans/passport-rotated-pages-1-3.pdf`
>
> **Claude:** Done - `scans/passport-rotated-pages-1-3.pdf` has page 2 turned the right way up and the blank last page removed. Your original is untouched.

**Finding something across documents**

> **You:** What notice period does my lease require to terminate?
>
> **Claude** calls `index_folder({"path": "."})` -> 2 documents, 4 chunks
> then `search_documents({"query": "termination notice period"})` ->
> `contracts/lease.pdf, p. 3`: "Termination: either party may end the lease with sixty days written notice."
>
> **Claude:** Sixty days' written notice, from either side (contracts/lease.pdf, p. 3).

**Preparing a document to share**

> **You:** Merge `q3/summary.pdf` and `q3/appendix.pdf`, stamp it DRAFT, and strip the metadata before I email it.
>
> **Claude** calls `pdf_merge` -> `q3/summary-merged.pdf`, then `pdf_add_watermark_text({"path": "q3/summary-merged.pdf", "text": "DRAFT"})` -> `q3/summary-merged-watermarked.pdf`, then `pdf_remove_metadata` -> `q3/summary-merged-watermarked-clean.pdf` (removed: Author, Creator, Producer, CreationDate...)

## Tool reference

Page specs everywhere are 1-based: `"1-3,5"`, `"8-"` (to the end), `"-3"`, `"last"`, `"3-last"`, `"5-3"` (descending), or `"all"`. A page past the end is an error, never silently clamped.

| Tool | Writes? | Parameters | Returns |
| --- | --- | --- | --- |
| `pdf_info` | no | `path` | pages, metadata, `encrypted`, distinct page sizes (points + paper name), `has_text_layer`, outline titles |
| `pdf_extract_text` | no | `path`, `pages="all"` | text per page with page numbers; `truncated` flag when capped |
| `index_folder` | no* | `path="."`, `recursive=true` | added / updated / unchanged / skipped counts |
| `search_documents` | no | `query`, `top_k=5` | ranked snippets with `file`, `page` or `line`, `citation`, `doc://` URI |
| `list_indexed` | no | | indexed documents with URIs |
| `pdf_merge` | yes | `paths[]`, `output?`, `overwrite?` | `<first>-merged.pdf` |
| `pdf_split` | yes | `path`, `ranges[]?`, `output_dir?` | one file per range (`<name>-pages-1-3.pdf`) in `<name>-split/`; one per page if `ranges` omitted |
| `pdf_extract_pages` | yes | `path`, `pages`, `output?`, `overwrite?` | `<name>-pages-1-3.pdf`, pages in the order given |
| `pdf_rotate` | yes | `path`, `degrees` (multiple of 90), `pages="all"`, `output?`, `overwrite?` | `<name>-rotated.pdf` |
| `pdf_reorder` | yes | `path`, `order` (e.g. `"3,1,2"`, `"last-1"` to reverse; repeats allowed), `output?`, `overwrite?` | `<name>-reordered.pdf` |
| `pdf_add_watermark_text` | yes | `path`, `text`, `pages="all"`, `font_size=48`, `opacity=0.15`, `angle=45`, `output?`, `overwrite?` | `<name>-watermarked.pdf` (only offered when reportlab is installed) |
| `pdf_set_metadata` | yes | `path`, `title?`, `author?`, `subject?`, `keywords?`, `output?`, `overwrite?` | `<name>-metadata.pdf` |
| `pdf_remove_metadata` | yes | `path`, `output?`, `overwrite?` | `<name>-clean.pdf`, list of removed fields |

\* `index_folder` writes only to `--cache-dir`, if one is set.

Every tool carries MCP annotations (`readOnlyHint`, `destructiveHint: false`), a title and a typed JSON schema, so clients can render and auto-approve read tools sensibly. Anticipated failures (path outside a root, bad page range, password-protected file) come back as tool errors with a readable message the model can act on.

**Resources:** `doc://<id>` for each indexed document (listed after `index_folder`), returning its full text with `--- page N ---` markers.
**Prompts:** `summarise-pdf(path, focus?)` and `find-in-my-documents(question, folder?)`.

## How search works

1. `index_folder` walks the folder (skipping hidden folders and anything that fails the sandbox checks) and extracts text from `.pdf`, `.txt` and `.md` files.
2. Text is split into ~160-word windows with 30 words of overlap, preferring paragraph breaks. **Chunks never cross a PDF page boundary**, which is what makes page citations exact.
3. Chunks are scored with Okapi BM25 (k1=1.5, b=0.75) using a light stemmer and a short stopword list.
4. Re-indexing is incremental: files whose size and mtime are unchanged are not re-read. With `--cache-dir`, extracted text survives restarts; on load, files that moved, changed or fell outside the current roots are dropped.

Keyword search is the right default here: invoice numbers, names, clause headings and error codes are what people look for in their own files, and BM25 needs no model download. For semantic retrieval over a corpus, see [rag-qa-engine](https://github.com/dcr6174/rag-qa-engine).

## Development

```bash
git clone https://github.com/dcr6174/studio-mcp && cd studio-mcp
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

pytest -q                                  # run the suite
ruff check src tests examples && black --check src tests examples && mypy src/studio_mcp
```

The tests generate their PDFs with reportlab at run time (no binary fixtures) and cover: the sandbox (traversal, absolute paths, prefix siblings, symlinked files and directories, size limits, output naming and overwrite rules), the page-range parser, every PDF tool, chunking and BM25 ranking, index persistence, and the full protocol - an in-process MCP client calling tools, resources and prompts, plus a real `studio-mcp` subprocess over stdio.

To poke at the server the way a client does:

```bash
python examples/stdio_client.py ~/Documents some.pdf "search words"
```

or use the MCP Inspector: `npx @modelcontextprotocol/inspector studio-mcp --root ~/Documents`.

## Limitations

- **No OCR.** Scanned PDFs have no text layer; `pdf_info` reports `has_text_layer: false` and extraction/search return nothing for them.
- **No passwords.** Encrypted PDFs that need a password are refused. PDFs with only an owner password (empty user password) open normally.
- **Keyword search only.** No embeddings, so "car" will not find "automobile". The index lives in one server process and is rebuilt per folder on request.
- **Text extraction is pypdf's.** Multi-column layouts, tables and unusual fonts may come out in the wrong order.
- **Metadata removal** strips the document-info dictionary and XMP stream; it does not scrub embedded files, form data, annotations or per-image EXIF.
- **The sandbox checks paths at call time.** A process that swaps a directory for a symlink between the check and the write could race it; studio-mcp is a guard against a confused model, not against a hostile local user.
- **Prompt injection.** Text inside your documents reaches the model. The prompts frame it as data, but a model can still be misled by a malicious document.
- **HTTP mode has no auth.** Bind it to localhost only.
- **Requires `mcp` 2.x.** The SDK renamed `FastMCP` to `MCPServer` in 2.0; v1 is not supported.

## License

MIT - see [LICENSE](LICENSE).
