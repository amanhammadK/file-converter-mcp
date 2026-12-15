"""Allow running the package via `python -m fileconv_mcp`."""

from __future__ import annotations

from fileconv_mcp.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
