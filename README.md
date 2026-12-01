# RelayOps Studio — AI Outreach & Research Workflow

A lightweight, 100% free-tier workflow that enriches B2B target companies, gathers live signals (company website + disambiguated Google News RSS), synthesizes research briefs and fit scores, and gates all outreach behind an interactive human review step before anything is marked ready.

## Tools & Tech Stack (100% Free)
- **Runtime & Orchestration:** Python 3.11+ (`httpx`, `beautifulsoup4`, `xml.etree.ElementTree`, `pydantic` v2)
- **LLM Layer:** Google Gemini API Free Tier (`gemini-2.0-flash`), optional Groq/Ollama, plus an integrated deterministic offline engine so the app never crashes without a key
- **Human Review Gateway:** `FastAPI` + `uvicorn` serving a solid dark-theme web UI (`static/index.html`)

---

## Setup Guide

### 1. Clone the Repository
```bash
git clone https://github.com/Abdu11ahRasheed1/relayops.git
cd relayops
```

### 2. Create a Virtual Environment & Install Dependencies
```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS/Linux:
# source .venv/bin/activate

pip install -r requirements.txt
```

### 3. Configure Your Free Gemini API Key (Optional)
Get a free key from [Google AI Studio](https://aistudio.google.com/apikey), then either:
- **Option A (via UI):** Start the server and paste your key into the **AI Generation Engine** bar at the top—it saves automatically to `.env`.
- **Option B (via `.env`):** Create a `.env` file in the project root:
  ```env
  GEMINI_API_KEY=your_gemini_api_key_here
  ```
*(If no key is set, the built-in offline engine still runs without crashing.)*

### 4. Run the Pipeline & Review UI
```bash
# 1. Generate initial drafts from targets.json
python src/pipeline.py

# 2. Start the Human Review Gateway
python src/server.py
```
Open **`http://localhost:8000`** in your browser:
- **Add new companies** directly by entering any website URL in the **Add New Company Draft** bar.
- **Approve, Edit, or Reject** each draft—final approved records export to `output/reviewed_export.json`. Nothing is ever sent automatically.

---

## Configuration & Architecture
- **`config.json`**: Single source of truth for seller details, ICP, tone rules, and the 100-point scoring rubric.
- **`workflow.json`**: Declarative workflow definition (stages, retry policy, and human review gate).
- **`targets.json`**: Target company list (`company_name` + `website`).
