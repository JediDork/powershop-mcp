"""Submit the email code over local MCP from the running container."""
import asyncio
import getpass
import os
import sys

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


async def main():
    if not sys.stdin.isatty():
        raise SystemExit("Use an interactive terminal.")
    headers = {"Authorization": "Bearer " + os.environ["MCP_TOKEN"]}
    async with httpx.AsyncClient(headers=headers, trust_env=False, timeout=90) as http:
        async with streamable_http_client("http://127.0.0.1:8000/mcp", http_client=http) as (r,w,_):
            async with ClientSession(r,w) as session:
                await session.initialize()
                result = await session.call_tool("complete_login", {"code": getpass.getpass("Email code: ")})
                status = (result.structuredContent or {}).get("status")
    if status not in ("already_configured", "session_saved"):
        raise SystemExit("Verification failed. Check the server logs.")
    print(status)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception:
        sys.exit("MCP connection failed. Check the server and MCP_TOKEN.")
