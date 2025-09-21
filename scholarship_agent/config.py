from __future__ import annotations
import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv

# Load .env as early as possible, using project root as default
ROOT = Path(__file__).resolve().parents[1]
load_dotenv(dotenv_path=ROOT / ".env", override=False)

@dataclass(frozen=True)
class Settings:
    google_api_key: str = os.getenv("GOOGLE_API_KEY", "")
    tavily_api_key: str = os.getenv("TAVILY_API_KEY", "")
    mcp_server_url: str = os.getenv("MCP_SERVER_URL", "")
    mcp_include_tools: str = os.getenv("MCP_INCLUDE_TOOLS", "fetch_content,search,tavily-extract,tavily-crawl")
    # Model (pick a current Gemini chat model)
    gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    # Safety controls: tune as needed
    request_timeout_s: float = float(os.getenv("REQUEST_TIMEOUT_S", "30"))

SETTINGS = Settings()
