"""Drive studio-mcp over stdio exactly as Claude Desktop would, and print what comes back.

python examples/stdio_client.py ~/Documents some.pdf "search words"
"""

from __future__ import annotations

import asyncio
import json
import sys

from mcp import Client, StdioServerParameters


async def main(root: str, pdf: str, query: str) -> None:
    params = StdioServerParameters(command="studio-mcp", args=["--root", root])
    async with Client(params) as client:
        tools = (await client.list_tools()).tools
        print(f"{len(tools)} tools:", ", ".join(t.name for t in tools))

        info = await client.call_tool("pdf_info", {"path": pdf})
        print("\npdf_info ->", info.content[0].text)

        indexed = await client.call_tool("index_folder", {"path": "."})
        print("\nindex_folder ->", json.dumps(indexed.structured_content))

        hits = await client.call_tool("search_documents", {"query": query, "top_k": 3})
        print("\nsearch_documents ->", json.dumps(hits.structured_content, indent=2))


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    asyncio.run(main(*sys.argv[1:]))
