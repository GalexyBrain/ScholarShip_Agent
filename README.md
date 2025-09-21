# Scholarship Extraction Agent (Python + LangChain)

## Runtime

- **Python 3.11** (exact)
- **LangChain 0.2.17**, **langchain-community 0.2.17**
- **langchain-google-genai 2.1.10** (Gemini)
- **tavily-python 0.7.12**

Documentation references:
- LangChain (0.2, agents/structured output): https://api.python.langchain.com/ (0.2.17) ¹
- Gemini via `langchain-google-genai` and `GOOGLE_API_KEY`: ² ³
- Tavily Python SDK (search/extract/crawl): ⁴

(¹) :contentReference[oaicite:8]{index=8}  
(²–³) :contentReference[oaicite:9]{index=9}  
(⁴) :contentReference[oaicite:10]{index=10}

## Setup

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# set environment
cp .env.example .env
```
## Sample env
```env
GOOGLE_API_KEY=
TAVILY_API_KEY=
# Optional MCP gateway (Streamable HTTP) – if you have one
MCP_SERVER_URL=http://127.0.0.1:8811
MCP_INCLUDE_TOOLS=fetch_content,search,tavily-extract,tavily-crawl
```
