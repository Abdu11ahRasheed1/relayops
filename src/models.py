"""Pydantic data models for the AI Outreach Workflow."""

from typing import List, Optional, Literal
from pydantic import BaseModel, Field, field_validator


class CompanyTarget(BaseModel):
    company_name: str
    website: str
    category: Optional[str] = "target"
    notes: Optional[str] = None


class NewsItem(BaseModel):
    title: str
    link: str
    published: Optional[str] = None
    source: Optional[str] = None
    is_relevant: bool = True


class WebsiteEvidence(BaseModel):
    url: str
    status: Literal["success", "failed"]
    status_code: Optional[int] = None
    title: Optional[str] = None
    description: Optional[str] = None
    content_snippet: Optional[str] = None
    error_reason: Optional[str] = None


class CompanyEvidence(BaseModel):
    company_name: str
    website: str
    category: Optional[str] = None
    website_data: WebsiteEvidence
    news_items: List[NewsItem] = Field(default_factory=list)
    query_used_for_news: Optional[str] = None


class ResearchBrief(BaseModel):
    line_1_overview: str = Field(..., description="1-sentence overview of core business and market.")
    line_2_pain_point: str = Field(..., description="One specific, likely operational pain point.")
    line_3_buying_trigger: str = Field(..., description="One verified buying trigger or recent catalyst.")

    def to_bullets(self) -> List[str]:
        return [self.line_1_overview, self.line_2_pain_point, self.line_3_buying_trigger]


class FitScore(BaseModel):
    score: int = Field(..., ge=0, le=100, description="Fit score out of 100 based on scoring rubric.")
    one_line_reason: str = Field(..., description="One sentence explaining the score.")


class EmailDraft(BaseModel):
    subject: str = Field(..., description="Concise, curiosity-inducing subject line without hype.")
    body: str = Field(..., description="Short 3-4 sentence cold email draft (~75-90 words).")


class OutreachDraft(BaseModel):
    company_name: str
    website: str
    category: Optional[str] = None
    research_brief: ResearchBrief
    fit_score: FitScore
    linkedin_note: str = Field(..., max_length=300, description="LinkedIn connection request note (<= 300 chars).")
    email_draft: EmailDraft
    evidence_cited: List[str] = Field(default_factory=list, description="Specific news headlines or website claims referenced.")
    confidence: Literal["high", "medium", "low"] = "high"
    warnings: List[str] = Field(default_factory=list)

    @field_validator("linkedin_note")
    @classmethod
    def validate_linkedin_length(cls, v: str) -> str:
        clean = v.strip()
        if len(clean) > 300:
            # Safely truncate to 297 + ... if needed
            clean = clean[:297].rstrip() + "..."
        return clean


class ReviewDecision(BaseModel):
    status: Literal["approved", "edited", "rejected"]
    reviewed_at: str
    reviewer_notes: Optional[str] = None
    ready_to_send: bool = False


class ReviewedItem(BaseModel):
    id: str
    company_name: str
    website: str
    category: Optional[str] = None
    draft: OutreachDraft
    decision: ReviewDecision
    final_research_brief: List[str]
    final_fit_score: int
    final_fit_reason: str
    final_linkedin_note: str
    final_email_subject: str
    final_email_body: str
