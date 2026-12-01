# 3-Minute Loom Walkthrough Guide & Script

**Target Duration:** 2 minutes 45 seconds (Under the 3-minute ceiling)  
**Tools to Show on Screen:** Terminal / VS Code + Browser at `http://localhost:8000`

---

## Screen & Voiceover Timeline

### 0:00 – 0:35 | Context & Single-Source Architecture
- **Screen:** Show VS Code with `config.json` and `workflow.json`.
- **What to Say:**  
  > *"Hi everyone! In this walkthrough, I’m showing our automated B2B research and outreach workflow built for our fictional automation agency, **RelayOps Studio**.  
  > Instead of hard-coding prompts or using heavy GUI tools, we use a single declarative configuration file—`config.json`—as the single source of truth for our agency offer, ideal client criteria, tone rules, and our 100-point scoring rubric. Everything dynamically flows from here into our pipeline."*

---

### 0:35 – 1:15 | Resilient Ingestion & Live Disambiguation
- **Screen:** Show terminal and run `python src/pipeline.py`.
- **What to Say:**  
  > *"Let’s run the pipeline. We pass a list of target companies covering three real-world profiles: **Shopify** (a large enterprise), **Cal.com** (a fast-growing mid-market devtool), and **Mercury**—which has a generic name that typically confuses RSS feeds.  
  > Notice what happened in the terminal: our fetcher extracted the website metadata, then constructed a 2-layer disambiguated Google News query: `'Mercury' ('mercury.com' OR banking OR startup)`. It pulled NerdWallet's startup banking headlines, completely filtering out articles about the planet Mercury, NASA, or marine engines.  
  > In addition, every company is isolated in its own error boundary. If a website times out or returns a 403, the pipeline logs a warning and keeps running without crashing."*

---

### 1:15 – 2:20 | The Human Review Gateway (Solid Dark UI)
- **Screen:** Switch to browser at `http://localhost:8000` (FastAPI review dashboard).
- **What to Say:**  
  > *"Now for the most important step: the human-in-the-loop review. Nothing is ever sent automatically.  
  > We built a clean, solid dark-theme review gateway using neutral slate and charcoal tones—no distracting neons or shiny colors.  
  > Here’s **Shopify**: we see the 3-line brief, their fit score of 81 (penalized slightly on accessibility due to enterprise size), and the exact news citations. I’ll click **'Approve As-Is'**.  
  > Next is **Cal.com**: scored 90/100 because of its high accessibility and workflow focus. On the right, I can edit the LinkedIn note and email body directly—notice the live character counter keeping us strictly under 300 characters. I’ll make a quick tweak to mention Peer directly and click **'Save Edits & Approve'**.  
  > Finally, on **Mercury**, I can either approve or hit **'Reject'**, which logs a rejection notice and guarantees it won't be queued for sending. When I click **'View Exported JSON'**, you can see our clean `reviewed_export.json` artifact containing only verified, human-approved records."*

---

### 2:20 – 2:55 | What I Would Improve With More Time
- **Screen:** Briefly show `workflow.json` or slide back to terminal.
- **What to Say:**  
  > *"If I had more time to expand this into a production service, three key improvements I'd make are:  
  > 1. **Multi-Page & JS Crawling:** Add a headless Playwright fallback to scrape dynamic single-page apps (SPAs) and ingest `/careers` or `/pricing` pages for deeper hiring and budget signals.  
  > 2. **Persistent State & Deduplication:** Move the local JSON storage into a self-hosted PostgreSQL or SQLite database with deduplication so we don’t re-research the same domain within 30 days.  
  > 3. **Draft-Stage CRM Webhooks:** Once a human hits 'Approve', push the finalized copy directly as a draft email into HubSpot or Gmail Drafts via API, ready for 1-click dispatch.  
  > Thanks for watching!"*

---

## Video Recording Checklist
- [ ] Terminal open at project directory `ai-outreach-workflow`
- [ ] Browser window open at `http://localhost:8000` with solid dark theme loaded
- [ ] Both `python src/pipeline.py` and `python src/server.py` verified working
- [ ] Keep pacing brisk to land comfortably under 3 minutes
