from __future__ import annotations
import os
import httpx
from typing import Any, Dict, List, Optional
from .config import SETTINGS

class MCPClient:
    """
    Minimal client for an MCP server exposing Streamable HTTP tools.
    You can no-op this if you don’t have an MCP gateway; the main flow won't break.
    """
    def __init__(self, base_url: Optional[str] = None, include_tools: Optional[List[str]] = None, timeout: float = 30.0):
        self.base_url = base_url or SETTINGS.mcp_server_url
        self.include_tools = include_tools or (SETTINGS.mcp_include_tools.split(",") if SETTINGS.mcp_include_tools else [])
        self.timeout = timeout

    def enabled(self) -> bool:
        return bool(self.base_url)

    def call_tool(self, name: str, **payload: Any) -> Dict[str, Any]:
        if not self.enabled():
            raise RuntimeError("MCP not configured.")
        url = f"{self.base_url.rstrip('/')}/tools/{name}"
        with httpx.Client(timeout=self.timeout, follow_redirects=True) as client:
            r = client.post(url, json=payload)
            r.raise_for_status()
            return r.json()

    # Convenience wrappers (if your gateway names match)
    def fetch_content(self, url: str) -> Dict[str, Any]:
        return self.call_tool("fetch_content", url=url)

    def tavily_extract(self, url: str) -> Dict[str, Any]:
        return self.call_tool("tavily-extract", url=url)

    def tavily_crawl(self, url: str, depth: int = 1) -> Dict[str, Any]:
        return self.call_tool("tavily-crawl", url=url, depth=depth)
