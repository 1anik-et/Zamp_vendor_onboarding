# VeriFlow — Automated Vendor Onboarding & KYB Decision Engine (PS-2)

VeriFlow is a live, end-to-end automated vendor onboarding workflow built for **Case Study PS-2 (Operations: Vendor Onboarding — From Submission to Approval)**. It replaces manual inbox reviews and spreadsheet checks with a 6-stage real-time verification pipeline, combining deterministic financial/compliance controls with OpenAI document extraction, Vision OCR, and tailored vendor outreach.

---

## Architecture & Process Map

```mermaid
flowchart LR
    A["1. Intake & File Hashing<br/>(Form / JSON + PDF/PNG)"] --> B["2. Document Extraction<br/>(pypdf + OpenAI Vision/Text)"]
    B --> C["3. Deterministic Controls<br/>(Tax ID, IBAN Mod-97, ABA,<br/>Domain BEC, Duplicate Bank, Watchlist)"]
    C --> D["4. Risk Scoring & Policy Gate<br/>(0-100 Risk Score -> Status)"]
    D --> E["5. Executive Reasoning &<br/>Vendor Outreach Draft"]
    E --> F["6. SQLite Audit Log &<br/>ERP Provisioning Payload"]
```

### Why Hybrid (Deterministic Controls + OpenAI LLM)?
In procurement and AP onboarding, **LLMs should extract unstructured documents and synthesize clear explanations — never guess checksums or override fraud gates**:
- **AI handles ambiguity & unstructured inputs:** Classifies real uploaded PDFs (detecting a misfiled invoice instead of a W-9), runs **Vision OCR** on scanned/rotated PNG certificates, explains subtle cross-document findings to non-technical buyers, and drafts polite, itemized vendor follow-up emails.
- **Deterministic Python handles exact compliance & fraud gates:** ISO 13616 IBAN mod-97 math, US 9-digit ABA routing checksums, country-specific Tax ID regex/checksums (`US`, `DE`, `GB`, `IN`, `CA`, `SG`, `AU`), SHA-256 bank fingerprint collision checks against SQLite, and expiration date enforcement.

---

## Scenarios & Edge Cases Built

| Scenario | Vendor | Key Trap / Edge Case | Output Status |
| :--- | :--- | :--- | :--- |
| **Happy Path** | `Apex Cloud Infrastructure Inc.` (US) | Clean IRS W-9, JPMorganChase letter (valid ABA `021000021`), corporate email match, active COI through 2027. | `APPROVED` |
| **Edge Case 1** | `Nordic Supply GmbH` (DE) | Valid German VAT (`DE294810592`) and valid Polish IBAN checksum mask a **BEC diversion**: lookalike email (`nordic-supply-payments.com`) + bank letter naming an unrelated Polish entity (`Krakow Logistics Holdings Sp. z o.o.`). | `REJECTED` |
| **Edge Case 2** | `SwiftFreight Solutions` / `BrightPath Logistics LLC` (US) | Legitimate DBA trade-name variance (should NOT auto-reject), **wrong document attached** (2024 invoice uploaded as Tax Doc), and **expired COI** (`2026-10-15`). | `PENDING` |
| **Edge Case 3** | `Vertex AI Analytics Pvt. Ltd.` (IN) | Truncated 14-char Indian GSTIN (`27ABCDE1234F1Z`) + **SHA-256 bank account collision** matching existing active vendor `Kestrel Data Services Pvt. Ltd.` in SQLite. | `REJECTED` |
| **Edge Case 4** | `Meridian Global Advisory Ltd.` (GB) | **Scanned rotated PNG** VAT certificate (requires Vision OCR), `$180k/yr` enterprise tier missing mandatory **SOC 2** report, and fuzzy watchlist hit (`Meridian Maritime Trading Ltd.`) needing false-positive sign-off. | `PENDING` |

---

## Quick Start (Local)

```powershell
# 1. Install dependencies into .venv
uv sync

# 2. (Optional) Configure your OpenAI API key in .env (or configure directly inside the web UI!)
Copy-Item .env.example .env

# 3. Run the live app on http://127.0.0.1:8000
.\run.ps1
```

## Public URL via Tunnel (for Submission Form & Remote Testing)

Install either `cloudflared` or `ngrok`:
```powershell
# Recommended (no auth account required for quick tunnels):
winget install Cloudflare.cloudflared
.\run.ps1 -Tunnel cloudflared

# Or via ngrok:
winget install ngrok.ngrok
.\run.ps1 -Tunnel ngrok
```

## Running Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```
