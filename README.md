# AI Outreach & Research Workflow (Human-in-the-Loop)

A lightweight, 100% free-tier workflow that enriches B2B target companies, gathers live signals (website + disambiguated Google News RSS), synthesizes research briefs and fit scores, and gates all outreach behind an interactive human review step before anything is marked ready.

## 1. Tools & Tech Stack Used (All Free)
- **Runtime & Orchestration:** Python 3.12 (Scripted pipeline; avoids heavy n8n hosting overhead while enforcing strict typing and error isolation).
- **Public Intelligence Ingestion:** `httpx` (HTTP/2 with timeouts), `beautifulsoup4` (HTML heuristic parsing), and `xml.etree.ElementTree` (Google News RSS parser with entity disambiguation).
- **LLM Layer:** Google Gemini API Free Tier (`gemini-2.0-flash` / `gemini-1.5-flash`), with optional Groq / Ollama support and an integrated deterministic offline engine for zero-crash execution without API keys.
- **Data Validation:** `pydantic` v2 (Strict schema enforcement, bounded scores `0-100`, LinkedIn character ceiling `<= 300`).
- **Human Review Gateway:** `FastAPI` + `uvicorn` serving a responsive, solid dark-theme web interface (`#0f1115` charcoal/slate palette, no neon).

## 2. Quickstart (Run in 3 Commands)
```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Run the research & AI drafting pipeline
python src/pipeline.py

# 3. Launch the Human Review Gateway UI
python src/server.py
```
Open **`http://localhost:8000`** in your browser. Review the research, edit copy or approve as-is, and inspect the final reviewed export at **`output/reviewed_export.json`**. Nothing is ever sent automatically.

## 3. Workflow Architecture
```
[targets.json] -> [IntelligenceFetcher] -> [OutreachGenerator] -> [output/drafts.json] -> [FastAPI Dark UI] -> [output/reviewed_export.json]
                        |                         |                                            |
                - Scrapes website         - Injects config.json                         [Approve / Edit / Reject]
                - Disambiguated News RSS  - Enforces Pydantic schema                    (Human safety gate)
```
- **Single Source of Truth:** All seller details, ICP, tone guidelines, and scoring weights live in `config.json`—never hard-coded across multiple prompts.
- **Declarative Spec:** `workflow.json` defines the declarative stage contract, retry policies, and review gate rules.
