"""Generate realistic vendor onboarding test bundles (PDFs, scanned PNG, and JSON manifests)."""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

from fpdf import FPDF
from PIL import Image, ImageDraw, ImageFilter, ImageFont

SAMPLE_ROOT = Path(__file__).resolve().parent.parent / "sample_data"


def _latin1_safe(text: str) -> str:
    return (
        text.replace("\u2014", "-")
        .replace("\u2013", "-")
        .replace("\u2192", "->")
        .encode("latin-1", "replace")
        .decode("latin-1")
    )


def _write_pdf(path: Path, title: str, subtitle: str, rows: list[tuple[str, str]], footer: str) -> None:
    pdf = FPDF()
    pdf.add_page()
    pdf.set_auto_page_break(auto=True, margin=15)

    # Header bar
    pdf.set_fill_color(15, 23, 42)
    pdf.rect(0, 0, 210, 28, style="F")
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 16)
    pdf.set_xy(15, 8)
    pdf.cell(0, 8, _latin1_safe(title), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    pdf.set_xy(15, 17)
    pdf.cell(0, 6, _latin1_safe(subtitle))

    pdf.set_text_color(30, 41, 59)
    pdf.set_xy(15, 38)
    for label, value in rows:
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(62, 8, _latin1_safe(f"{label}:"), border=0)
        pdf.set_font("Helvetica", "", 10)
        pdf.multi_cell(0, 8, _latin1_safe(value), border=0)
        pdf.ln(1)

    pdf.ln(8)
    pdf.set_draw_color(203, 213, 225)
    pdf.line(15, pdf.get_y(), 195, pdf.get_y())
    pdf.ln(5)
    pdf.set_font("Helvetica", "I", 9)
    pdf.set_text_color(100, 116, 139)
    pdf.multi_cell(0, 5, _latin1_safe(footer))

    path.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(path))


def _write_scanned_certificate_png(path: Path) -> None:
    """Create a realistic slightly rotated, noisy scanned certificate PNG with no text layer."""
    width, height = 1100, 760
    img = Image.new("RGB", (width, height), (246, 245, 240))
    draw = ImageDraw.Draw(img)

    # Border & letterhead stamp
    draw.rectangle([40, 40, width - 40, height - 40], outline=(45, 55, 72), width=3)
    draw.rectangle([52, 52, width - 52, 145], fill=(226, 232, 240))

    try:
        font_lg = ImageFont.truetype("arial.ttf", 30)
        font_md = ImageFont.truetype("arial.ttf", 22)
        font_sm = ImageFont.truetype("arial.ttf", 18)
    except OSError:
        font_lg = ImageFont.load_default()
        font_md = ImageFont.load_default()
        font_sm = ImageFont.load_default()

    draw.text((80, 75), "HM REVENUE & CUSTOMS - UK VAT CERTIFICATE", fill=(15, 23, 42), font=font_lg)
    draw.text((80, 115), "OFFICIAL REGISTRATION EXTRACT (SCANNED COPY)", fill=(71, 85, 105), font=font_sm)

    lines = [
        ("Legal Entity Name:", "Meridian Global Advisory Ltd."),
        ("Registration Country:", "United Kingdom (GB)"),
        ("UK VAT Number:", "GB394810294"),
        ("Companies House CRN:", "11849203"),
        ("Registered Office:", "42 Bishopsgate, London EC2N 4AH, UK"),
        ("Primary Activity:", "Enterprise Strategy & Technology Advisory"),
        ("Effective Date:", "2021-04-01"),
        ("Status:", "ACTIVE & IN GOOD STANDING"),
    ]
    y = 195
    for k, v in lines:
        draw.text((85, y), k, fill=(51, 65, 85), font=font_md)
        draw.text((385, y), v, fill=(15, 23, 42), font=font_md)
        y += 56

    # Stamp badge
    draw.ellipse([800, 520, 1010, 670], outline=(30, 64, 175), width=4)
    draw.text((840, 575), "VERIFIED", fill=(30, 64, 175), font=font_md)
    draw.text((842, 608), "HMRC UK", fill=(30, 64, 175), font=font_sm)

    # Subtle scan artifacts (noise + slight rotation + mild blur)
    rng = random.Random(42)
    pixels = img.load()
    for _ in range(3500):
        px = rng.randint(0, width - 1)
        py = rng.randint(0, height - 1)
        shade = rng.randint(170, 225)
        pixels[px, py] = (shade, shade, shade)

    rotated = img.rotate(-1.6, resample=Image.Resampling.BICUBIC, expand=False, fillcolor=(242, 240, 235))
    blurred = rotated.filter(ImageFilter.GaussianBlur(radius=0.35))
    path.parent.mkdir(parents=True, exist_ok=True)
    blurred.save(path, format="PNG")


def build_scenarios() -> list[dict[str, Any]]:
    scenarios: list[dict[str, Any]] = [
        {
            "scenario_id": "happy_path_apex",
            "badge": "Happy Path",
            "expected_status": "APPROVED",
            "title": "Apex Cloud Infrastructure Inc. (Clean US Enterprise)",
            "description": (
                "Complete US vendor submission with matching IRS W-9, JPMorgan Chase bank letter "
                "(valid ABA checksum), corporate domain match, and active COI through 2027."
            ),
            "submission": {
                "vendor_name": "Apex Cloud Infrastructure",
                "legal_entity_name": "Apex Cloud Infrastructure Inc.",
                "dba_name": None,
                "country": "US",
                "tax_id": "84-2910452",
                "entity_type": "C-Corporation",
                "website": "https://apexcloud.io",
                "contact_name": "Rachel Lin",
                "contact_email": "finance@apexcloud.io",
                "annual_contract_value_usd": 65000.0,
                "payment_currency": "USD",
                "bank_account_holder": "Apex Cloud Infrastructure Inc.",
                "bank_name": "JPMorgan Chase Bank, N.A.",
                "bank_country": "US",
                "account_number_or_iban": "409281746519",
                "routing_or_swift": "021000021",
                "scenario_tag": "happy_path_apex",
            },
            "files": [
                {
                    "filename": "W9_Apex_Cloud_Inc.pdf",
                    "generator": lambda p: _write_pdf(
                        p,
                        "FORM W-9: REQUEST FOR TAXPAYER IDENTIFICATION",
                        "Internal Revenue Service — Substitute Form W-9",
                        [
                            ("Legal Name (Line 1)", "Apex Cloud Infrastructure Inc."),
                            ("Federal Tax Classification", "C Corporation"),
                            ("Country of Incorporation", "US"),
                            ("Employer Identification Number (EIN)", "84-2910452"),
                            ("Business Address", "548 Market St, San Francisco, CA 94104, US"),
                            ("Authorized Signatory", "Rachel Lin, VP Finance"),
                            ("Signature Date", "2026-11-18"),
                        ],
                        "Certification: Under penalties of perjury, the TIN shown on this form is correct.",
                    ),
                },
                {
                    "filename": "Bank_Verification_Apex_Cloud.pdf",
                    "generator": lambda p: _write_pdf(
                        p,
                        "JPMORGAN CHASE BANK, N.A.",
                        "Official Account Verification Letter",
                        [
                            ("Account Holder / Beneficiary", "Apex Cloud Infrastructure Inc."),
                            ("Bank Name", "JPMorgan Chase Bank, N.A."),
                            ("Bank Country", "US"),
                            ("Account Number", "409281746519"),
                            ("ABA Routing Number", "021000021"),
                            ("Currency", "USD"),
                            ("Account Status", "Active Corporate Checking — Good Standing"),
                        ],
                        "Issued electronically by JPMorgan Chase Treasury Services. Verification ID: JPM-884102.",
                    ),
                },
                {
                    "filename": "COI_Apex_Cloud_2027.pdf",
                    "generator": lambda p: _write_pdf(
                        p,
                        "CERTIFICATE OF LIABILITY INSURANCE",
                        "Commercial General Liability & Cyber Coverage",
                        [
                            ("Insured Entity", "Apex Cloud Infrastructure Inc."),
                            ("Insurer", "Chubb Commercial Insurance"),
                            ("Policy Number", "GL-992841-US"),
                            ("Coverage Limit", "$5,000,000 Aggregate"),
                            ("Effective Date", "2026-01-01"),
                            ("Expiration Date", "2027-12-31"),
                        ],
                        "Certificate Holder: Enterprise Procurement Operations.",
                    ),
                },
            ],
        },
        {
            "scenario_id": "edge_bec_mismatch_nordic",
            "badge": "Edge Case 1 · Fraud / Cross-Reference",
            "expected_status": "REJECTED",
            "title": "Nordic Supply GmbH (Lookalike Domain + 3rd-Party Polish IBAN)",
            "description": (
                "Individually valid German VAT and Polish IBAN checksums mask a BEC diversion risk: "
                "lookalike email domain plus uploaded bank letter naming an unrelated Polish entity."
            ),
            "submission": {
                "vendor_name": "Nordic Supply GmbH",
                "legal_entity_name": "Nordic Supply GmbH",
                "dba_name": None,
                "country": "DE",
                "tax_id": "DE294810592",
                "entity_type": "GmbH",
                "website": "https://nordicsupply.de",
                "contact_name": "Lukas Weber",
                "contact_email": "billing@nordic-supply-payments.com",
                "annual_contract_value_usd": 48000.0,
                "payment_currency": "EUR",
                "bank_account_holder": "Nordic Supply GmbH",
                "bank_name": "Santander Bank Polska S.A.",
                "bank_country": "PL",
                "account_number_or_iban": "PL61109010140000071219812874",
                "routing_or_swift": "WBKPPLPP",
                "scenario_tag": "edge_bec_mismatch_nordic",
            },
            "files": [
                {
                    "filename": "VAT_Cert_Nordic_Supply.pdf",
                    "generator": lambda p: _write_pdf(
                        p,
                        "BUNDESZENTRALAMT FUR STEUERN — VAT EXTRACT",
                        "German Tax Registration Confirmation",
                        [
                            ("Legal Entity Name", "Nordic Supply GmbH"),
                            ("Country", "DE"),
                            ("USt-IdNr (VAT ID)", "DE294810592"),
                            ("Registered Seat", "Friedrichstrasse 114, 10117 Berlin, Germany"),
                            ("Status", "Active Registered Taxpayer"),
                        ],
                        "Official German VAT registration record.",
                    ),
                },
                {
                    "filename": "Bank_Confirmation_Nordic.pdf",
                    "generator": lambda p: _write_pdf(
                        p,
                        "SANTANDER BANK POLSKA S.A.",
                        "International IBAN Account Confirmation",
                        [
                            ("Account Beneficiary Name", "Krakow Logistics Holdings Sp. z o.o."),
                            ("Bank Name", "Santander Bank Polska S.A."),
                            ("Bank Country", "PL"),
                            ("IBAN", "PL61109010140000071219812874"),
                            ("SWIFT / BIC", "WBKPPLPP"),
                            ("Currency", "EUR"),
                        ],
                        "Branch: Krakow Main Commercial Desk. Beneficiary details verified per bank ledger.",
                    ),
                },
                {
                    "filename": "COI_Nordic_Supply.pdf",
                    "generator": lambda p: _write_pdf(
                        p,
                        "ALLIANZ COMMERCIAL — INSURANCE CERTIFICATE",
                        "European Liability Coverage",
                        [
                            ("Insured Entity", "Nordic Supply GmbH"),
                            ("Policy Number", "ALZ-DE-44019"),
                            ("Effective Date", "2026-02-01"),
                            ("Expiration Date", "2027-08-31"),
                        ],
                        "Valid commercial liability policy.",
                    ),
                },
            ],
        },
        {
            "scenario_id": "edge_dba_misfiled_brightpath",
            "badge": "Edge Case 2 · DBA + Wrong Doc + Expired COI",
            "expected_status": "PENDING",
            "title": "SwiftFreight Solutions / BrightPath Logistics LLC",
            "description": (
                "Legitimate DBA trade-name mismatch (not fraud), but vendor uploaded a 2024 invoice "
                "instead of a W-9 and attached a COI that expired in October 2026."
            ),
            "submission": {
                "vendor_name": "SwiftFreight Solutions",
                "legal_entity_name": "BrightPath Logistics LLC",
                "dba_name": "SwiftFreight Solutions",
                "country": "US",
                "tax_id": "47-3829104",
                "entity_type": "LLC",
                "website": "https://swiftfreight.com",
                "contact_name": "Marcus Vance",
                "contact_email": "ap@swiftfreight.com",
                "annual_contract_value_usd": 42000.0,
                "payment_currency": "USD",
                "bank_account_holder": "BrightPath Logistics LLC",
                "bank_name": "Bank of America, N.A.",
                "bank_country": "US",
                "account_number_or_iban": "3391048271",
                "routing_or_swift": "121000358",
                "scenario_tag": "edge_dba_misfiled_brightpath",
            },
            "files": [
                {
                    "filename": "Tax_Document_Upload.pdf",
                    "generator": lambda p: _write_pdf(
                        p,
                        "COMMERCIAL INVOICE #INV-2024-881",
                        "SwiftFreight Solutions — Freight & Drayage Services",
                        [
                            ("Billed By", "SwiftFreight Solutions"),
                            ("Invoice Number", "INV-2024-881"),
                            ("Invoice Date", "2024-09-12"),
                            ("Amount Due", "$12,450.00 USD"),
                            ("Line Item 1", "Cross-country cold-chain pallet freight (ORD -> LAX)"),
                            ("Payment Terms", "Net 30"),
                        ],
                        "Please remit payment to BrightPath Logistics LLC. Thank you for your business.",
                    ),
                },
                {
                    "filename": "Bank_Letter_BrightPath.pdf",
                    "generator": lambda p: _write_pdf(
                        p,
                        "BANK OF AMERICA, N.A.",
                        "Account Ownership Confirmation",
                        [
                            ("Legal Account Holder", "BrightPath Logistics LLC"),
                            ("Bank Country", "US"),
                            ("Account Number", "3391048271"),
                            ("ABA Routing Number", "121000358"),
                            ("Currency", "USD"),
                        ],
                        "Active US commercial checking account.",
                    ),
                },
                {
                    "filename": "COI_BrightPath_Expired.pdf",
                    "generator": lambda p: _write_pdf(
                        p,
                        "CERTIFICATE OF LIABILITY INSURANCE",
                        "Motor Truck Cargo & General Liability",
                        [
                            ("Insured Entity", "BrightPath Logistics LLC"),
                            ("Policy Number", "TRV-771029"),
                            ("Effective Date", "2025-10-15"),
                            ("Expiration Date", "2026-10-15"),
                        ],
                        "Coverage term expired on 2026-10-15. Renewal required.",
                    ),
                },
            ],
        },
        {
            "scenario_id": "edge_dup_bank_invalid_gstin_vertex",
            "badge": "Edge Case 3 · Duplicate Bank + Invalid GSTIN",
            "expected_status": "REJECTED",
            "title": "Vertex AI Analytics Pvt. Ltd. (Bank Collision & Bad GSTIN)",
            "description": (
                "14-character malformed Indian GSTIN (missing check digit) plus a bank account "
                "already registered in SQLite to an active unrelated vendor (Kestrel Data Services)."
            ),
            "submission": {
                "vendor_name": "Vertex AI Analytics",
                "legal_entity_name": "Vertex AI Analytics Pvt. Ltd.",
                "dba_name": None,
                "country": "IN",
                "tax_id": "27ABCDE1234F1Z",
                "entity_type": "Private Limited",
                "website": "https://vertexanalytics.in",
                "contact_name": "Arjun Mehta",
                "contact_email": "arjun@vertexanalytics.in",
                "annual_contract_value_usd": 55000.0,
                "payment_currency": "INR",
                "bank_account_holder": "Vertex AI Analytics Pvt. Ltd.",
                "bank_name": "HDFC Bank Ltd.",
                "bank_country": "IN",
                "account_number_or_iban": "50200048192011",
                "routing_or_swift": "HDFC0000240",
                "scenario_tag": "edge_dup_bank_invalid_gstin_vertex",
            },
            "files": [
                {
                    "filename": "GST_Cert_Vertex_AI.pdf",
                    "generator": lambda p: _write_pdf(
                        p,
                        "GOODS AND SERVICES TAX — REGISTRATION SUMMARY",
                        "Government of India — Form GST REG-06",
                        [
                            ("Legal Name", "Vertex AI Analytics Pvt. Ltd."),
                            ("Country", "IN"),
                            ("GSTIN Stated", "27ABCDE1234F1Z"),
                            ("State", "Maharashtra (27)"),
                            ("Registration Type", "Regular Taxpayer"),
                        ],
                        "Note: Stated GSTIN appears truncated at 14 characters.",
                    ),
                },
                {
                    "filename": "Bank_Letter_Vertex_AI.pdf",
                    "generator": lambda p: _write_pdf(
                        p,
                        "HDFC BANK LIMITED",
                        "Cancelled Cheque & Mandate Verification",
                        [
                            ("Account Beneficiary", "Vertex AI Analytics Pvt. Ltd."),
                            ("Bank Country", "IN"),
                            ("Account Number", "50200048192011"),
                            ("IFSC Code", "HDFC0000240"),
                            ("Currency", "INR"),
                        ],
                        "Branch: Nariman Point, Mumbai.",
                    ),
                },
                {
                    "filename": "COI_Vertex_AI.pdf",
                    "generator": lambda p: _write_pdf(
                        p,
                        "TATA AIG GENERAL INSURANCE",
                        "Professional Indemnity Certificate",
                        [
                            ("Insured Entity", "Vertex AI Analytics Pvt. Ltd."),
                            ("Policy Number", "TAIG-PI-30921"),
                            ("Effective Date", "2026-07-01"),
                            ("Expiration Date", "2027-06-30"),
                        ],
                        "Valid professional liability policy.",
                    ),
                },
            ],
        },
        {
            "scenario_id": "edge_scanned_tier_watchlist_meridian",
            "badge": "Edge Case 4 · Scanned PNG + >$100k Tier + Fuzzy Watchlist",
            "expected_status": "PENDING",
            "title": "Meridian Global Advisory Ltd. (UK Enterprise Tier)",
            "description": (
                "Scanned rotated PNG tax certificate (Vision OCR path), $180k/yr contract missing "
                "required SOC 2 report, plus a fuzzy watchlist false-positive ('Meridian Maritime')."
            ),
            "submission": {
                "vendor_name": "Meridian Global Advisory",
                "legal_entity_name": "Meridian Global Advisory Ltd.",
                "dba_name": None,
                "country": "GB",
                "tax_id": "GB394810294",
                "entity_type": "Private Limited Company",
                "website": "https://meridianglobal.co.uk",
                "contact_name": "Charlotte Davies",
                "contact_email": "charlotte.davies@meridianglobal.co.uk",
                "annual_contract_value_usd": 180000.0,
                "payment_currency": "GBP",
                "bank_account_holder": "Meridian Global Advisory Ltd.",
                "bank_name": "NatWest Bank plc",
                "bank_country": "GB",
                "account_number_or_iban": "GB29NWBK60161331926819",
                "routing_or_swift": "NWBKGB2L",
                "scenario_tag": "edge_scanned_tier_watchlist_meridian",
            },
            "files": [
                {
                    "filename": "Meridian_Cert_Scan.png",
                    "generator": _write_scanned_certificate_png,
                },
                {
                    "filename": "Bank_Letter_Meridian.pdf",
                    "generator": lambda p: _write_pdf(
                        p,
                        "NATWEST BANK PLC — COMMERCIAL BANKING",
                        "UK Sterling IBAN Verification",
                        [
                            ("Account Holder", "Meridian Global Advisory Ltd."),
                            ("Bank Country", "GB"),
                            ("IBAN", "GB29NWBK60161331926819"),
                            ("SWIFT / BIC", "NWBKGB2L"),
                            ("Currency", "GBP"),
                        ],
                        "Issued by NatWest Commercial Operations, London.",
                    ),
                },
                {
                    "filename": "COI_Meridian_2027.pdf",
                    "generator": lambda p: _write_pdf(
                        p,
                        "HISCOX UK COMMERCIAL INSURANCE",
                        "Professional Indemnity & Cyber Liability",
                        [
                            ("Insured Entity", "Meridian Global Advisory Ltd."),
                            ("Policy Number", "HSX-UK-882104"),
                            ("Effective Date", "2026-10-01"),
                            ("Expiration Date", "2027-09-30"),
                        ],
                        "Active UK advisory liability coverage.",
                    ),
                },
            ],
        },
    ]
    return scenarios


def generate_all_samples() -> Path:
    """Create all sample scenario directories, files, and index manifest."""
    SAMPLE_ROOT.mkdir(parents=True, exist_ok=True)
    scenarios = build_scenarios()
    manifest = []

    for sc in scenarios:
        sc_dir = SAMPLE_ROOT / sc["scenario_id"]
        sc_dir.mkdir(parents=True, exist_ok=True)
        file_names = []
        for fspec in sc["files"]:
            target = sc_dir / fspec["filename"]
            fspec["generator"](target)
            file_names.append(fspec["filename"])

        (sc_dir / "submission.json").write_text(
            json.dumps(sc["submission"], indent=2), encoding="utf-8"
        )
        manifest.append(
            {
                "scenario_id": sc["scenario_id"],
                "badge": sc["badge"],
                "expected_status": sc["expected_status"],
                "title": sc["title"],
                "description": sc["description"],
                "submission": sc["submission"],
                "files": file_names,
            }
        )

    (SAMPLE_ROOT / "scenarios.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return SAMPLE_ROOT


if __name__ == "__main__":
    out_dir = generate_all_samples()
    print(f"Generated sample bundles in {out_dir}")
