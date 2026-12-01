"""Human-in-the-Loop Review Server: FastAPI backend serving solid dark theme review UI and persisting decisions."""

import json
import os
import sys
from datetime import datetime
from typing import Dict, Any, Optional
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

# Ensure parent directory is in Python path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

DRAFTS_PATH = os.path.join("output", "drafts.json")
EXPORT_PATH = os.path.join("output", "reviewed_export.json")
STATIC_HTML_PATH = os.path.join("static", "index.html")
TOKENS_PATH = os.path.join("output", "oauth_tokens.json")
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


class OAuthAppConfigPayload(BaseModel):
    google_client_id: Optional[str] = None
    google_client_secret: Optional[str] = None
    linkedin_client_id: Optional[str] = None
    linkedin_client_secret: Optional[str] = None


class LinkedInPostPayload(BaseModel):
    text: str
    item_id: Optional[str] = None


def _load_tokens() -> Dict[str, Any]:
    if not os.path.exists(TOKENS_PATH):
        return {}
    try:
        with open(TOKENS_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _save_tokens(tokens: Dict[str, Any]):
    os.makedirs(os.path.dirname(TOKENS_PATH), exist_ok=True)
    with open(TOKENS_PATH, "w", encoding="utf-8") as f:
        json.dump(tokens, f, indent=2)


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


@app.delete("/api/drafts/{item_id}")
def delete_draft(item_id: str):
    """Deletes a company draft from drafts.json, targets.json, and syncs reviewed_export.json."""
    drafts = _load_drafts()
    target_item = next((d for d in drafts if d["id"] == item_id), None)
    if not target_item:
        raise HTTPException(status_code=404, detail=f"Draft '{item_id}' not found.")

    updated_drafts = [d for d in drafts if d["id"] != item_id]
    _save_drafts(updated_drafts)
    _sync_reviewed_export()

    # Also remove from targets.json if present so Re-run Research won't re-add it
    targets_path = "targets.json"
    if os.path.exists(targets_path):
        with open(targets_path, "r", encoding="utf-8") as tf:
            targets_list = json.load(tf)
        target_url = target_item.get("website", "").rstrip("/")
        filtered = [t for t in targets_list if t.get("website", "").rstrip("/") != target_url]
        if len(filtered) != len(targets_list):
            with open(targets_path, "w", encoding="utf-8") as tf:
                json.dump(filtered, tf, indent=2)

    return {"status": "success", "deleted_id": item_id}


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
    """Returns connection status for Gmail (OAuth or SMTP) and LinkedIn (OAuth or profile)."""
    tokens = _load_tokens()
    google_tok = tokens.get("google", {})
    li_tok = tokens.get("linkedin", {})

    gmail_user = google_tok.get("email") or os.getenv("GMAIL_USER", "").strip()
    gmail_pass = os.getenv("GMAIL_APP_PASSWORD", "").strip()
    gmail_mode = "oauth" if google_tok.get("access_token") else ("smtp" if (gmail_user and gmail_pass) else "none")

    linkedin_url = os.getenv("LINKEDIN_PROFILE_URL", "").strip()
    linkedin_oauth = bool(li_tok.get("access_token"))

    return {
        "gmail_connected": gmail_mode != "none",
        "gmail_mode": gmail_mode,
        "gmail_user": gmail_user,
        "linkedin_connected": linkedin_oauth or bool(linkedin_url),
        "linkedin_oauth": linkedin_oauth,
        "linkedin_name": li_tok.get("name", ""),
        "linkedin_profile_url": linkedin_url,
        "google_oauth_configured": bool(os.getenv("GOOGLE_CLIENT_ID") and os.getenv("GOOGLE_CLIENT_SECRET")),
        "linkedin_oauth_configured": bool(os.getenv("LINKEDIN_CLIENT_ID") and os.getenv("LINKEDIN_CLIENT_SECRET")),
    }


@app.post("/api/config/oauth-apps")
def save_oauth_app_creds(payload: OAuthAppConfigPayload):
    """Saves Google & LinkedIn OAuth Client ID / Secret to .env."""
    updates = {}
    if payload.google_client_id and payload.google_client_id.strip():
        updates["GOOGLE_CLIENT_ID"] = payload.google_client_id.strip()
    if payload.google_client_secret and payload.google_client_secret.strip():
        updates["GOOGLE_CLIENT_SECRET"] = payload.google_client_secret.strip()
    if payload.linkedin_client_id and payload.linkedin_client_id.strip():
        updates["LINKEDIN_CLIENT_ID"] = payload.linkedin_client_id.strip()
    if payload.linkedin_client_secret and payload.linkedin_client_secret.strip():
        updates["LINKEDIN_CLIENT_SECRET"] = payload.linkedin_client_secret.strip()
    if not updates:
        raise HTTPException(status_code=400, detail="Provide at least one OAuth credential.")
    _update_env_vars(updates)
    return {"status": "success", **get_integrations_status()}


@app.get("/api/auth/google/login")
def google_oauth_login(request: Request):
    """Redirects user to Google OAuth 2.0 consent screen for Gmail send access."""
    import urllib.parse
    client_id = os.getenv("GOOGLE_CLIENT_ID", "").strip()
    if not client_id:
        raise HTTPException(status_code=400, detail="GOOGLE_CLIENT_ID is not configured. Add it in OAuth App Settings first.")
    redirect_uri = str(request.base_url).rstrip("/") + "/api/auth/google/callback"
    params = urllib.parse.urlencode({
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "https://www.googleapis.com/auth/gmail.send https://www.googleapis.com/auth/userinfo.email",
        "access_type": "offline",
        "prompt": "consent",
    })
    return RedirectResponse(f"https://accounts.google.com/o/oauth2/v2/auth?{params}")


@app.get("/api/auth/google/callback")
def google_oauth_callback(request: Request, code: Optional[str] = None, error: Optional[str] = None):
    """Exchanges Google OAuth code for tokens and stores them locally."""
    import httpx
    if error or not code:
        return RedirectResponse(f"/?oauth_error={error or 'missing_code'}")
    client_id = os.getenv("GOOGLE_CLIENT_ID", "").strip()
    client_secret = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
    redirect_uri = str(request.base_url).rstrip("/") + "/api/auth/google/callback"

    with httpx.Client(timeout=15.0) as client:
        tok_res = client.post("https://oauth2.googleapis.com/token", data={
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        })
        if tok_res.status_code != 200:
            return RedirectResponse(f"/?oauth_error=google_token_exchange_failed")
        tok_data = tok_res.json()
        user_res = client.get(
            "https://www.googleapis.com/oauth2/v2/userinfo",
            headers={"Authorization": f"Bearer {tok_data['access_token']}"},
        )
        email_addr = user_res.json().get("email", "") if user_res.status_code == 200 else ""

    tokens = _load_tokens()
    tokens["google"] = {
        "access_token": tok_data.get("access_token"),
        "refresh_token": tok_data.get("refresh_token") or tokens.get("google", {}).get("refresh_token"),
        "email": email_addr,
        "connected_at": datetime.now().isoformat(),
    }
    _save_tokens(tokens)
    return RedirectResponse("/?connected=google")


@app.get("/api/auth/linkedin/login")
def linkedin_oauth_login(request: Request):
    """Redirects user to LinkedIn OAuth 2.0 consent screen (OpenID + w_member_social)."""
    import urllib.parse
    client_id = os.getenv("LINKEDIN_CLIENT_ID", "").strip()
    if not client_id:
        raise HTTPException(status_code=400, detail="LINKEDIN_CLIENT_ID is not configured. Add it in OAuth App Settings first.")
    redirect_uri = str(request.base_url).rstrip("/") + "/api/auth/linkedin/callback"
    params = urllib.parse.urlencode({
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": "openid profile email w_member_social",
    })
    return RedirectResponse(f"https://www.linkedin.com/oauth/v2/authorization?{params}")


@app.get("/api/auth/linkedin/callback")
def linkedin_oauth_callback(request: Request, code: Optional[str] = None, error: Optional[str] = None):
    """Exchanges LinkedIn OAuth code for an access token and user URN."""
    import httpx
    if error or not code:
        return RedirectResponse(f"/?oauth_error={error or 'missing_code'}")
    client_id = os.getenv("LINKEDIN_CLIENT_ID", "").strip()
    client_secret = os.getenv("LINKEDIN_CLIENT_SECRET", "").strip()
    redirect_uri = str(request.base_url).rstrip("/") + "/api/auth/linkedin/callback"

    with httpx.Client(timeout=15.0) as client:
        tok_res = client.post(
            "https://www.linkedin.com/oauth/v2/accessToken",
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "client_id": client_id,
                "client_secret": client_secret,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        if tok_res.status_code != 200:
            return RedirectResponse("/?oauth_error=linkedin_token_exchange_failed")
        tok_data = tok_res.json()
        info_res = client.get(
            "https://api.linkedin.com/v2/userinfo",
            headers={"Authorization": f"Bearer {tok_data['access_token']}"},
        )
        info = info_res.json() if info_res.status_code == 200 else {}

    tokens = _load_tokens()
    tokens["linkedin"] = {
        "access_token": tok_data.get("access_token"),
        "sub": info.get("sub", ""),
        "name": info.get("name", "LinkedIn User"),
        "connected_at": datetime.now().isoformat(),
    }
    _save_tokens(tokens)
    return RedirectResponse("/?connected=linkedin")


@app.post("/api/auth/{provider}/disconnect")
def disconnect_oauth(provider: str):
    """Disconnects Google or LinkedIn OAuth token."""
    if provider not in ("google", "linkedin"):
        raise HTTPException(status_code=400, detail="Provider must be google or linkedin.")
    tokens = _load_tokens()
    tokens.pop(provider, None)
    _save_tokens(tokens)
    return {"status": "success", **get_integrations_status()}


@app.post("/api/linkedin/post")
def publish_linkedin_post(payload: LinkedInPostPayload):
    """Publishes a real post to the user's connected LinkedIn account via UGC Posts API."""
    import httpx
    text = payload.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Post text cannot be empty.")

    tokens = _load_tokens()
    li_tok = tokens.get("linkedin", {})
    access_token = li_tok.get("access_token")
    sub = li_tok.get("sub")
    if not access_token or not sub:
        raise HTTPException(status_code=400, detail="LinkedIn is not connected via OAuth. Click 'Connect LinkedIn' first.")

    post_body = {
        "author": f"urn:li:person:{sub}",
        "lifecycleState": "PUBLISHED",
        "specificContent": {
            "com.linkedin.ugc.ShareContent": {
                "shareCommentary": {"text": text},
                "shareMediaCategory": "NONE",
            }
        },
        "visibility": {"com.linkedin.ugc.MemberNetworkVisibility": "PUBLIC"},
    }

    with httpx.Client(timeout=15.0) as client:
        res = client.post(
            "https://api.linkedin.com/v2/ugcPosts",
            json=post_body,
            headers={
                "Authorization": f"Bearer {access_token}",
                "X-Restli-Protocol-Version": "2.0.0",
                "Content-Type": "application/json",
            },
        )
        if res.status_code not in (200, 201):
            raise HTTPException(status_code=res.status_code, detail=f"LinkedIn API error: {res.text[:250]}")

    posted_at = datetime.now().isoformat()
    if payload.item_id:
        drafts = _load_drafts()
        for item in drafts:
            if item["id"] == payload.item_id:
                item["linkedin_post_published_at"] = posted_at
                _save_drafts(drafts)
                _sync_reviewed_export()
                break

    return {"status": "success", "posted_at": posted_at, "linkedin_post_id": res.headers.get("x-restli-id", "")}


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
    """Sends an approved/edited email draft via Google OAuth Gmail API or Gmail SMTP."""
    import base64
    import smtplib
    import httpx
    from email.message import EmailMessage

    recipient = payload.recipient_email.strip()
    if not recipient or "@" not in recipient:
        raise HTTPException(status_code=400, detail="Valid recipient email address is required.")

    drafts = _load_drafts()
    target_item = next((d for d in drafts if d["id"] == item_id), None)
    if not target_item:
        raise HTTPException(status_code=404, detail=f"Draft '{item_id}' not found.")

    if target_item.get("status") not in ("approved", "edited"):
        raise HTTPException(status_code=403, detail="Human review required: approve or edit & approve this draft before sending.")

    d = target_item["draft"]
    subject = (payload.subject or target_item.get("edited_subject") or d["email_draft"]["subject"]).strip()
    body = (payload.body or target_item.get("edited_body") or d["email_draft"]["body"]).strip()

    tokens = _load_tokens()
    google_tok = tokens.get("google", {})
    gmail_user = google_tok.get("email") or os.getenv("GMAIL_USER", "").strip()
    gmail_pass = os.getenv("GMAIL_APP_PASSWORD", "").strip()

    msg = EmailMessage()
    if gmail_user:
        msg["From"] = gmail_user
    msg["To"] = recipient
    msg["Subject"] = subject
    msg.set_content(body)

    if google_tok.get("access_token"):
        raw_b64 = base64.urlsafe_b64encode(msg.as_bytes()).decode("utf-8")
        with httpx.Client(timeout=15.0) as client:
            res = client.post(
                "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
                json={"raw": raw_b64},
                headers={"Authorization": f"Bearer {google_tok['access_token']}"},
            )
            if res.status_code == 401 and google_tok.get("refresh_token"):
                ref_res = client.post("https://oauth2.googleapis.com/token", data={
                    "client_id": os.getenv("GOOGLE_CLIENT_ID", ""),
                    "client_secret": os.getenv("GOOGLE_CLIENT_SECRET", ""),
                    "refresh_token": google_tok["refresh_token"],
                    "grant_type": "refresh_token",
                })
                if ref_res.status_code == 200:
                    google_tok["access_token"] = ref_res.json()["access_token"]
                    tokens["google"] = google_tok
                    _save_tokens(tokens)
                    res = client.post(
                        "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
                        json={"raw": raw_b64},
                        headers={"Authorization": f"Bearer {google_tok['access_token']}"},
                    )
            if res.status_code not in (200, 201):
                raise HTTPException(status_code=res.status_code, detail=f"Gmail API error: {res.text[:250]}")
    elif gmail_user and gmail_pass:
        try:
            with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=15) as smtp:
                smtp.login(gmail_user, gmail_pass)
                smtp.send_message(msg)
        except smtplib.SMTPAuthenticationError:
            raise HTTPException(status_code=401, detail="Gmail authentication failed. Use a Google App Password (not your regular password).")
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Failed to send email: {str(exc)}")
    else:
        raise HTTPException(status_code=400, detail="Gmail is not connected. Connect Google OAuth or add Gmail & App Password.")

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
