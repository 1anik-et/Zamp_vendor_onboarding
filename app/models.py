"""Pydantic data models for vendor onboarding submissions, extraction, rules, and audit outputs."""

from __future__ import annotations

from typing import Any, Literal, Optional
from pydantic import BaseModel, Field


class VendorSubmissionInput(BaseModel):
    """Structured vendor onboarding intake payload."""

    vendor_name: str = Field(..., min_length=1, description="Display or trade name")
    legal_entity_name: str = Field(..., min_length=1, description="Registered legal entity name")
    dba_name: Optional[str] = Field(default=None, description="Optional Doing Business As name")
    country: str = Field(..., min_length=2, max_length=3, description="ISO 3166-1 alpha-2 country code")
    tax_id: str = Field(..., min_length=2, description="Country tax registration ID (EIN, VAT, GSTIN, UTR, etc.)")
    entity_type: str = Field(default="Corporation", description="Legal structure")
    website: Optional[str] = Field(default=None, description="Official corporate website URL or domain")
    contact_name: str = Field(..., min_length=1, description="Primary vendor contact person")
    contact_email: str = Field(..., min_length=3, description="Primary vendor contact email")
    annual_contract_value_usd: float = Field(default=25000.0, ge=0, description="Estimated annual spend in USD")
    payment_currency: str = Field(default="USD", min_length=3, max_length=3)
    bank_account_holder: str = Field(..., min_length=1, description="Beneficiary name on bank account")
    bank_name: str = Field(..., min_length=1, description="Financial institution name")
    bank_country: Optional[str] = Field(default=None, description="Country where bank branch resides")
    account_number_or_iban: str = Field(..., min_length=4, description="Bank account number or IBAN")
    routing_or_swift: str = Field(..., min_length=4, description="ABA routing, SWIFT/BIC, Sort Code, or IFSC")
    scenario_tag: Optional[str] = Field(default=None, description="Optional label when loaded from sample bundle")


class ExtractedDocument(BaseModel):
    """Structured facts extracted from an uploaded PDF or scanned image document."""

    filename: str
    file_size_bytes: int
    sha256: str
    media_type: str
    ingestion_method: Literal["pdf_text", "pdf_vision_ocr", "image_vision_ocr", "text_plain"]
    detected_doc_type: Literal[
        "w9_tax_cert",
        "bank_letter",
        "coi_insurance",
        "soc2_compliance",
        "incorporation_cert",
        "invoice_misfiled",
        "unknown",
    ]
    extracted_legal_name: Optional[str] = None
    extracted_tax_id: Optional[str] = None
    extracted_account_holder: Optional[str] = None
    extracted_iban_or_account: Optional[str] = None
    extracted_routing_or_swift: Optional[str] = None
    extracted_bank_country: Optional[str] = None
    extracted_expiry_date: Optional[str] = None
    extracted_issuing_country: Optional[str] = None
    raw_text_snippet: str = ""
    extraction_notes: str = ""
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    used_llm: bool = False


class RuleCheckResult(BaseModel):
    """Single deterministic or semantic compliance check result."""

    rule_id: str
    rule_name: str
    category: Literal[
        "completeness",
        "tax_compliance",
        "banking_fraud",
        "cross_reference",
        "compliance_tier",
        "watchlist",
    ]
    status: Literal["PASS", "WARN", "FAIL"]
    severity: Literal["low", "medium", "high", "critical"]
    summary: str
    evidence: str
    recommended_action: Optional[str] = None


class StageEvent(BaseModel):
    """Live execution telemetry for one stage of the onboarding pipeline."""

    stage_number: int
    stage_key: str
    stage_name: str
    status: Literal["running", "completed", "warning", "failed"]
    duration_ms: int = 0
    summary: str
    details: dict[str, Any] = Field(default_factory=dict)


class VendorCommunication(BaseModel):
    """Automated outbound notice drafted for the vendor (or internal confirmation)."""

    recipient_email: str
    recipient_name: str
    subject: str
    body: str
    action_items: list[str] = Field(default_factory=list)
    internal_escalation_note: Optional[str] = None
    used_llm: bool = False


class OnboardingDecision(BaseModel):
    """Final immutable onboarding decision, audit trail, and communications output."""

    run_id: str
    created_at: str
    status: Literal["APPROVED", "PENDING", "REJECTED"]
    risk_score: int = Field(..., ge=0, le=100)
    risk_tier: Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
    decision_headline: str
    executive_reasoning: str
    discrepancies: list[str] = Field(default_factory=list)
    missing_or_expired_items: list[str] = Field(default_factory=list)
    ai_mode: Literal["openai_live", "deterministic_rules_only"]
    ai_model: Optional[str] = None
    submission: VendorSubmissionInput
    extracted_documents: list[ExtractedDocument] = Field(default_factory=list)
    rule_checks: list[RuleCheckResult] = Field(default_factory=list)
    communication: VendorCommunication
    erp_provisioning_payload: Optional[dict[str, Any]] = None
    stages: list[StageEvent] = Field(default_factory=list)
    total_duration_ms: int = 0
