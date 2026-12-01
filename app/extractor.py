"""Document ingestion and structured field extraction via pypdf, Pillow, and OpenAI Vision/Text."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
import re
from typing import Any, Optional

from openai import OpenAI
from PIL import Image
from pypdf import PdfReader

from app.models import ExtractedDocument

logger = logging.getLogger(__name__)

EXTRACTION_SCHEMA: dict[str, Any] = {
    "type": "json_schema",
    "json_schema": {
        "name": "vendor_document_extraction",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "detected_doc_type": {
                    "type": "string",
                    "enum": [
                        "w9_tax_cert",
                        "bank_letter",
                        "coi_insurance",
                        "soc2_compliance",
                        "incorporation_cert",
                        "invoice_misfiled",
                        "unknown",
                    ],
                },
                "extracted_legal_name": {"type": ["string", "null"]},
                "extracted_tax_id": {"type": ["string", "null"]},
                "extracted_account_holder": {"type": ["string", "null"]},
                "extracted_iban_or_account": {"type": ["string", "null"]},
                "extracted_routing_or_swift": {"type": ["string", "null"]},
                "extracted_bank_country": {"type": ["string", "null"]},
                "extracted_expiry_date": {"type": ["string", "null"]},
                "extracted_issuing_country": {"type": ["string", "null"]},
                "confidence": {"type": "number"},
                "extraction_notes": {"type": "string"},
            },
            "required": [
                "detected_doc_type",
                "extracted_legal_name",
                "extracted_tax_id",
                "extracted_account_holder",
                "extracted_iban_or_account",
                "extracted_routing_or_swift",
                "extracted_bank_country",
                "extracted_expiry_date",
                "extracted_issuing_country",
                "confidence",
                "extraction_notes",
            ],
            "additionalProperties": False,
        },
    },
}

EXTRACTION_SYSTEM_PROMPT = (
    "You are an expert KYB & Vendor Compliance Document Extractor. "
    "Analyze the attached vendor document carefully and extract structured compliance fields.\n"
    "Rules:\n"
    "- Classify detected_doc_type accurately. If the document is a commercial invoice or bill "
    "rather than a tax registration, bank letter, insurance COI, SOC 2 report, or incorporation "
    "certificate, classify it as 'invoice_misfiled'.\n"
    "- Normalize ISO country codes to 2 uppercase letters (e.g., US, DE, GB, IN, PL).\n"
    "- Normalize extracted_expiry_date to YYYY-MM-DD ONLY for documents that expire (e.g., COI/insurance or SOC 2). "
    "NEVER treat a W-9 signature date, effective date, or issue date as an expiration date (return null).\n"
    "- Only extract fields explicitly stated in the document; return null for missing fields.\n"
    "- Provide a concise extraction_notes summary and confidence score between 0.0 and 1.0."
)


def _guess_media_type(filename: str, content_type: Optional[str]) -> str:
    lower = filename.lower()
    if lower.endswith(".pdf"):
        return "application/pdf"
    if lower.endswith(".png"):
        return "image/png"
    if lower.endswith((".jpg", ".jpeg")):
        return "image/jpeg"
    if lower.endswith(".webp"):
        return "image/webp"
    if lower.endswith(".json"):
        return "application/json"
    if lower.endswith(".txt"):
        return "text/plain"
    return content_type or "application/octet-stream"


def _openai_extract_text(
    filename: str,
    text: str,
    api_key: str,
    model: str,
) -> Optional[dict[str, Any]]:
    try:
        client = OpenAI(api_key=api_key.strip())
        resp = client.chat.completions.create(
            model=model,
            temperature=0.0,
            response_format=EXTRACTION_SCHEMA,
            messages=[
                {"role": "system", "content": EXTRACTION_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": f"Filename: {filename}\n\nDocument Text:\n{text[:12000]}",
                },
            ],
        )
        return json.loads(resp.choices[0].message.content or "{}")
    except Exception as exc:
        logger.warning("OpenAI text extraction failed for %s: %s", filename, exc)
        return None


def _openai_extract_image(
    filename: str,
    image_bytes: bytes,
    media_type: str,
    api_key: str,
    model: str,
) -> Optional[dict[str, Any]]:
    try:
        b64 = base64.b64encode(image_bytes).decode("ascii")
        client = OpenAI(api_key=api_key.strip())
        resp = client.chat.completions.create(
            model=model,
            temperature=0.0,
            response_format=EXTRACTION_SCHEMA,
            messages=[
                {"role": "system", "content": EXTRACTION_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": f"Filename: {filename}. Extract all visible vendor compliance fields from this scan.",
                        },
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:{media_type};base64,{b64}", "detail": "high"},
                        },
                    ],
                },
            ],
        )
        return json.loads(resp.choices[0].message.content or "{}")
    except Exception as exc:
        logger.warning("OpenAI Vision extraction failed for %s: %s", filename, exc)
        return None


def _find_field(text: str, patterns: list[str]) -> Optional[str]:
    for pat in patterns:
        m = re.search(pat, text, flags=re.IGNORECASE | re.MULTILINE)
        if m:
            val = " ".join(m.group(1).strip().split())
            if val:
                return val
    return None


def _deterministic_parse_text(filename: str, text: str) -> dict[str, Any]:
    """Extract fields directly from parsed PDF/text content without an LLM."""
    upper = text.upper()
    detected = "unknown"
    if "COMMERCIAL INVOICE" in upper or ("INVOICE NUMBER" in upper and "AMOUNT DUE" in upper):
        detected = "invoice_misfiled"
    elif "SOC 2" in upper or "SOC2" in upper or "ISO 27001" in upper or "ISO/IEC 27001" in upper:
        detected = "soc2_compliance"
    elif "INSURANCE" in upper or "POLICY NUMBER" in upper or "INSURED ENTITY" in upper:
        detected = "coi_insurance"
    elif "IBAN" in upper or "ABA ROUTING" in upper or "IFSC" in upper or "ACCOUNT VERIFICATION" in upper or "ACCOUNT OWNERSHIP" in upper or "CANCELLED CHEQUE" in upper:
        detected = "bank_letter"
    elif "FORM W-9" in upper or "TAXPAYER" in upper or "GSTIN" in upper or "VAT" in upper:
        detected = "w9_tax_cert"
    elif "CERTIFICATE OF INCORPORATION" in upper:
        detected = "incorporation_cert"

    legal_name = _find_field(
        text,
        [
            r"(?:Legal Entity Name|Legal Name \(Line 1\)|Legal Name|Insured Entity)\s*:\s*(.+)",
        ],
    )
    account_holder = _find_field(
        text,
        [
            r"(?:Account Holder / Beneficiary|Account Beneficiary Name|Legal Account Holder|Account Beneficiary|Account Holder)\s*:\s*(.+)",
        ],
    )
    tax_id = _find_field(
        text,
        [
            r"(?:Employer Identification Number \(EIN\)|USt-IdNr \(VAT ID\)|GSTIN Stated|UK VAT Number|VAT Number|Tax ID|EIN)\s*:\s*([A-Z0-9-]+)",
        ],
    )
    iban_or_acct = _find_field(
        text,
        [
            r"(?:IBAN|Account Number)\s*:\s*([A-Z0-9 ]+)",
        ],
    )
    routing = _find_field(
        text,
        [
            r"(?:ABA Routing Number|SWIFT / BIC|IFSC Code|Routing Number)\s*:\s*([A-Z0-9]+)",
        ],
    )
    bank_country = _find_field(
        text,
        [
            r"Bank Country\s*:\s*([A-Z]{2})\b",
        ],
    )
    issuing_country = _find_field(
        text,
        [
            r"(?:Country of Incorporation|Country|Registration Country)\s*:\s*(?:[A-Za-z ]*\()?([A-Z]{2})\)?",
        ],
    )
    expiry_date = _find_field(
        text,
        [
            r"Expiration Date\s*:\s*(\d{4}-\d{2}-\d{2})",
        ],
    )

    notes = (
        f"Deterministic pypdf text parse on {filename} ({len(text.strip())} chars extracted)."
        if detected != "invoice_misfiled"
        else f"Detected misfiled commercial invoice inside {filename} instead of compliance form."
    )
    return {
        "detected_doc_type": detected,
        "extracted_legal_name": legal_name,
        "extracted_tax_id": tax_id,
        "extracted_account_holder": account_holder,
        "extracted_iban_or_account": iban_or_acct,
        "extracted_routing_or_swift": routing,
        "extracted_bank_country": bank_country,
        "extracted_expiry_date": expiry_date,
        "extracted_issuing_country": issuing_country,
        "confidence": 0.88 if (legal_name or account_holder or iban_or_acct or tax_id) else 0.55,
        "extraction_notes": notes,
    }


def extract_document(
    filename: str,
    content: bytes,
    content_type: Optional[str] = None,
    openai_api_key: Optional[str] = None,
    openai_model: str = "gpt-4o-mini",
) -> ExtractedDocument:
    """Ingest a PDF, image, or text attachment and return structured extracted fields."""
    sha256 = hashlib.sha256(content).hexdigest()
    media_type = _guess_media_type(filename, content_type)
    file_size = len(content)
    has_key = bool(openai_api_key and openai_api_key.strip())

    # 1. PDF ingestion path
    if media_type == "application/pdf":
        text = ""
        embedded_images: list[tuple[bytes, str]] = []
        try:
            reader = PdfReader(io.BytesIO(content))
            text = "\n".join((page.extract_text() or "") for page in reader.pages)
            if len(text.strip()) < 40:
                for page in reader.pages[:2]:
                    for img in getattr(page, "images", []):
                        ext = (img.name or "").lower()
                        mt = "image/png" if ext.endswith(".png") else "image/jpeg"
                        embedded_images.append((img.data, mt))
                        break
        except Exception as exc:
            logger.warning("PDF parse failed for %s: %s", filename, exc)
            return ExtractedDocument(
                filename=filename,
                file_size_bytes=file_size,
                sha256=sha256,
                media_type=media_type,
                ingestion_method="pdf_text",
                detected_doc_type="unknown",
                raw_text_snippet="",
                extraction_notes=f"Failed to parse PDF container: {exc}",
                confidence=0.0,
                used_llm=False,
            )

        if len(text.strip()) >= 40:
            if has_key:
                llm_data = _openai_extract_text(filename, text, openai_api_key or "", openai_model)
                if llm_data:
                    return ExtractedDocument(
                        filename=filename,
                        file_size_bytes=file_size,
                        sha256=sha256,
                        media_type=media_type,
                        ingestion_method="pdf_text",
                        raw_text_snippet=text.strip()[:500],
                        used_llm=True,
                        **llm_data,
                    )
            det_data = _deterministic_parse_text(filename, text)
            return ExtractedDocument(
                filename=filename,
                file_size_bytes=file_size,
                sha256=sha256,
                media_type=media_type,
                ingestion_method="pdf_text",
                raw_text_snippet=text.strip()[:500],
                used_llm=False,
                **det_data,
            )

        # Scanned PDF fallback
        if embedded_images and has_key:
            img_bytes, img_mt = embedded_images[0]
            llm_data = _openai_extract_image(filename, img_bytes, img_mt, openai_api_key or "", openai_model)
            if llm_data:
                return ExtractedDocument(
                    filename=filename,
                    file_size_bytes=file_size,
                    sha256=sha256,
                    media_type=media_type,
                    ingestion_method="pdf_vision_ocr",
                    raw_text_snippet="[Extracted from embedded scanned PDF image via OpenAI Vision]",
                    used_llm=True,
                    **llm_data,
                )

        return ExtractedDocument(
            filename=filename,
            file_size_bytes=file_size,
            sha256=sha256,
            media_type=media_type,
            ingestion_method="pdf_vision_ocr",
            detected_doc_type="unknown",
            raw_text_snippet="",
            extraction_notes=(
                "Scanned PDF has no selectable text layer. Configure an OpenAI API key to run Vision OCR."
            ),
            confidence=0.0,
            used_llm=False,
        )

    # 2. Image ingestion path (PNG / JPG / WEBP)
    if media_type.startswith("image/"):
        try:
            with Image.open(io.BytesIO(content)) as im:
                dimensions = f"{im.width}x{im.height} {im.format}"
        except Exception as exc:
            return ExtractedDocument(
                filename=filename,
                file_size_bytes=file_size,
                sha256=sha256,
                media_type=media_type,
                ingestion_method="image_vision_ocr",
                detected_doc_type="unknown",
                extraction_notes=f"Invalid image file: {exc}",
                confidence=0.0,
                used_llm=False,
            )

        if has_key:
            llm_data = _openai_extract_image(filename, content, media_type, openai_api_key or "", openai_model)
            if llm_data:
                return ExtractedDocument(
                    filename=filename,
                    file_size_bytes=file_size,
                    sha256=sha256,
                    media_type=media_type,
                    ingestion_method="image_vision_ocr",
                    raw_text_snippet=f"[Scanned image {dimensions} analyzed via OpenAI Vision OCR]",
                    used_llm=True,
                    **llm_data,
                )

        return ExtractedDocument(
            filename=filename,
            file_size_bytes=file_size,
            sha256=sha256,
            media_type=media_type,
            ingestion_method="image_vision_ocr",
            detected_doc_type="unknown",
            raw_text_snippet=f"[Scanned image {dimensions} — Vision OCR requires OpenAI API key]",
            extraction_notes=(
                f"Scanned image ({dimensions}) contains no selectable text. Add your OpenAI API key in AI Settings to extract fields via Vision OCR."
            ),
            confidence=0.0,
            used_llm=False,
        )

    # 3. Plain text / JSON attachment
    decoded = content.decode("utf-8", errors="replace")
    if has_key:
        llm_data = _openai_extract_text(filename, decoded, openai_api_key or "", openai_model)
        if llm_data:
            return ExtractedDocument(
                filename=filename,
                file_size_bytes=file_size,
                sha256=sha256,
                media_type=media_type,
                ingestion_method="text_plain",
                raw_text_snippet=decoded[:500],
                used_llm=True,
                **llm_data,
            )
    det_data = _deterministic_parse_text(filename, decoded)
    return ExtractedDocument(
        filename=filename,
        file_size_bytes=file_size,
        sha256=sha256,
        media_type=media_type,
        ingestion_method="text_plain",
        raw_text_snippet=decoded[:500],
        used_llm=False,
        **det_data,
    )


if __name__ == "__main__":
    import os
    import sys
    from pathlib import Path

    sample_root = Path(__file__).resolve().parent.parent / "sample_data"
    test_files = [
        sample_root / "happy_path_apex" / "W9_Apex_Cloud_Inc.pdf",
        sample_root / "happy_path_apex" / "Bank_Verification_Apex_Cloud.pdf",
        sample_root / "edge_dba_misfiled_brightpath" / "Tax_Document_Upload.pdf",
        sample_root / "edge_scanned_tier_watchlist_meridian" / "Meridian_Cert_Scan.png",
    ]

    api_key = os.getenv("OPENAI_API_KEY", "").strip() or None
    print(f"--- Running extractor.py directly (OpenAI API Key: {'Configured' if api_key else 'None (deterministic fallback)'}) ---")

    for fpath in test_files:
        if not fpath.exists():
            print(f"Skipping {fpath.name} (not found)")
            continue
        print(f"\n[Testing Extraction]: {fpath.name}")
        doc = extract_document(
            filename=fpath.name,
            content=fpath.read_bytes(),
            openai_api_key=api_key,
        )
        print(f"  Detected Type:   {doc.detected_doc_type}")
        print(f"  Ingestion Method:{doc.ingestion_method}")
        print(f"  Legal Name:      {doc.extracted_legal_name}")
        print(f"  Tax ID:          {doc.extracted_tax_id}")
        print(f"  Account Holder:  {doc.extracted_account_holder}")
        print(f"  Account / IBAN:  {doc.extracted_iban_or_account}")
        print(f"  Routing / SWIFT: {doc.extracted_routing_or_swift}")
        print(f"  Expiry Date:     {doc.extracted_expiry_date}")
        print(f"  Confidence:      {doc.confidence}")
        print(f"  Notes:           {doc.extraction_notes}")

