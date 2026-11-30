"""6-stage vendor onboarding orchestration pipeline with live SSE stage streaming."""

from __future__ import annotations

import asyncio
import hashlib
import time
import uuid
from datetime import datetime, timezone
from typing import Any, AsyncIterator, Optional

from app.ai_reasoner import compute_policy_decision, synthesize_reasoning_and_comms
from app.database import Database, mask_account, normalize_token
from app.extractor import extract_document
from app.models import (
    ExtractedDocument,
    OnboardingDecision,
    RuleCheckResult,
    StageEvent,
    VendorSubmissionInput,
)
from app.rules import (
    check_banking_integrity,
    check_domain_authenticity,
    check_registry_collisions,
    evaluate_documents_and_cross_reference,
    screen_watchlist,
    validate_tax_id,
)


def _stage_status_from_rules(rules: list[RuleCheckResult]) -> str:
    if any(r.status == "FAIL" for r in rules):
        return "failed"
    if any(r.status == "WARN" for r in rules):
        return "warning"
    return "completed"


async def stream_onboarding_pipeline(
    submission: VendorSubmissionInput,
    attachments: list[tuple[str, bytes, Optional[str]]],
    db: Database,
    openai_api_key: Optional[str] = None,
    openai_model: str = "gpt-4o-mini",
) -> AsyncIterator[dict[str, Any]]:
    """Execute all 6 onboarding stages, yielding live stage telemetry and final decision."""
    pipeline_start = time.perf_counter()
    run_id = f"RUN-{uuid.uuid4().hex[:8].upper()}"
    created_at = datetime.now(timezone.utc).isoformat()
    has_key = bool(openai_api_key and openai_api_key.strip())
    stages: list[StageEvent] = []

    # ── Stage 1: Intake & Attachment Verification ────────────────────────────
    s1_start = time.perf_counter()
    yield {
        "event": "stage",
        "data": StageEvent(
            stage_number=1,
            stage_key="intake",
            stage_name="Intake & Attachment Fingerprinting",
            status="running",
            summary=f"Validating intake form and hashing {len(attachments)} attachment(s) for {submission.legal_entity_name}...",
        ).model_dump(),
    }
    file_manifest = [
        {
            "filename": fname,
            "size_bytes": len(blob),
            "sha256_prefix": hashlib.sha256(blob).hexdigest()[:12],
            "content_type": ctype or "auto",
        }
        for fname, blob, ctype in attachments
    ]
    s1_ms = max(1, int((time.perf_counter() - s1_start) * 1000))
    s1 = StageEvent(
        stage_number=1,
        stage_key="intake",
        stage_name="Intake & Attachment Fingerprinting",
        status="completed" if attachments else "warning",
        duration_ms=s1_ms,
        summary=(
            f"Ingested payload for {submission.legal_entity_name} ({submission.country}) with "
            f"{len(attachments)} verified file attachment(s)."
        ),
        details={"run_id": run_id, "attachments": file_manifest},
    )
    stages.append(s1)
    yield {"event": "stage", "data": s1.model_dump()}

    # ── Stage 2: Document Parsing & AI Extraction ────────────────────────────
    s2_start = time.perf_counter()
    yield {
        "event": "stage",
        "data": StageEvent(
            stage_number=2,
            stage_key="extraction",
            stage_name="Document Extraction & Vision OCR",
            status="running",
            summary=(
                f"Running {'OpenAI ' + openai_model + ' Vision/Text extraction' if has_key else 'pypdf deterministic text extraction'} "
                f"across {len(attachments)} document(s)..."
            ),
        ).model_dump(),
    }

    extracted_docs: list[ExtractedDocument] = []
    for fname, blob, ctype in attachments:
        doc = await asyncio.to_thread(
            extract_document,
            fname,
            blob,
            ctype,
            openai_api_key,
            openai_model,
        )
        extracted_docs.append(doc)

    s2_ms = max(1, int((time.perf_counter() - s2_start) * 1000))
    misfiled_cnt = sum(1 for d in extracted_docs if d.detected_doc_type == "invoice_misfiled")
    unparsed_cnt = sum(1 for d in extracted_docs if d.detected_doc_type == "unknown")
    s2_status = "warning" if (misfiled_cnt > 0 or unparsed_cnt > 0) else "completed"
    s2 = StageEvent(
        stage_number=2,
        stage_key="extraction",
        stage_name="Document Extraction & Vision OCR",
        status=s2_status,
        duration_ms=s2_ms,
        summary=(
            f"Classified {len(extracted_docs)} attachment(s): "
            + ", ".join(f"{d.filename} -> {d.detected_doc_type}" for d in extracted_docs)
            if extracted_docs
            else "No attachments uploaded — document completeness checks will fail."
        ),
        details={
            "used_llm_count": sum(1 for d in extracted_docs if d.used_llm),
            "documents": [d.model_dump(exclude={"raw_text_snippet"}) for d in extracted_docs],
        },
    )
    stages.append(s2)
    yield {"event": "stage", "data": s2.model_dump()}

    # ── Stage 3: Deterministic Compliance, Checksums & Cross-Reference ───────
    s3_start = time.perf_counter()
    yield {
        "event": "stage",
        "data": StageEvent(
            stage_number=3,
            stage_key="rules",
            stage_name="Compliance, Banking Checksums & Cross-Reference",
            status="running",
            summary="Evaluating country Tax ID schemas, IBAN/ABA checksums, duplicate bank registry, watchlist, and cross-document fields...",
        ).model_dump(),
    }

    approved_vendors = db.get_approved_vendors()
    watchlist = db.get_watchlist()

    rule_checks: list[RuleCheckResult] = []
    rule_checks.append(validate_tax_id(submission.country, submission.tax_id))
    rule_checks.extend(check_banking_integrity(submission))
    rule_checks.append(check_domain_authenticity(submission))
    rule_checks.extend(check_registry_collisions(submission, approved_vendors))
    rule_checks.append(screen_watchlist(submission, watchlist))
    rule_checks.extend(evaluate_documents_and_cross_reference(submission, extracted_docs))

    s3_ms = max(1, int((time.perf_counter() - s3_start) * 1000))
    fail_cnt = sum(1 for r in rule_checks if r.status == "FAIL")
    warn_cnt = sum(1 for r in rule_checks if r.status == "WARN")
    pass_cnt = sum(1 for r in rule_checks if r.status == "PASS")
    s3 = StageEvent(
        stage_number=3,
        stage_key="rules",
        stage_name="Compliance, Banking Checksums & Cross-Reference",
        status=_stage_status_from_rules(rule_checks),
        duration_ms=s3_ms,
        summary=f"Executed {len(rule_checks)} rules: {pass_cnt} passed, {warn_cnt} warnings, {fail_cnt} failed.",
        details={"pass": pass_cnt, "warn": warn_cnt, "fail": fail_cnt},
    )
    stages.append(s3)
    yield {"event": "stage", "data": s3.model_dump()}

    # ── Stage 4: Risk Scoring & Policy Gatekeeping ───────────────────────────
    s4_start = time.perf_counter()
    yield {
        "event": "stage",
        "data": StageEvent(
            stage_number=4,
            stage_key="risk_scoring",
            stage_name="Risk Scoring & Policy Gatekeeping",
            status="running",
            summary="Computing composite onboarding risk score and gating decision...",
        ).model_dump(),
    }
    status, risk_score, risk_tier, discrepancies, missing_or_expired = compute_policy_decision(
        rule_checks
    )
    s4_ms = max(1, int((time.perf_counter() - s4_start) * 1000))
    s4_status = "completed" if status == "APPROVED" else ("warning" if status == "PENDING" else "failed")
    s4 = StageEvent(
        stage_number=4,
        stage_key="risk_scoring",
        stage_name="Risk Scoring & Policy Gatekeeping",
        status=s4_status,
        duration_ms=s4_ms,
        summary=f"Policy Gate -> {status} | Risk Score: {risk_score}/100 ({risk_tier}).",
        details={
            "status": status,
            "risk_score": risk_score,
            "risk_tier": risk_tier,
            "discrepancies_count": len(discrepancies),
            "missing_count": len(missing_or_expired),
        },
    )
    stages.append(s4)
    yield {"event": "stage", "data": s4.model_dump()}

    # ── Stage 5: AI Executive Reasoning & Vendor Communication Drafting ──────
    s5_start = time.perf_counter()
    yield {
        "event": "stage",
        "data": StageEvent(
            stage_number=5,
            stage_key="ai_comms",
            stage_name="Executive Reasoning & Vendor Outreach Draft",
            status="running",
            summary=(
                f"Generating audit rationale and tailored email via OpenAI ({openai_model})..."
                if has_key
                else "Generating audit rationale and structured notice (deterministic mode)..."
            ),
        ).model_dump(),
    }

    headline, reasoning, comm, used_llm_comms = await asyncio.to_thread(
        synthesize_reasoning_and_comms,
        submission,
        extracted_docs,
        rule_checks,
        status,
        risk_score,
        risk_tier,
        discrepancies,
        missing_or_expired,
        openai_api_key,
        openai_model,
    )
    used_any_llm = used_llm_comms or any(d.used_llm for d in extracted_docs)
    ai_mode = "openai_live" if used_any_llm else "deterministic_rules_only"

    s5_ms = max(1, int((time.perf_counter() - s5_start) * 1000))
    s5 = StageEvent(
        stage_number=5,
        stage_key="ai_comms",
        stage_name="Executive Reasoning & Vendor Outreach Draft",
        status="completed",
        duration_ms=s5_ms,
        summary=(
            f"Drafted outbound notice '{comm.subject}' via {'OpenAI ' + openai_model if used_llm_comms else 'deterministic template'}."
        ),
        details={"used_llm": used_llm_comms, "recipient": comm.recipient_email},
    )
    stages.append(s5)
    yield {"event": "stage", "data": s5.model_dump()}

    # ── Stage 6: Audit Persistence & ERP Provisioning ────────────────────────
    s6_start = time.perf_counter()
    yield {
        "event": "stage",
        "data": StageEvent(
            stage_number=6,
            stage_key="persistence",
            stage_name="Audit Logging & ERP Provisioning",
            status="running",
            summary="Writing immutable audit record to SQLite and preparing downstream ERP payload...",
        ).model_dump(),
    }

    erp_payload = None
    if status == "APPROVED":
        erp_payload = {
            "erp_action": "CREATE_OR_SYNC_VENDOR",
            "legal_entity_name": submission.legal_entity_name,
            "country": submission.country.upper(),
            "tax_id_normalized": normalize_token(submission.tax_id),
            "payment_currency": submission.payment_currency.upper(),
            "bank_account_masked": mask_account(submission.account_number_or_iban),
            "routing_or_swift": submission.routing_or_swift.upper(),
            "payment_terms": "NET_30",
            "verified_at": created_at,
            "run_id": run_id,
        }

    s6_ms = max(1, int((time.perf_counter() - s6_start) * 1000))
    total_ms = max(1, int((time.perf_counter() - pipeline_start) * 1000))
    s6 = StageEvent(
        stage_number=6,
        stage_key="persistence",
        stage_name="Audit Logging & ERP Provisioning",
        status="completed",
        duration_ms=s6_ms,
        summary=(
            f"Saved run {run_id} and provisioned AP ERP payload."
            if status == "APPROVED"
            else f"Saved immutable audit log {run_id} (status: {status})."
        ),
        details={"run_id": run_id, "erp_provisioned": erp_payload is not None},
    )
    stages.append(s6)

    decision = OnboardingDecision(
        run_id=run_id,
        created_at=created_at,
        status=status,  # type: ignore[arg-type]
        risk_score=risk_score,
        risk_tier=risk_tier,  # type: ignore[arg-type]
        decision_headline=headline,
        executive_reasoning=reasoning,
        discrepancies=discrepancies,
        missing_or_expired_items=missing_or_expired,
        ai_mode=ai_mode,  # type: ignore[arg-type]
        ai_model=openai_model if used_any_llm else None,
        submission=submission,
        extracted_documents=extracted_docs,
        rule_checks=rule_checks,
        communication=comm,
        erp_provisioning_payload=erp_payload,
        stages=stages,
        total_duration_ms=total_ms,
    )
    db.save_run(decision)
    if decision.status == "APPROVED":
        vendor_id = db.register_approved_vendor(decision)
        if decision.erp_provisioning_payload and vendor_id:
            decision.erp_provisioning_payload["vendor_id"] = vendor_id
            db.save_run(decision)

    yield {"event": "stage", "data": s6.model_dump()}
    yield {"event": "decision", "data": decision.model_dump()}


async def run_onboarding_pipeline(
    submission: VendorSubmissionInput,
    attachments: list[tuple[str, bytes, Optional[str]]],
    db: Database,
    openai_api_key: Optional[str] = None,
    openai_model: str = "gpt-4o-mini",
) -> OnboardingDecision:
    """Execute the full onboarding pipeline and return the final OnboardingDecision."""
    final_decision: Optional[OnboardingDecision] = None
    async for evt in stream_onboarding_pipeline(
        submission=submission,
        attachments=attachments,
        db=db,
        openai_api_key=openai_api_key,
        openai_model=openai_model,
    ):
        if evt["event"] == "decision":
            final_decision = OnboardingDecision.model_validate(evt["data"])
    if final_decision is None:
        raise RuntimeError("Onboarding pipeline completed without emitting a decision.")
    return final_decision
