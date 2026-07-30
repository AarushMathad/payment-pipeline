"""Cursor entrypoint for the payment-pipeline MCP server."""

# Ensure project root imports work even if Cursor ignores cwd/PYTHONPATH.
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from app.mcp_server import mcp  # noqa: E402

if __name__ == "__main__":
    # Fail loud if tools didn't register (helps debug Cursor showing 1 tool)
    import asyncio

    tools = asyncio.run(mcp.list_tools())
    names = [t.name for t in tools]
    print(f"[payment-pipeline-mcp] registered tools ({len(names)}): {names}", file=sys.stderr)
    if len(names) < 6:
        raise SystemExit(f"expected >=6 tools, got {names}")

    mcp.run()
