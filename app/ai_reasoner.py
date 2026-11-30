"""Risk scoring, AI cross-reference synthesis, and automated vendor communication drafting."""

from __future__ import annotations

import json
import logging
from typing import Any, Optional

from openai import OpenAI

from app.models import (
    ExtractedDocument,
    RuleCheckResult,
    VendorCommunication,
    VendorSubmissionInput,
)

logger = logging.getLogger(__name__)

SYNTHESIS_SCHEMA: dict[str, Any] = {
    "type": "json_schema",
    "json_schema": {
        "name": "onboarding_synthesis",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "decision_headline": {"type": "string"},
                "executive_reasoning": {"type": "string"},
                "email_subject": {"type": "string"},
                "email_body": {"type": "string"},
                "action_items": {
                    "type": "array",
                    "items": {"type": "string"},
                },
                "internal_escalation_note": {"type": ["string", "null"]},
            },
            "required": [
                "decision_headline",
                "executive_reasoning",
                "email_subject",
                "email_body",
                "action_items",
                "internal_escalation_note",
            ],
            "additionalProperties": False,
        },
    },
}


def compute_policy_decision(
    rule_checks: list[RuleCheckResult],
) -> tuple[str, int, str, list[str], list[str]]:
    """Compute final APPROVED/PENDING/REJECTED status and risk score from rule results.

    Safety policy rules:
    - Critical fraud/collision/sanctions/cross-border failures -> REJECTED
    - Multiple high failures (e.g. invalid tax ID + duplicate/fraud failure) -> REJECTED
    - Single non-fraud tax/doc failure, expired doc, missing doc, tier gap, or WARN -> PENDING
    - All checks PASS -> APPROVED
    """
    severity_weights_fail = {"critical": 45, "high": 30, "medium": 18, "low": 10}
    severity_weights_warn = {"critical": 25, "high": 18, "medium": 12, "low": 5}

    score = 5  # Baseline residual onboarding risk
    discrepancies: list[str] = []
    missing_or_expired: list[str] = []

    critical_fails = 0
    high_fails = 0
    any_fail = 0
    any_warn = 0

    for chk in rule_checks:
        if chk.status == "FAIL":
            any_fail += 1
            score += severity_weights_fail.get(chk.severity, 15)
            if chk.severity == "critical":
                critical_fails += 1
            elif chk.severity == "high":
                high_fails += 1

            if chk.category in {"completeness", "compliance_tier"}:
                missing_or_expired.append(f"[{chk.rule_id}] {chk.summary}: {chk.evidence}")
            else:
                discrepancies.append(f"[{chk.rule_id}] {chk.summary}: {chk.evidence}")
        elif chk.status == "WARN":
            any_warn += 1
            score += severity_weights_warn.get(chk.severity, 8)
            discrepancies.append(f"[{chk.rule_id}] {chk.summary}: {chk.evidence}")

    risk_score = min(100, score)
    if risk_score >= 75:
        risk_tier = "CRITICAL"
    elif risk_score >= 45:
        risk_tier = "HIGH"
    elif risk_score >= 20:
        risk_tier = "MEDIUM"
    else:
        risk_tier = "LOW"

    if critical_fails >= 1 or high_fails >= 2:
        status = "REJECTED"
    elif any_fail >= 1 or any_warn >= 1:
        status = "PENDING"
    else:
        status = "APPROVED"

    return status, risk_score, risk_tier, discrepancies, missing_or_expired


def synthesize_reasoning_and_comms(
    submission: VendorSubmissionInput,
    extracted_docs: list[ExtractedDocument],
    rule_checks: list[RuleCheckResult],
    status: str,
    risk_score: int,
    risk_tier: str,
    discrepancies: list[str],
    missing_or_expired: list[str],
    openai_api_key: Optional[str],
    openai_model: str = "gpt-4o-mini",
) -> tuple[str, str, VendorCommunication, bool]:
    """Use OpenAI (when configured) to write executive reasoning & tailored vendor outreach."""
    if openai_api_key and openai_api_key.strip():
        try:
            client = OpenAI(api_key=openai_api_key.strip())
            context_payload = {
                "status": status,
                "risk_score": risk_score,
                "risk_tier": risk_tier,
                "submission": submission.model_dump(),
                "extracted_documents": [
                    d.model_dump(exclude={"raw_text_snippet"}) for d in extracted_docs
                ],
                "rule_checks": [r.model_dump() for r in rule_checks],
            }
            system_prompt = (
                "You are a Senior Procurement Risk & Vendor Operations Analyst. "
                "Given the vendor intake submission, extracted attachment evidence, and deterministic "
                "compliance check results, explain the onboarding decision clearly to a non-technical "
                "finance/procurement buyer and draft an accurate, professional outbound email to the vendor.\n"
                "Rules:\n"
                "1. NEVER contradict the deterministic status (APPROVED, PENDING, or REJECTED).\n"
                "2. Cite exact filenames, mismatched names, tax IDs, dates, or domains from the evidence.\n"
                "3. If REJECTED due to fraud/BEC/bank collision, keep the vendor email firm and security-focused "
                "(without leaking internal active vendor names from duplicate checks!) and write a detailed "
                "internal_escalation_note for the AP/Fraud team.\n"
                "4. If PENDING, write a helpful, polite, itemized checklist explaining exactly what the vendor "
                "must submit or clarify to become approved.\n"
                "5. If APPROVED, write a crisp onboarding welcome & payment-readiness confirmation."
            )
            resp = client.chat.completions.create(
                model=openai_model,
                temperature=0.2,
                response_format=SYNTHESIS_SCHEMA,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": json.dumps(context_payload, indent=2)},
                ],
            )
            parsed = json.loads(resp.choices[0].message.content or "{}")
            comm = VendorCommunication(
                recipient_email=submission.contact_email,
                recipient_name=submission.contact_name,
                subject=parsed["email_subject"],
                body=parsed["email_body"],
                action_items=parsed.get("action_items", []),
                internal_escalation_note=parsed.get("internal_escalation_note"),
                used_llm=True,
            )
            return (
                parsed["decision_headline"],
                parsed["executive_reasoning"],
                comm,
                True,
            )
        except Exception as exc:
            logger.warning("OpenAI synthesis failed, falling back to deterministic builder: %s", exc)

    return _deterministic_fallback_comms(
        submission=submission,
        rule_checks=rule_checks,
        status=status,
        risk_score=risk_score,
        risk_tier=risk_tier,
        discrepancies=discrepancies,
        missing_or_expired=missing_or_expired,
    )


def _deterministic_fallback_comms(
    submission: VendorSubmissionInput,
    rule_checks: list[RuleCheckResult],
    status: str,
    risk_score: int,
    risk_tier: str,
    discrepancies: list[str],
    missing_or_expired: list[str],
) -> tuple[str, str, VendorCommunication, bool]:
    failed_or_warned = [r for r in rule_checks if r.status in {"FAIL", "WARN"}]
    actions = [r.recommended_action for r in failed_or_warned if r.recommended_action]

    if status == "APPROVED":
        headline = f"Approved for AP Enablement — {submission.legal_entity_name}"
        reasoning = (
            f"All {len(rule_checks)} compliance, tax format, banking checksum, watchlist, and cross-document "
            f"verification checks passed for {submission.legal_entity_name} ({submission.country}). "
            f"Composite risk score is {risk_score}/100 ({risk_tier})."
        )
        subject = f"Vendor Onboarding Approved: {submission.legal_entity_name}"
        body = (
            f"Hi {submission.contact_name},\n\n"
            f"Your vendor onboarding submission for {submission.legal_entity_name} has been verified and approved. "
            f"Your tax registration ({submission.tax_id}) and {submission.payment_currency} payout details "
            f"have been provisioned in our Accounts Payable system.\n\n"
            "You may now submit invoices referencing your assigned PO numbers.\n\n"
            "Best regards,\nVendor Operations & Procurement Team"
        )
        escalation = None
    elif status == "PENDING":
        headline = f"Onboarding Hold — {len(failed_or_warned)} Action Item(s) Required"
        issue_lines = "\n".join(f"- {r.summary} ({r.evidence})" for r in failed_or_warned)
        reasoning = (
            f"No critical fraud collisions were confirmed, but {len(failed_or_warned)} compliance or "
            f"documentation gap(s) prevent automatic payout approval (Risk Score: {risk_score}/100, {risk_tier}).\n"
            f"{issue_lines}"
        )
        checklist = "\n".join(f"{i + 1}. {item}" for i, item in enumerate(actions or ["Provide updated documentation."]))
        subject = f"Action Required: Additional Documentation for {submission.legal_entity_name} Onboarding"
        body = (
            f"Hi {submission.contact_name},\n\n"
            f"Thank you for submitting onboarding details for {submission.vendor_name} "
            f"({submission.legal_entity_name}). Before we can activate your vendor profile for payments, "
            "please address the following item(s):\n\n"
            f"{checklist}\n\n"
            "Once uploaded or clarified, our automated review will re-verify your submission immediately.\n\n"
            "Best regards,\nVendor Operations & Procurement Team"
        )
        escalation = (
            "Pending compliance / documentation review items: "
            + "; ".join(r.rule_id for r in failed_or_warned)
        )
    else:
        headline = f"Onboarding Rejected — Critical Risk / Fraud Indicators ({risk_score}/100)"
        issue_lines = "\n".join(f"- [{r.rule_id}] {r.summary}: {r.evidence}" for r in failed_or_warned)
        reasoning = (
            f"Submission for {submission.legal_entity_name} was rejected automatically due to high/critical "
            f"integrity failures (Risk Score: {risk_score}/100, {risk_tier}):\n{issue_lines}"
        )
        safe_reasons = "\n".join(
            f"- {r.rule_name}: {r.recommended_action or r.summary}"
            for r in failed_or_warned
        )
        subject = f"Vendor Onboarding Halted — Verification Failure for {submission.legal_entity_name}"
        body = (
            f"Hi {submission.contact_name},\n\n"
            f"We were unable to approve the vendor onboarding request for {submission.legal_entity_name} "
            "because critical verification checks did not pass:\n\n"
            f"{safe_reasons}\n\n"
            "For payment security, our Procurement Compliance team requires direct out-of-band verification "
            "before any reconsideration.\n\n"
            "Regards,\nVendor Risk & Compliance Team"
        )
        escalation = (
            f"INTERNAL SECURITY ALERT ({risk_tier}): "
            + " | ".join(discrepancies + missing_or_expired)
        )

    comm = VendorCommunication(
        recipient_email=submission.contact_email,
        recipient_name=submission.contact_name,
        subject=subject,
        body=body,
        action_items=actions,
        internal_escalation_note=escalation,
        used_llm=False,
    )
    return headline, reasoning, comm, False
