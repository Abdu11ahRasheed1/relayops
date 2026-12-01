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


class AddCompanyPayload(BaseModel):
    website: str
    company_name: Optional[str] = None
    category: Optional[str] = "target"


class ConnectAccountsPayload(BaseModel):
    gmail_user: Optional[str] = None
    gmail_app_password: Optional[str] = None
    linkedin_profile_url: Optional[str] = None


class SendGmailPayload(BaseModel):
    recipient_email: str
    subject: Optional[str] = None
    body: Optional[str] = None


def _update_env_vars(updates: Dict[str, str]):
    """Persists key/value pairs to .env and updates os.environ."""
    cleaned = {k: v.strip() for k, v in updates.items() if v is not None and v.strip() != ""}
    if not cleaned:
        return
    for k, v in cleaned.items():
        os.environ[k] = v

    existing_lines = []
    seen = set()
    if os.path.exists(ENV_PATH):
        with open(ENV_PATH, "r", encoding="utf-8") as f:
            for line in f:
                stripped = line.strip()
                matched_key = None
                for k in cleaned:
                    if stripped.startswith(f"{k}="):
                        matched_key = k
                        break
                if matched_key:
                    existing_lines.append(f"{matched_key}={cleaned[matched_key]}\n")
                    seen.add(matched_key)
                else:
                    existing_lines.append(line)

    for k, v in cleaned.items():
        if k not in seen:
            existing_lines.append(f"{k}={v}\n")

    with open(ENV_PATH, "w", encoding="utf-8") as f:
        f.writelines(existing_lines)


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

    _update_env_vars({"GEMINI_API_KEY": raw_key})

    masked = raw_key[:6] + "..." + raw_key[-4:] if len(raw_key) > 10 else "***"
    return {
        "status": "success",
        "message": "Gemini API key saved successfully.",
        "masked_key": masked
    }


@app.get("/api/config/integrations")
def get_integrations_status():
    """Returns connection status for Gmail SMTP and LinkedIn profile."""
    gmail_user = os.getenv("GMAIL_USER", "").strip()
    gmail_pass = os.getenv("GMAIL_APP_PASSWORD", "").strip()
    linkedin_url = os.getenv("LINKEDIN_PROFILE_URL", "").strip()
    return {
        "gmail_connected": bool(gmail_user and gmail_pass),
        "gmail_user": gmail_user,
        "linkedin_connected": bool(linkedin_url),
        "linkedin_profile_url": linkedin_url,
    }


@app.post("/api/config/integrations")
def save_integrations(payload: ConnectAccountsPayload):
    """Saves Gmail SMTP credentials and LinkedIn profile URL to .env."""
    updates = {}
    if payload.gmail_user is not None and payload.gmail_user.strip():
        updates["GMAIL_USER"] = payload.gmail_user.strip()
    if payload.gmail_app_password is not None and payload.gmail_app_password.strip():
        # Strip spaces often copied from Google's 16-char app password UI
        updates["GMAIL_APP_PASSWORD"] = payload.gmail_app_password.replace(" ", "").strip()
    if payload.linkedin_profile_url is not None and payload.linkedin_profile_url.strip():
        updates["LINKEDIN_PROFILE_URL"] = payload.linkedin_profile_url.strip()

    if not updates:
        raise HTTPException(status_code=400, detail="Provide at least one field to save.")

    _update_env_vars(updates)
    return {"status": "success", **get_integrations_status()}


@app.post("/api/send/gmail/{item_id}")
def send_via_gmail(item_id: str, payload: SendGmailPayload):
    """Sends an approved/edited email draft directly via Gmail SMTP."""
    import smtplib
    from email.message import EmailMessage

    recipient = payload.recipient_email.strip()
    if not recipient or "@" not in recipient:
        raise HTTPException(status_code=400, detail="Valid recipient email address is required.")

    gmail_user = os.getenv("GMAIL_USER", "").strip()
    gmail_pass = os.getenv("GMAIL_APP_PASSWORD", "").strip()
    if not gmail_user or not gmail_pass:
        raise HTTPException(status_code=400, detail="Gmail is not connected. Add your Gmail & App Password in the Accounts panel.")

    drafts = _load_drafts()
    target_item = next((d for d in drafts if d["id"] == item_id), None)
    if not target_item:
        raise HTTPException(status_code=404, detail=f"Draft '{item_id}' not found.")

    if target_item.get("status") not in ("approved", "edited"):
        raise HTTPException(status_code=403, detail="Human review required: approve or edit & approve this draft before sending.")

    d = target_item["draft"]
    subject = (payload.subject or target_item.get("edited_subject") or d["email_draft"]["subject"]).strip()
    body = (payload.body or target_item.get("edited_body") or d["email_draft"]["body"]).strip()

    msg = EmailMessage()
    msg["From"] = gmail_user
    msg["To"] = recipient
    msg["Subject"] = subject
    msg.set_content(body)

    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=15) as smtp:
            smtp.login(gmail_user, gmail_pass)
            smtp.send_message(msg)
    except smtplib.SMTPAuthenticationError:
        raise HTTPException(status_code=401, detail="Gmail authentication failed. Use a Google App Password (not your regular password).")
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to send email: {str(exc)}")

    sent_at = datetime.now().isoformat()
    target_item["gmail_sent_at"] = sent_at
    target_item["gmail_recipient"] = recipient
    _save_drafts(drafts)
    _sync_reviewed_export()

    return {"status": "success", "sent_at": sent_at, "recipient": recipient}


@app.post("/api/send/linkedin/{item_id}")
def mark_linkedin_dispatched(item_id: str):
    """Records that an approved/edited LinkedIn note was dispatched via LinkedIn."""
    drafts = _load_drafts()
    target_item = next((d for d in drafts if d["id"] == item_id), None)
    if not target_item:
        raise HTTPException(status_code=404, detail=f"Draft '{item_id}' not found.")

    if target_item.get("status") not in ("approved", "edited"):
        raise HTTPException(status_code=403, detail="Human review required: approve or edit & approve this draft before sending.")

    sent_at = datetime.now().isoformat()
    target_item["linkedin_sent_at"] = sent_at
    _save_drafts(drafts)
    _sync_reviewed_export()

    return {"status": "success", "sent_at": sent_at}


@app.post("/api/companies")
def add_company_draft(payload: AddCompanyPayload):
    """Researches a new company by website URL and adds a pending_review draft."""
    import re
    import urllib.parse
    from src.models import CompanyTarget
    from src.fetcher import IntelligenceFetcher
    from src.generator import OutreachGenerator

    raw_url = payload.website.strip()
    if not raw_url:
        raise HTTPException(status_code=400, detail="Website URL is required.")
    if not raw_url.startswith(("http://", "https://")):
        raw_url = f"https://{raw_url}"

    parsed = urllib.parse.urlparse(raw_url)
    host = parsed.netloc.replace("www.", "").strip()
    if not host:
        raise HTTPException(status_code=400, detail="Invalid website URL.")

    inferred_name = host.split(".")[0].replace("-", " ").replace("_", " ").title()
    company_name = (payload.company_name or "").strip() or inferred_name
    category = (payload.category or "target").strip() or "target"

    target = CompanyTarget(company_name=company_name, website=raw_url, category=category)
    fetcher = IntelligenceFetcher(timeout=10.0)
    generator = OutreachGenerator(config_path="config.json")

    slug = re.sub(r"[^a-z0-9]+", "_", company_name.lower()).strip("_") or "company"
    drafts = _load_drafts()
    record_id = f"rev_{len(drafts) + 1}_{slug}_{int(datetime.now().timestamp())}"

    try:
        evidence = fetcher.collect_company_evidence(target)
        draft = generator.generate_draft(evidence)
        record = {
            "id": record_id,
            "company_name": company_name,
            "website": raw_url,
            "category": category,
            "draft": draft.model_dump(),
            "evidence": {
                "website_status": evidence.website_data.status,
                "website_title": evidence.website_data.title,
                "website_snippet": evidence.website_data.content_snippet[:300] if evidence.website_data.content_snippet else None,
                "news_query": evidence.query_used_for_news,
                "news_count": len(evidence.news_items),
                "news_items": [n.model_dump() for n in evidence.news_items],
            },
            "status": "pending_review",
            "created_at": datetime.now().isoformat(),
        }
    except Exception as err:
        record = {
            "id": record_id,
            "company_name": company_name,
            "website": raw_url,
            "category": category,
            "draft": {
                "company_name": company_name,
                "website": raw_url,
                "category": category,
                "research_brief": {
                    "line_1_overview": f"Profile for {company_name} could not be fully fetched.",
                    "line_2_pain_point": "Manual verification required.",
                    "line_3_buying_trigger": "Review company website directly.",
                },
                "fit_score": {
                    "score": 0,
                    "one_line_reason": f"Automated research failed due to error: {str(err)}",
                },
                "linkedin_note": f"Hi from RelayOps Studio—would love to connect and follow {company_name}'s journey!",
                "email_draft": {
                    "subject": f"quick question on {company_name}",
                    "body": "Hi team, reaching out to learn more about your operational workflow needs.",
                },
                "evidence_cited": [],
                "confidence": "low",
                "warnings": [str(err)],
            },
            "evidence": {"website_status": "failed", "news_count": 0, "news_items": []},
            "status": "pending_review",
            "created_at": datetime.now().isoformat(),
        }

    # Prepend so the newly added company appears at the top of the review queue
    drafts.insert(0, record)
    _save_drafts(drafts)

    # Also persist to targets.json if not already listed
    targets_path = "targets.json"
    if os.path.exists(targets_path):
        with open(targets_path, "r", encoding="utf-8") as tf:
            targets_list = json.load(tf)
        if not any(t.get("website", "").rstrip("/") == raw_url.rstrip("/") for t in targets_list):
            targets_list.insert(0, {"company_name": company_name, "website": raw_url, "category": category})
            with open(targets_path, "w", encoding="utf-8") as tf:
                json.dump(targets_list, tf, indent=2)

    return {"status": "success", "item": record}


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
