"""Pipeline Orchestrator: Executes intelligence gathering and AI drafting for target companies."""

import json
import os
import sys
from datetime import datetime
from typing import List

# Ensure parent directory is in Python path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from src.models import CompanyTarget, CompanyEvidence, OutreachDraft
from src.fetcher import IntelligenceFetcher
from src.generator import OutreachGenerator


def run_pipeline(
    targets_path: str = "targets.json",
    config_path: str = "config.json",
    output_dir: str = "output"
) -> str:
    """Executes the research and drafting workflow with zero-crash fault isolation."""
    os.makedirs(output_dir, exist_ok=True)
    drafts_output_path = os.path.join(output_dir, "drafts.json")

    print("\n" + "=" * 60)
    print(" [AI OUTREACH WORKFLOW] Starting Ingestion & Generation Run")
    print("=" * 60)

    # 1. Load targets
    with open(targets_path, "r", encoding="utf-8") as f:
        targets_raw = json.load(f)

    targets: List[CompanyTarget] = [CompanyTarget(**item) for item in targets_raw]
    print(f"Loaded {len(targets)} target companies from '{targets_path}'.\n")

    # 2. Initialize modules
    fetcher = IntelligenceFetcher(timeout=10.0)
    generator = OutreachGenerator(config_path=config_path)

    processed_drafts = []

    # 3. Process each company with strict per-item error containment
    for idx, target in enumerate(targets, 1):
        print(f"\n[{idx}/{len(targets)}] Processing '{target.company_name}' ({target.website})...")
        try:
            # Step A: Collect Evidence (Scraping + Disambiguated News RSS)
            evidence: CompanyEvidence = fetcher.collect_company_evidence(target)

            # Step B: AI Generation with Schema Validation & Fallback
            draft: OutreachDraft = generator.generate_draft(evidence)

            # Package as pending review record
            record = {
                "id": f"rev_{idx}_{target.company_name.lower().replace(' ', '_')}",
                "company_name": target.company_name,
                "website": target.website,
                "category": target.category,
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
            processed_drafts.append(record)

        except Exception as err:
            # Under NO circumstance does a single target failure crash the workflow
            print(f"[ERROR] Unexpected failure for {target.company_name}: {err}. Generating stub record.")
            record = {
                "id": f"rev_{idx}_{target.company_name.lower().replace(' ', '_')}",
                "company_name": target.company_name,
                "website": target.website,
                "category": target.category,
                "draft": {
                    "company_name": target.company_name,
                    "website": target.website,
                    "category": target.category,
                    "research_brief": {
                        "line_1_overview": f"Profile for {target.company_name} could not be fully fetched.",
                        "line_2_pain_point": "Manual verification required.",
                        "line_3_buying_trigger": "Review company website directly."
                    },
                    "fit_score": {
                        "score": 0,
                        "one_line_reason": f"Automated research failed due to error: {str(err)}"
                    },
                    "linkedin_note": f"Hi from RelayOps Studio—would love to connect and follow {target.company_name}'s journey!",
                    "email_draft": {
                        "subject": f"quick question on {target.company_name}",
                        "body": "Hi team, reaching out to learn more about your operational workflow needs."
                    },
                    "evidence_cited": [],
                    "confidence": "low",
                    "warnings": [str(err)]
                },
                "status": "pending_review",
                "created_at": datetime.now().isoformat(),
            }
            processed_drafts.append(record)

    # 4. Save results to output/drafts.json
    with open(drafts_output_path, "w", encoding="utf-8") as f:
        json.dump(processed_drafts, f, indent=2)

    print("\n" + "=" * 60)
    print(f" [COMPLETE] Successfully processed {len(processed_drafts)} companies.")
    print(f" Drafts exported to: {os.path.abspath(drafts_output_path)}")
    print(f" Next step: Run the Human Review Interface: python src/server.py")
    print("=" * 60 + "\n")

    return drafts_output_path


if __name__ == "__main__":
    run_pipeline()
