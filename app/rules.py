"""Deterministic compliance, banking checksum, and cross-reference rule engine."""

from __future__ import annotations

import re
from datetime import date
from difflib import SequenceMatcher
from typing import Any, Optional

from app.database import compute_bank_fingerprint, mask_account, normalize_token
from app.models import ExtractedDocument, RuleCheckResult, VendorSubmissionInput

IBAN_LENGTHS: dict[str, int] = {
    "DE": 22,
    "GB": 22,
    "FR": 27,
    "PL": 28,
    "NL": 18,
    "ES": 24,
    "IT": 27,
    "CH": 21,
    "AT": 20,
    "BE": 16,
    "IE": 22,
    "SE": 24,
    "NO": 15,
    "DK": 18,
    "FI": 18,
    "PT": 25,
    "LU": 20,
    "AE": 23,
    "SA": 24,
}

INVALID_US_EIN_PREFIXES = {
    "00", "07", "08", "09", "17", "18", "19", "28", "29",
    "49", "69", "70", "78", "79", "89", "96", "97",
}

FREE_WEBMAIL_DOMAINS = {
    "gmail.com", "yahoo.com", "hotmail.com", "outlook.com",
    "aol.com", "icloud.com", "proton.me", "protonmail.com",
}

LEGAL_SUFFIXES_RE = re.compile(
    r"\b(inc|incorporated|llc|ltd|limited|gmbh|ag|corp|corporation|co|company|"
    r"pvt|private|plc|llp|lp|sp\s*z\s*o\s*o|sa|sas|bv|nv|pte)\b\.?",
    re.IGNORECASE,
)


def normalize_entity_name(name: str) -> str:
    """Normalize an entity name by stripping legal suffixes and punctuation for comparison."""
    cleaned = LEGAL_SUFFIXES_RE.sub("", name.lower())
    cleaned = re.sub(r"[^a-z0-9\s]", " ", cleaned)
    return " ".join(cleaned.split())


def entity_similarity(a: str, b: str) -> float:
    """Compute similarity score [0.0, 1.0] combining SequenceMatcher and token Jaccard."""
    na = normalize_entity_name(a)
    nb = normalize_entity_name(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    seq_ratio = SequenceMatcher(None, na, nb).ratio()
    tokens_a = set(na.split())
    tokens_b = set(nb.split())
    jaccard = len(tokens_a & tokens_b) / max(1, len(tokens_a | tokens_b))
    return round(0.65 * seq_ratio + 0.35 * jaccard, 3)


def extract_domain(value: Optional[str]) -> Optional[str]:
    """Extract lowercase root domain from an email address or website URL."""
    if not value:
        return None
    raw = value.strip().lower()
    if "@" in raw:
        raw = raw.split("@", 1)[1]
    raw = re.sub(r"^https?://", "", raw)
    raw = raw.split("/")[0].split(":")[0]
    if raw.startswith("www."):
        raw = raw[4:]
    return raw or None


def verify_iban_mod97(iban: str) -> tuple[bool, str]:
    """Validate an IBAN using ISO 13616 country length and mod-97 checksum."""
    clean = re.sub(r"\s+", "", iban.upper())
    if len(clean) < 15 or not re.match(r"^[A-Z]{2}\d{2}[A-Z0-9]+$", clean):
        return False, "Does not match ISO 13616 IBAN prefix structure"
    cc = clean[:2]
    expected_len = IBAN_LENGTHS.get(cc)
    if expected_len and len(clean) != expected_len:
        return False, f"Invalid IBAN length for {cc}: got {len(clean)}, expected {expected_len}"
    rearranged = clean[4:] + clean[:4]
    numeric = "".join(str(ord(ch) - 55) if ch.isalpha() else ch for ch in rearranged)
    if int(numeric) % 97 != 1:
        return False, f"IBAN mod-97 checksum failed for {cc}"
    return True, f"Valid {cc} IBAN (ISO 13616 mod-97 checksum passed)"


def verify_aba_routing(routing: str) -> tuple[bool, str]:
    """Validate a 9-digit US ABA routing transit number using the weighted checksum."""
    digits = re.sub(r"\s+", "", routing)
    if not re.match(r"^\d{9}$", digits):
        return False, "US ABA routing number must be exactly 9 digits"
    d = [int(c) for c in digits]
    checksum = 3 * (d[0] + d[3] + d[6]) + 7 * (d[1] + d[4] + d[7]) + (d[2] + d[5] + d[8])
    if checksum % 10 != 0:
        return False, f"ABA routing checksum failed ({digits})"
    return True, f"Valid 9-digit US ABA routing ({digits})"


def verify_australian_abn(abn: str) -> bool:
    """Validate an 11-digit Australian Business Number via ATO mod-89 weights."""
    digits = re.sub(r"\s+", "", abn)
    if not re.match(r"^\d{11}$", digits):
        return False
    weights = [10, 1, 3, 5, 7, 9, 11, 13, 15, 17, 19]
    nums = [int(c) for c in digits]
    nums[0] -= 1
    total = sum(w * n for w, n in zip(weights, nums))
    return total % 89 == 0


def validate_tax_id(country: str, tax_id: str) -> RuleCheckResult:
    """Validate country-specific Tax ID format and structural checksums."""
    cc = country.strip().upper()
    raw = tax_id.strip().upper()
    compact = re.sub(r"[\s-]", "", raw)

    if cc == "US":
        formatted = re.match(r"^(\d{2})-?(\d{7})$", raw)
        if not formatted:
            return RuleCheckResult(
                rule_id="TAX-01",
                rule_name="Country Tax ID Format Validation",
                category="tax_compliance",
                status="FAIL",
                severity="high",
                summary=f"Invalid US EIN format '{tax_id}'",
                evidence="US EIN must follow NN-NNNNNNN (9 digits). Received non-conforming string.",
                recommended_action="Request a valid 9-digit IRS EIN (Form W-9).",
            )
        prefix = formatted.group(1)
        if prefix in INVALID_US_EIN_PREFIXES:
            return RuleCheckResult(
                rule_id="TAX-01",
                rule_name="Country Tax ID Format Validation",
                category="tax_compliance",
                status="FAIL",
                severity="high",
                summary=f"Invalid IRS EIN prefix '{prefix}'",
                evidence=f"Prefix '{prefix}' is unassigned by the IRS for US EINs.",
                recommended_action="Verify vendor's IRS CP-575 notice or signed Form W-9.",
            )
        return RuleCheckResult(
            rule_id="TAX-01",
            rule_name="Country Tax ID Format Validation",
            category="tax_compliance",
            status="PASS",
            severity="low",
            summary=f"Valid US EIN structure ({formatted.group(1)}-{formatted.group(2)})",
            evidence="Matches IRS EIN 9-digit format and valid campus prefix.",
        )

    if cc == "DE":
        if re.match(r"^DE\d{9}$", compact):
            return RuleCheckResult(
                rule_id="TAX-01",
                rule_name="Country Tax ID Format Validation",
                category="tax_compliance",
                status="PASS",
                severity="low",
                summary=f"Valid German USt-IdNr ({compact})",
                evidence="Matches EU/DE VAT schema DE + 9 digits.",
            )
        return RuleCheckResult(
            rule_id="TAX-01",
            rule_name="Country Tax ID Format Validation",
            category="tax_compliance",
            status="FAIL",
            severity="high",
            summary=f"Invalid German VAT ID '{tax_id}'",
            evidence="German USt-IdNr must start with 'DE' followed by 9 digits.",
            recommended_action="Request valid German VAT ID (USt-IdNr) or Handelsregister extract.",
        )

    if cc == "GB":
        if re.match(r"^GB(\d{9}|\d{12}|GD\d{3}|HA\d{3})$", compact) or re.match(r"^\d{8}$", compact):
            return RuleCheckResult(
                rule_id="TAX-01",
                rule_name="Country Tax ID Format Validation",
                category="tax_compliance",
                status="PASS",
                severity="low",
                summary=f"Valid UK Tax/VAT identifier ({compact})",
                evidence="Matches HMRC UK VAT (GB + 9/12 digits) or Companies House CRN.",
            )
        return RuleCheckResult(
            rule_id="TAX-01",
            rule_name="Country Tax ID Format Validation",
            category="tax_compliance",
            status="FAIL",
            severity="high",
            summary=f"Invalid UK VAT / Company Registration '{tax_id}'",
            evidence="Expected GB followed by 9/12 digits or 8-digit Companies House number.",
            recommended_action="Request valid UK VAT registration certificate or CRN.",
        )

    if cc == "IN":
        if re.match(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$", compact):
            state_code = int(compact[:2])
            if 1 <= state_code <= 38:
                return RuleCheckResult(
                    rule_id="TAX-01",
                    rule_name="Country Tax ID Format Validation",
                    category="tax_compliance",
                    status="PASS",
                    severity="low",
                    summary=f"Valid 15-character Indian GSTIN ({compact})",
                    evidence=f"Valid state code {compact[:2]}, embedded PAN {compact[2:12]}, and GSTIN structure.",
                )
        return RuleCheckResult(
            rule_id="TAX-01",
            rule_name="Country Tax ID Format Validation",
            category="tax_compliance",
            status="FAIL",
            severity="high",
            summary=f"Invalid Indian GSTIN '{tax_id}' (length {len(compact)})",
            evidence=(
                "Indian GSTIN must be 15 characters matching ^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$ "
                "(2-digit state + 10-char PAN + entity code + 'Z' + check digit)."
            ),
            recommended_action="Request corrected 15-character GSTIN registration certificate from vendor.",
        )

    if cc == "CA":
        if re.match(r"^\d{9}((RC|RT|RP)\d{4})?$", compact):
            return RuleCheckResult(
                rule_id="TAX-01",
                rule_name="Country Tax ID Format Validation",
                category="tax_compliance",
                status="PASS",
                severity="low",
                summary=f"Valid Canadian Business Number ({compact})",
                evidence="Matches CRA 9-digit BN or 15-character RT/RC program identifier.",
            )
        return RuleCheckResult(
            rule_id="TAX-01",
            rule_name="Country Tax ID Format Validation",
            category="tax_compliance",
            status="FAIL",
            severity="high",
            summary=f"Invalid Canadian BN '{tax_id}'",
            evidence="Expected 9 digits or 9 digits + RC/RT/RP + 4 digits.",
            recommended_action="Request CRA Business Number confirmation.",
        )

    if cc == "SG":
        if re.match(r"^(\d{8}[A-Z]|\d{9}[A-Z]|[TS]\d{2}[A-Z]{2}\d{4}[A-Z])$", compact):
            return RuleCheckResult(
                rule_id="TAX-01",
                rule_name="Country Tax ID Format Validation",
                category="tax_compliance",
                status="PASS",
                severity="low",
                summary=f"Valid Singapore UEN ({compact})",
                evidence="Matches ACRA Singapore UEN schema.",
            )
        return RuleCheckResult(
            rule_id="TAX-01",
            rule_name="Country Tax ID Format Validation",
            category="tax_compliance",
            status="FAIL",
            severity="high",
            summary=f"Invalid Singapore UEN '{tax_id}'",
            evidence="Does not conform to ACRA UEN format.",
            recommended_action="Request ACRA BizFile extract.",
        )

    if cc == "AU":
        if verify_australian_abn(compact):
            return RuleCheckResult(
                rule_id="TAX-01",
                rule_name="Country Tax ID Format Validation",
                category="tax_compliance",
                status="PASS",
                severity="low",
                summary=f"Valid Australian ABN ({compact})",
                evidence="11-digit ABN passed ATO mod-89 checksum.",
            )
        return RuleCheckResult(
            rule_id="TAX-01",
            rule_name="Country Tax ID Format Validation",
            category="tax_compliance",
            status="FAIL",
            severity="high",
            summary=f"Invalid Australian ABN '{tax_id}'",
            evidence="Failed 11-digit ATO mod-89 checksum.",
            recommended_action="Request valid 11-digit ABN from Australian Business Register.",
        )

    if 6 <= len(compact) <= 20 and compact.isalnum():
        return RuleCheckResult(
            rule_id="TAX-01",
            rule_name="Country Tax ID Format Validation",
            category="tax_compliance",
            status="WARN",
            severity="medium",
            summary=f"Unverified regional Tax ID schema for country '{cc}'",
            evidence=f"Tax ID '{compact}' passed generic length check; automated schema not yet configured for {cc}.",
            recommended_action=f"Verify local tax certificate manually for jurisdiction {cc}.",
        )

    return RuleCheckResult(
        rule_id="TAX-01",
        rule_name="Country Tax ID Format Validation",
        category="tax_compliance",
        status="FAIL",
        severity="high",
        summary=f"Malformed Tax ID '{tax_id}' for country '{cc}'",
        evidence="Failed basic alphanumeric structure check.",
        recommended_action="Provide a valid national tax registration identifier.",
    )


def check_banking_integrity(sub: VendorSubmissionInput) -> list[RuleCheckResult]:
    """Validate IBAN/ABA/IFSC/SWIFT syntax, checksums, and cross-border country consistency."""
    results: list[RuleCheckResult] = []
    cc = sub.country.strip().upper()
    acct = re.sub(r"\s+", "", sub.account_number_or_iban.upper())
    routing = re.sub(r"\s+", "", sub.routing_or_swift.upper())
    declared_bank_cc = (sub.bank_country or "").strip().upper()

    is_iban = bool(re.match(r"^[A-Z]{2}\d{2}[A-Z0-9]{10,}$", acct))
    inferred_bank_cc = acct[:2] if is_iban else (declared_bank_cc or None)

    if is_iban:
        ok, msg = verify_iban_mod97(acct)
        results.append(
            RuleCheckResult(
                rule_id="BNK-01",
                rule_name="Account / IBAN Structural Checksum",
                category="banking_fraud",
                status="PASS" if ok else "FAIL",
                severity="low" if ok else "high",
                summary=msg,
                evidence=f"IBAN {mask_account(acct)} evaluated via ISO 13616 mod-97.",
                recommended_action=None if ok else "Request corrected IBAN from vendor's bank confirmation letter.",
            )
        )
    elif cc == "US":
        acct_ok = bool(re.match(r"^\d{6,17}$", acct))
        rt_ok, rt_msg = verify_aba_routing(routing)
        results.append(
            RuleCheckResult(
                rule_id="BNK-01",
                rule_name="US Account & ABA Routing Checksum",
                category="banking_fraud",
                status="PASS" if (acct_ok and rt_ok) else "FAIL",
                severity="low" if (acct_ok and rt_ok) else "high",
                summary=rt_msg if acct_ok else f"Invalid US account number format ({mask_account(acct)})",
                evidence=f"Account {mask_account(acct)}, ABA Routing {routing}.",
                recommended_action=None if (acct_ok and rt_ok) else "Provide valid US checking account and 9-digit ABA routing.",
            )
        )
    elif cc == "IN":
        ifsc_ok = bool(re.match(r"^[A-Z]{4}0[A-Z0-9]{6}$", routing))
        acct_ok = bool(re.match(r"^\d{9,18}$", acct))
        results.append(
            RuleCheckResult(
                rule_id="BNK-01",
                rule_name="India Account & IFSC Format Check",
                category="banking_fraud",
                status="PASS" if (ifsc_ok and acct_ok) else "FAIL",
                severity="low" if (ifsc_ok and acct_ok) else "high",
                summary=(
                    f"Valid Indian IFSC ({routing}) & account ({mask_account(acct)})"
                    if (ifsc_ok and acct_ok)
                    else "Invalid Indian IFSC or bank account format"
                ),
                evidence=f"IFSC: {routing} (11-char RBI schema), Account: {mask_account(acct)}.",
                recommended_action=None if (ifsc_ok and acct_ok) else "Provide valid 11-char IFSC and bank account.",
            )
        )
    else:
        swift_ok = bool(re.match(r"^[A-Z]{4}[A-Z]{2}[A-Z0-9]{2}([A-Z0-9]{3})?$", routing))
        results.append(
            RuleCheckResult(
                rule_id="BNK-01",
                rule_name="Account & Routing / SWIFT Syntax",
                category="banking_fraud",
                status="PASS" if swift_ok else "WARN",
                severity="low" if swift_ok else "medium",
                summary=(
                    f"Valid SWIFT/BIC format ({routing})"
                    if swift_ok
                    else f"Non-standard routing identifier '{routing}'"
                ),
                evidence=f"Account {mask_account(acct)}, Routing {routing}.",
            )
        )

    # Extract SWIFT country code if routing looks like SWIFT/BIC (8 or 11 chars, alpha prefix)
    swift_cc = None
    if re.match(r"^[A-Z]{4}[A-Z]{2}[A-Z0-9]{2}([A-Z0-9]{3})?$", routing):
        swift_cc = routing[4:6]

    effective_bank_cc = inferred_bank_cc or swift_cc or declared_bank_cc
    if effective_bank_cc and effective_bank_cc != cc:
        results.append(
            RuleCheckResult(
                rule_id="BNK-02",
                rule_name="Cross-Border Jurisdiction Consistency",
                category="banking_fraud",
                status="FAIL",
                severity="critical",
                summary=f"Bank jurisdiction ({effective_bank_cc}) mismatches declared vendor country ({cc})",
                evidence=(
                    f"Vendor claims incorporation in {cc} ({sub.tax_id}), yet bank details resolve to "
                    f"country '{effective_bank_cc}' (Account {mask_account(acct)}, Routing {routing})."
                ),
                recommended_action=(
                    f"Block payout setup. Require corporate explanation or domestic {cc} bank account."
                ),
            )
        )
    else:
        results.append(
            RuleCheckResult(
                rule_id="BNK-02",
                rule_name="Cross-Border Jurisdiction Consistency",
                category="banking_fraud",
                status="PASS",
                severity="low",
                summary=f"Bank jurisdiction matches vendor country ({cc})",
                evidence=f"Vendor country {cc} aligns with bank geography ({effective_bank_cc or cc}).",
            )
        )

    return results


def check_domain_authenticity(sub: VendorSubmissionInput) -> RuleCheckResult:
    """Check contact email domain vs declared corporate website and free webmail usage."""
    email_domain = extract_domain(sub.contact_email)
    site_domain = extract_domain(sub.website)

    if not email_domain:
        return RuleCheckResult(
            rule_id="DOM-01",
            rule_name="Corporate Domain & BEC Screening",
            category="banking_fraud",
            status="FAIL",
            severity="high",
            summary="Missing or invalid contact email domain",
            evidence=f"Contact email '{sub.contact_email}' could not be parsed.",
            recommended_action="Provide a valid corporate contact email address.",
        )

    if email_domain in FREE_WEBMAIL_DOMAINS:
        return RuleCheckResult(
            rule_id="DOM-01",
            rule_name="Corporate Domain & BEC Screening",
            category="banking_fraud",
            status="WARN",
            severity="medium",
            summary=f"Free webmail domain '{email_domain}' used for B2B vendor contact",
            evidence=f"Contact email '{sub.contact_email}' uses consumer email instead of corporate domain.",
            recommended_action="Confirm identity via official corporate email domain before enabling ACH/wire.",
        )

    if site_domain and email_domain != site_domain and not email_domain.endswith(f".{site_domain}"):
        sim = SequenceMatcher(None, email_domain, site_domain).ratio()
        is_lookalike = sim >= 0.55
        return RuleCheckResult(
            rule_id="DOM-01",
            rule_name="Corporate Domain & BEC Screening",
            category="banking_fraud",
            status="FAIL",
            severity="critical" if is_lookalike else "high",
            summary=(
                f"Lookalike / mismatched email domain '{email_domain}' vs website '{site_domain}'"
                if is_lookalike
                else f"Contact email domain '{email_domain}' does not match corporate website '{site_domain}'"
            ),
            evidence=(
                f"Submitted website is '{site_domain}', but contact email '{sub.contact_email}' originates "
                f"from '{email_domain}' (similarity {sim:.2f}) — classic Business Email Compromise indicator."
            ),
            recommended_action=f"Verify out-of-band via an @{site_domain} officer before onboarding.",
        )

    return RuleCheckResult(
        rule_id="DOM-01",
        rule_name="Corporate Domain & BEC Screening",
        category="banking_fraud",
        status="PASS",
        severity="low",
        summary=f"Corporate email domain verified ({email_domain})",
        evidence=(
            f"Contact email '{sub.contact_email}' aligns with declared website '{site_domain}'."
            if site_domain
            else f"Contact uses corporate domain '{email_domain}'."
        ),
    )


def check_registry_collisions(
    sub: VendorSubmissionInput,
    approved_vendors: list[dict[str, Any]],
) -> list[RuleCheckResult]:
    """Detect duplicate bank accounts or duplicate Tax IDs shared across distinct legal entities."""
    results: list[RuleCheckResult] = []
    submitted_fp = compute_bank_fingerprint(sub.routing_or_swift, sub.account_number_or_iban)
    submitted_tax = normalize_token(sub.tax_id)
    submitted_entity_norm = normalize_entity_name(sub.legal_entity_name)

    bank_collision = None
    tax_collision = None
    for v in approved_vendors:
        existing_norm = normalize_entity_name(v["legal_entity_name"])
        if existing_norm == submitted_entity_norm:
            continue
        if v["bank_fingerprint"] == submitted_fp:
            bank_collision = v
        if v["tax_id_norm"] == submitted_tax:
            tax_collision = v

    if bank_collision:
        results.append(
            RuleCheckResult(
                rule_id="DUP-01",
                rule_name="Duplicate Bank Account Collision",
                category="banking_fraud",
                status="FAIL",
                severity="critical",
                summary=(
                    f"Bank account already registered to existing vendor '{bank_collision['legal_entity_name']}'"
                ),
                evidence=(
                    f"SHA-256 bank fingerprint matches active vendor {bank_collision['vendor_id']} "
                    f"({bank_collision['legal_entity_name']}, {bank_collision['bank_account_masked']})."
                ),
                recommended_action=(
                    "Reject/Freeze onboarding and escalate to Procurement Fraud Review for shared beneficiary account."
                ),
            )
        )
    else:
        results.append(
            RuleCheckResult(
                rule_id="DUP-01",
                rule_name="Duplicate Bank Account Collision",
                category="banking_fraud",
                status="PASS",
                severity="low",
                summary="Bank account fingerprint is unique across active vendor registry",
                evidence=f"Checked against {len(approved_vendors)} active vendors; zero collisions.",
            )
        )

    if tax_collision:
        results.append(
            RuleCheckResult(
                rule_id="DUP-02",
                rule_name="Duplicate Tax ID Registry Check",
                category="tax_compliance",
                status="FAIL",
                severity="high",
                summary=f"Tax ID matches existing vendor '{tax_collision['legal_entity_name']}'",
                evidence=(
                    f"Normalized Tax ID '{submitted_tax}' already belongs to {tax_collision['vendor_id']}."
                ),
                recommended_action="Confirm whether this is a subsidiary or duplicate submission.",
            )
        )

    return results


GENERIC_ENTITY_WORDS = {
    "global", "group", "services", "solutions", "logistics", "advisory",
    "trading", "data", "cloud", "systems", "analytics", "holdings",
    "international", "capital", "energy", "supply", "consulting",
    "partners", "enterprise", "digital", "tech", "clearing",
}


def screen_watchlist(
    sub: VendorSubmissionInput,
    watchlist: list[dict[str, Any]],
) -> RuleCheckResult:
    """Fuzzy screen vendor names against sanctions and restricted entity lists."""
    candidates = [sub.legal_entity_name, sub.vendor_name]
    if sub.dba_name:
        candidates.append(sub.dba_name)

    best_score = 0.0
    best_entry: Optional[dict[str, Any]] = None

    for entry in watchlist:
        entry_tokens = {
            t
            for t in normalize_entity_name(entry["entity_name"]).split()
            if len(t) >= 5 and t not in GENERIC_ENTITY_WORDS
        }
        for cand in candidates:
            score = entity_similarity(cand, entry["entity_name"])
            cand_tokens = {
                t
                for t in normalize_entity_name(cand).split()
                if len(t) >= 5 and t not in GENERIC_ENTITY_WORDS
            }
            if cand_tokens & entry_tokens:
                score = max(score, 0.72)
            if score > best_score:
                best_score = score
                best_entry = entry

    if best_entry and best_score >= 0.90:
        return RuleCheckResult(
            rule_id="SAN-01",
            rule_name="Sanctions & Watchlist Screening",
            category="watchlist",
            status="FAIL",
            severity="critical",
            summary=f"High-confidence watchlist hit: {best_entry['entity_name']} (score {best_score:.2f})",
            evidence=f"Matched {best_entry['entry_id']} on {best_entry['list_source']}: {best_entry['reason']}",
            recommended_action="Mandatory compliance block. Do not onboard or remit funds.",
        )

    if best_entry and best_score >= 0.55:
        return RuleCheckResult(
            rule_id="SAN-01",
            rule_name="Sanctions & Watchlist Screening",
            category="watchlist",
            status="WARN",
            severity="medium",
            summary=(
                f"Fuzzy watchlist alert: '{best_entry['entity_name']}' (similarity {best_score:.2f})"
            ),
            evidence=(
                f"Submitted entity shares naming tokens with {best_entry['entry_id']} "
                f"({best_entry['list_source']} — {best_entry['sector']}, {best_entry['country']}). "
                "Requires disambiguation."
            ),
            recommended_action="Route to Compliance Officer for false-positive clearance sign-off.",
        )

    return RuleCheckResult(
        rule_id="SAN-01",
        rule_name="Sanctions & Watchlist Screening",
        category="watchlist",
        status="PASS",
        severity="low",
        summary="No sanctions or restricted watchlist matches found",
        evidence=f"Screened against {len(watchlist)} restricted entities (max similarity {best_score:.2f}).",
    )


def evaluate_documents_and_cross_reference(
    sub: VendorSubmissionInput,
    docs: list[ExtractedDocument],
    today: Optional[date] = None,
) -> list[RuleCheckResult]:
    """Check document completeness, wrong attachments, expiry dates, and cross-field consistency."""
    eval_date = today or date.today()
    results: list[RuleCheckResult] = []
    doc_types = {d.detected_doc_type for d in docs}

    # 1. Misfiled / wrong document detection
    misfiled = [d for d in docs if d.detected_doc_type == "invoice_misfiled"]
    if misfiled:
        names = ", ".join(d.filename for d in misfiled)
        results.append(
            RuleCheckResult(
                rule_id="DOC-01",
                rule_name="Attachment Type Classification",
                category="completeness",
                status="FAIL",
                severity="medium",
                summary=f"Wrong document attached: invoice uploaded instead of onboarding doc ({names})",
                evidence=(
                    f"Extracted content from {names} is a commercial invoice rather than a tax form, "
                    "bank letter, or compliance certificate."
                ),
                recommended_action=f"Replace {names} with the required official tax registration (W-9 / Tax Cert).",
            )
        )

    # 2. Mandatory Document Completeness
    missing: list[str] = []
    if not ({"w9_tax_cert", "incorporation_cert"} & doc_types):
        missing.append("Tax Registration / Incorporation Certificate (e.g., W-9, VAT Cert, or COI)")
    if "bank_letter" not in doc_types:
        missing.append("Official Bank Account Verification Letter / Voided Check")
    if "coi_insurance" not in doc_types:
        missing.append("Current Certificate of Insurance (COI)")

    if missing:
        results.append(
            RuleCheckResult(
                rule_id="DOC-02",
                rule_name="Required Onboarding Documents",
                category="completeness",
                status="FAIL",
                severity="medium",
                summary=f"Missing {len(missing)} required onboarding document(s)",
                evidence="Missing: " + "; ".join(missing),
                recommended_action="Request missing documents from vendor before payment enablement.",
            )
        )
    else:
        results.append(
            RuleCheckResult(
                rule_id="DOC-02",
                rule_name="Required Onboarding Documents",
                category="completeness",
                status="PASS",
                severity="low",
                summary="All baseline tax, banking, and insurance documents attached",
                evidence=f"Verified {len(docs)} documents covering tax, banking, and insurance.",
            )
        )

    # 3. Tiered Enterprise Spend Compliance Check (>=$100,000 requires SOC 2 / ISO 27001)
    if sub.annual_contract_value_usd >= 100_000:
        if "soc2_compliance" in doc_types:
            results.append(
                RuleCheckResult(
                    rule_id="CMP-01",
                    rule_name="Enterprise Spend Security Compliance (>= $100k)",
                    category="compliance_tier",
                    status="PASS",
                    severity="low",
                    summary="SOC 2 / ISO 27001 attestation provided for enterprise tier",
                    evidence=f"Contract value ${sub.annual_contract_value_usd:,.0f}/yr satisfied.",
                )
            )
        else:
            results.append(
                RuleCheckResult(
                    rule_id="CMP-01",
                    rule_name="Enterprise Spend Security Compliance (>= $100k)",
                    category="compliance_tier",
                    status="FAIL",
                    severity="medium",
                    summary=(
                        f"Missing SOC 2 Type II / ISO 27001 certificate for ${sub.annual_contract_value_usd:,.0f}/yr tier"
                    ),
                    evidence=(
                        "Procurement policy requires verified security attestation for vendors >= $100,000/yr."
                    ),
                    recommended_action="Request current SOC 2 Type II report or ISO 27001 certificate.",
                )
            )

    # 4. Document Expiration Check (only applies to expiring compliance certs like COI / SOC2)
    expired_msgs: list[str] = []
    for d in docs:
        if d.detected_doc_type not in {"coi_insurance", "soc2_compliance"}:
            continue
        if d.extracted_expiry_date:
            try:
                exp = date.fromisoformat(d.extracted_expiry_date[:10])
                if exp < eval_date:
                    days_ago = (eval_date - exp).days
                    expired_msgs.append(f"{d.filename} expired {d.extracted_expiry_date} ({days_ago} days ago)")
            except ValueError:
                pass
    if expired_msgs:
        results.append(
            RuleCheckResult(
                rule_id="DOC-03",
                rule_name="Document Expiration Verification",
                category="completeness",
                status="FAIL",
                severity="medium",
                summary="One or more compliance certificates are expired",
                evidence="; ".join(expired_msgs),
                recommended_action="Request renewed, active certificate with future expiration date.",
            )
        )
    elif docs:
        results.append(
            RuleCheckResult(
                rule_id="DOC-03",
                rule_name="Document Expiration Verification",
                category="completeness",
                status="PASS",
                severity="low",
                summary="All dated documents are currently active and unexpired",
                evidence=f"Evaluated against {eval_date.isoformat()}.",
            )
        )

    # 5. Cross-Reference: Submission Legal Name / DBA vs Form Bank Holder vs Extracted Bank Letter Holder
    results.extend(_cross_reference_entities_and_ids(sub, docs))
    return results


def _cross_reference_entities_and_ids(
    sub: VendorSubmissionInput,
    docs: list[ExtractedDocument],
) -> list[RuleCheckResult]:
    results: list[RuleCheckResult] = []
    sub_legal = sub.legal_entity_name
    sub_trade = sub.dba_name or sub.vendor_name
    sub_holder = sub.bank_account_holder

    # Compare form legal name vs form bank account holder
    holder_vs_legal = entity_similarity(sub_legal, sub_holder)
    holder_vs_trade = entity_similarity(sub_trade, sub_holder)
    legal_vs_trade = entity_similarity(sub_legal, sub_trade)

    if holder_vs_legal < 0.72:
        # Check if trade name explains anything or if DBA documentation exists
        results.append(
            RuleCheckResult(
                rule_id="XREF-01",
                rule_name="Submission Name vs Bank Beneficiary Match",
                category="cross_reference",
                status="FAIL",
                severity="critical",
                summary=(
                    f"Bank account holder '{sub_holder}' does not match legal entity '{sub_legal}'"
                ),
                evidence=f"Normalized entity similarity is {holder_vs_legal:.2f}.",
                recommended_action="Verify beneficiary ownership or reject third-party diversion.",
            )
        )
    elif legal_vs_trade < 0.55 and holder_vs_trade < 0.55:
        results.append(
            RuleCheckResult(
                rule_id="XREF-01",
                rule_name="Vendor Trade Name / DBA Resolution",
                category="cross_reference",
                status="WARN",
                severity="medium",
                summary=(
                    f"Trade name '{sub_trade}' differs from legal entity & bank holder '{sub_legal}'"
                ),
                evidence=(
                    f"Vendor submitted under '{sub_trade}', while legal entity & bank account are '{sub_legal}'. "
                    "Likely DBA/subsidiary relationship requiring proof."
                ),
                recommended_action="Request DBA / Fictitious Business Name certificate linking trade name to legal entity.",
            )
        )
    else:
        results.append(
            RuleCheckResult(
                rule_id="XREF-01",
                rule_name="Submission Name vs Bank Beneficiary Match",
                category="cross_reference",
                status="PASS",
                severity="low",
                summary=f"Legal name and bank beneficiary align ('{sub_holder}')",
                evidence=f"Normalized similarity score {holder_vs_legal:.2f}.",
            )
        )

    # Cross-check extracted bank letter & tax document fields against submission
    doc_mismatches: list[str] = []
    for d in docs:
        if d.detected_doc_type == "invoice_misfiled":
            continue
        if d.extracted_account_holder:
            sim_holder = entity_similarity(d.extracted_account_holder, sub_legal)
            if sim_holder < 0.65:
                doc_mismatches.append(
                    f"{d.filename} lists beneficiary '{d.extracted_account_holder}' "
                    f"(submitted legal entity: '{sub_legal}', similarity {sim_holder:.2f})"
                )
        if d.extracted_iban_or_account:
            if normalize_token(d.extracted_iban_or_account) != normalize_token(sub.account_number_or_iban):
                doc_mismatches.append(
                    f"{d.filename} account {mask_account(d.extracted_iban_or_account)} differs from "
                    f"submitted {mask_account(sub.account_number_or_iban)}"
                )
        if d.extracted_tax_id:
            if normalize_token(d.extracted_tax_id) != normalize_token(sub.tax_id):
                doc_mismatches.append(
                    f"{d.filename} Tax ID '{d.extracted_tax_id}' differs from submitted '{sub.tax_id}'"
                )
        if d.extracted_bank_country and d.extracted_bank_country.upper() != sub.country.upper():
            doc_mismatches.append(
                f"{d.filename} bank country '{d.extracted_bank_country}' mismatches vendor country '{sub.country}'"
            )

    if doc_mismatches:
        results.append(
            RuleCheckResult(
                rule_id="XREF-02",
                rule_name="Document-to-Form Field Cross-Reference",
                category="cross_reference",
                status="FAIL",
                severity="critical",
                summary=f"Detected {len(doc_mismatches)} document-to-submission discrepancy(ies)",
                evidence=" | ".join(doc_mismatches),
                recommended_action="Do not approve payout details until documentary discrepancies are resolved.",
            )
        )
    elif docs:
        results.append(
            RuleCheckResult(
                rule_id="XREF-02",
                rule_name="Document-to-Form Field Cross-Reference",
                category="cross_reference",
                status="PASS",
                severity="low",
                summary="Extracted document entities, Tax IDs, and bank accounts match submission form",
                evidence=f"Cross-verified {len(docs)} uploaded document(s) against intake payload.",
            )
        )

    return results
