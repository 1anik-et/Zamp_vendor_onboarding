"""Unit tests for deterministic tax ID, banking checksum, domain, and watchlist rules."""

from __future__ import annotations

from app.models import VendorSubmissionInput
from app.rules import (
    check_banking_integrity,
    check_domain_authenticity,
    screen_watchlist,
    validate_tax_id,
    verify_aba_routing,
    verify_australian_abn,
    verify_iban_mod97,
)


def _base_submission(**overrides) -> VendorSubmissionInput:
    data = {
        "vendor_name": "Acme Cloud",
        "legal_entity_name": "Acme Cloud Inc.",
        "country": "US",
        "tax_id": "84-2910452",
        "contact_name": "Jane Doe",
        "contact_email": "ap@acmecloud.io",
        "website": "https://acmecloud.io",
        "annual_contract_value_usd": 45000.0,
        "payment_currency": "USD",
        "bank_account_holder": "Acme Cloud Inc.",
        "bank_name": "JPMorgan Chase",
        "bank_country": "US",
        "account_number_or_iban": "409281746519",
        "routing_or_swift": "021000021",
    }
    data.update(overrides)
    return VendorSubmissionInput(**data)


def test_tax_id_country_validators():
    assert validate_tax_id("US", "84-2910452").status == "PASS"
    assert validate_tax_id("US", "07-1234567").status == "FAIL"  # invalid IRS prefix
    assert validate_tax_id("DE", "DE294810592").status == "PASS"
    assert validate_tax_id("DE", "DE29481059").status == "FAIL"
    assert validate_tax_id("GB", "GB394810294").status == "PASS"
    assert validate_tax_id("IN", "27AAACR5055K1Z7").status == "PASS"
    assert validate_tax_id("IN", "27ABCDE1234F1Z").status == "FAIL"  # 14 chars missing check digit
    assert verify_australian_abn("51824753556") is True
    assert verify_australian_abn("51824753557") is False


def test_banking_checksums_and_cross_border():
    ok_pl, _ = verify_iban_mod97("PL61109010140000071219812874")
    ok_gb, _ = verify_iban_mod97("GB29NWBK60161331926819")
    bad_gb, _ = verify_iban_mod97("GB29NWBK60161331926818")
    assert ok_pl is True
    assert ok_gb is True
    assert bad_gb is False

    assert verify_aba_routing("021000021")[0] is True
    assert verify_aba_routing("121000358")[0] is True
    assert verify_aba_routing("021000022")[0] is False

    sub_cross = _base_submission(
        country="DE",
        tax_id="DE294810592",
        bank_country="PL",
        account_number_or_iban="PL61109010140000071219812874",
        routing_or_swift="WBKPPLPP",
    )
    results = {r.rule_id: r for r in check_banking_integrity(sub_cross)}
    assert results["BNK-01"].status == "PASS"
    assert results["BNK-02"].status == "FAIL"
    assert results["BNK-02"].severity == "critical"


def test_domain_lookalike_detection():
    sub_ok = _base_submission(website="https://www.apexcloud.io", contact_email="billing@apexcloud.io")
    assert check_domain_authenticity(sub_ok).status == "PASS"

    sub_bec = _base_submission(
        website="https://nordicsupply.de",
        contact_email="billing@nordic-supply-payments.com",
    )
    res = check_domain_authenticity(sub_bec)
    assert res.status == "FAIL"
    assert res.severity == "critical"


def test_watchlist_fuzzy_screening():
    watchlist = [
        {
            "entry_id": "WL-401",
            "entity_name": "Meridian Maritime Trading Ltd.",
            "country": "PA",
            "list_source": "OFAC SDN",
            "sector": "Maritime Shipping",
            "reason": "Sanctioned cargo",
        }
    ]
    sub_warn = _base_submission(
        vendor_name="Meridian Global Advisory",
        legal_entity_name="Meridian Global Advisory Ltd.",
    )
    warn_res = screen_watchlist(sub_warn, watchlist)
    assert warn_res.status == "WARN"

    sub_clean = _base_submission(
        vendor_name="Apex Cloud Infrastructure",
        legal_entity_name="Apex Cloud Infrastructure Inc.",
    )
    assert screen_watchlist(sub_clean, watchlist).status == "PASS"
