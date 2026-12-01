"""Human-in-the-Loop Review Server: FastAPI backend serving solid dark theme review UI and persisting decisions."""

import json
import os
import sys
from datetime import datetime
from typing import Dict, Any, Optional
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

# Ensure parent directory is in Python path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

DRAFTS_PATH = os.path.join("output", "drafts.json")
EXPORT_PATH = os.path.join("output", "reviewed_export.json")
STATIC_HTML_PATH = os.path.join("static", "index.html")
ENV_PATH = ".env"

# Load .env if present
if os.path.exists(ENV_PATH):
    with open(ENV_PATH, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

app = FastAPI(title="RelayOps Human Review Gateway", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ReviewPayload(BaseModel):
    action: str  # "approve", "edit", "reject"
    edited_linkedin_note: Optional[str] = None
    edited_subject: Optional[str] = None
    edited_body: Optional[str] = None
    notes: Optional[str] = None


class ApiKeyPayload(BaseModel):
    api_key: str


def _load_drafts():
    if not os.path.exists(DRAFTS_PATH):
        return []
    with open(DRAFTS_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def _save_drafts(drafts):
    os.makedirs(os.path.dirname(DRAFTS_PATH), exist_ok=True)
    with open(DRAFTS_PATH, "w", encoding="utf-8") as f:
        json.dump(drafts, f, indent=2)


def _sync_reviewed_export():
    """Generates the official reviewed_export.json artifact containing all reviewed companies."""
    drafts = _load_drafts()
    export_items = []

    for item in drafts:
        status = item.get("status", "pending_review")
        if status in ["approved", "edited", "rejected"]:
            d = item["draft"]
            is_ready = status in ["approved", "edited"]
            
            final_record = {
                "id": item["id"],
                "company_name": item["company_name"],
                "website": item["website"],
                "category": item.get("category"),
                "review_decision": {
                    "status": status,
                    "ready_to_send": is_ready,
                    "reviewed_at": item.get("reviewed_at", datetime.now().isoformat()),
                    "reviewer_notes": item.get("reviewer_notes", "Reviewed via Human Gate UI")
                },
                "final_outreach_assets": {
                    "research_brief": [
                        d["research_brief"]["line_1_overview"],
                        d["research_brief"]["line_2_pain_point"],
                        d["research_brief"]["line_3_buying_trigger"],
                    ],
                    "fit_score": d["fit_score"]["score"],
                    "fit_score_reason": d["fit_score"]["one_line_reason"],
                    "linkedin_note": item.get("edited_linkedin_note", d["linkedin_note"]),
                    "email_subject": item.get("edited_subject", d["email_draft"]["subject"]),
                    "email_body": item.get("edited_body", d["email_draft"]["body"]),
                },
                "grounding_evidence": item.get("evidence", {}),
            }
            export_items.append(final_record)

    os.makedirs(os.path.dirname(EXPORT_PATH), exist_ok=True)
    with open(EXPORT_PATH, "w", encoding="utf-8") as f:
        json.dump(export_items, f, indent=2)

    return export_items


@app.get("/", response_class=HTMLResponse)
def get_review_dashboard():
    """Serves the standalone solid dark theme review UI."""
    if not os.path.exists(STATIC_HTML_PATH):
        raise HTTPException(status_code=404, detail="index.html not found")
    with open(STATIC_HTML_PATH, "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read())


@app.get("/api/drafts")
def list_drafts():
    """Returns all current company drafts and their review statuses."""
    return JSONResponse(content=_load_drafts())


@app.post("/api/review/{item_id}")
def update_review(item_id: str, payload: ReviewPayload):
    """Processes an Approve, Edit, or Reject decision for a specific company."""
    action = payload.action.lower()
    if action not in ["approve", "edit", "reject"]:
        raise HTTPException(status_code=400, detail="Invalid action. Must be approve, edit, or reject.")

    drafts = _load_drafts()
    target_item = None
    for item in drafts:
        if item["id"] == item_id:
            target_item = item
            break

    if not target_item:
        raise HTTPException(status_code=404, detail=f"Draft with id '{item_id}' not found.")

    target_item["status"] = "edited" if action == "edit" else ("approved" if action == "approve" else "rejected")
    target_item["reviewed_at"] = datetime.now().isoformat()
    target_item["reviewer_notes"] = payload.notes or f"Marked as {action} by human reviewer"

    if payload.edited_linkedin_note is not None:
        target_item["edited_linkedin_note"] = payload.edited_linkedin_note.strip()
    if payload.edited_subject is not None:
        target_item["edited_subject"] = payload.edited_subject.strip()
    if payload.edited_body is not None:
        target_item["edited_body"] = payload.edited_body.strip()

    _save_drafts(drafts)
    exported = _sync_reviewed_export()

    return {
        "status": "success",
        "item_id": item_id,
        "new_status": target_item["status"],
        "total_reviewed": len(exported),
    }


@app.get("/api/config/key")
def get_api_key_status():
    """Returns whether Gemini API key is configured and a masked preview."""
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key:
        return {"has_key": False, "masked_key": ""}
    masked = key[:6] + "..." + key[-4:] if len(key) > 10 else "***"
    return {"has_key": True, "masked_key": masked}


@app.post("/api/config/key")
def save_api_key(payload: ApiKeyPayload):
    """Saves the Gemini API key to .env and updates the active environment."""
    raw_key = payload.api_key.strip()
    if not raw_key:
        raise HTTPException(status_code=400, detail="API key cannot be empty.")

    # Update in-memory environment
    os.environ["GEMINI_API_KEY"] = raw_key

    # Persist to .env file
    env_lines = []
    found = False
    if os.path.exists(ENV_PATH):
        with open(ENV_PATH, "r", encoding="utf-8") as f:
            for line in f:
                if line.strip().startswith("GEMINI_API_KEY="):
                    env_lines.append(f"GEMINI_API_KEY={raw_key}\n")
                    found = True
                else:
                    env_lines.append(line)
    if not found:
        env_lines.append(f"GEMINI_API_KEY={raw_key}\n")

    with open(ENV_PATH, "w", encoding="utf-8") as f:
        f.writelines(env_lines)

    masked = raw_key[:6] + "..." + raw_key[-4:] if len(raw_key) > 10 else "***"
    return {
        "status": "success",
        "message": "Gemini API key saved successfully.",
        "masked_key": masked
    }


@app.post("/api/pipeline/run")
def trigger_pipeline_run():
    """Triggers a pipeline run to re-enrich and re-draft target companies."""
    from src.pipeline import run_pipeline
    try:
        drafts_file = run_pipeline()
        return {"status": "success", "message": "Pipeline completed successfully.", "output": drafts_file}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Pipeline run failed: {str(e)}")


@app.get("/api/export")
def get_export():
    """Returns the export JSON artifact."""
    if not os.path.exists(EXPORT_PATH):
        _sync_reviewed_export()
    with open(EXPORT_PATH, "r", encoding="utf-8") as f:
        return JSONResponse(content=json.load(f))


if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("PORT", 8000))
    print("\n" + "=" * 60)
    print(" [HUMAN REVIEW GATEWAY] Starting review server...")
    print(f" Solid Dark Theme UI: http://localhost:{port}")
    print(" Press Ctrl+C to terminate.")
    print("=" * 60 + "\n")
    uvicorn.run("src.server:app", host="0.0.0.0", port=port, reload=False)
