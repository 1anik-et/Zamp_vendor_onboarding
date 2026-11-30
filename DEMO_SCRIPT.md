# Loom Demo Video Script & Live Interview Guide (<= 4.5 Minutes)

Keep the browser open on `http://127.0.0.1:8000` (with your OpenAI API key configured so the top-right pill shows green `OpenAI Live (gpt-4o-mini)`). Keep **no slides** — just you, the live app, and real execution.

---

## Minute-by-Minute 4.5-Minute Loom Narration

### 0:00 – 0:45 | Problem Framing & Architecture
- *"Hi, I chose PS-2: Vendor Onboarding from submission to approval. Before a company pays a vendor, procurement has to check completeness, tax validity, banking consistency, and fraud risk across messy PDFs and forms."*
- *"I built VeriFlow — a live 6-stage automated pipeline using FastAPI, OpenAI (text + Vision OCR), and SQLite. Every submission streams live stage-by-stage and logs an immutable audit trail."*
- Quickly point to the **3 top tabs**: `Live Intake & Run View`, `Operations Dashboard`, and `Vendor Registry & Rules`.

### 0:45 – 1:45 | Live Run #1: Happy Path (`Apex Cloud Infrastructure Inc.`)
- Click the **Happy Path** pill (`Apex Cloud Infrastructure Inc.`).
- Click one of the attached PDFs (`W9_Apex_Cloud_Inc.pdf`) briefly to show it is a real PDF, not mocked JSON.
- Click **Run Live Verification Pipeline**.
- Narrate as Stages 1–6 light up green:
  - *"Stage 1 hashes the real PDFs; Stage 2 extracts legal name, EIN, bank beneficiary, and COI expiration; Stage 3 validates IRS EIN format, the US ABA routing checksum, corporate domain match, zero duplicate bank collisions in SQLite, and watchlist screening."*
- Point to **`APPROVED`** banner, Risk Score (`5/100 LOW`), and click **Vendor Notice & ERP** tab to show the auto-generated ERP provisioning payload and onboarding email.

### 1:45 – 2:55 | Live Run #2: Edge Case 1 — Subtle BEC Fraud (`Nordic Supply GmbH`)
- Click **Edge Case 1** (`Nordic Supply GmbH`).
- Explain *why* this is a realistic, non-trivial edge case:
  - *"On the surface, every individual field passes naive validation: the German VAT ID format is valid, and the Polish IBAN passes ISO mod-97 math. You only catch this by cross-referencing across fields and documents."*
- Click **Run Live Verification Pipeline**.
- Show **`REJECTED`** (`CRITICAL RISK`) and point to the 3 caught signals:
  1. `DOM-01`: Contact email `billing@nordic-supply-payments.com` is a lookalike domain vs `nordicsupply.de`.
  2. `BNK-02`: German company routing money to a Polish IBAN (`PL...`).
  3. `XREF-02`: Extracting `Bank_Confirmation_Nordic.pdf` reveals the beneficiary is an unrelated third party (`Krakow Logistics Holdings Sp. z o.o.`).
- Show the **Vendor Notice & ERP** tab: firm security hold email + red **Internal Procurement / Compliance Note**.

### 2:55 – 3:55 | Live Run #3: Edge Case 2 or Edge Case 4 (Nuanced `PENDING` vs `REJECTED`)
- *(Pick Edge Case 2 `SwiftFreight / BrightPath` OR Edge Case 4 `Meridian Global Advisory` — or show Edge Case 4 to showcase Vision OCR on the rotated PNG!)*
- Example with **Edge Case 4 (`Meridian Global Advisory Ltd.`)**:
  - Open `Meridian_Cert_Scan.png` briefly to show it's a tilted scanned PNG with no text layer.
  - Run live -> Watch Stage 2 run **OpenAI Vision OCR** on the image, Stage 3 catch the `$180k` contract tier missing **SOC 2** (`CMP-01`) + soft fuzzy watchlist alert (`Meridian Maritime Trading Ltd.`) -> **`PENDING`**, NOT unfairly rejected!
  - Point to the itemized vendor follow-up email explaining exactly what's needed.

### 3:55 – 4:30 | Operations Dashboard & Registry Proof
- Switch to **Operations Dashboard**: show KPI summary cards, run history table, and click **Inspect** on a previous run to show full audit replayability.
- Switch briefly to **Vendor Registry & Rules**: point out `Kestrel Data Services Pvt. Ltd.` in SQLite (explain Edge Case 3's duplicate bank account collision check) and close cleanly.

---

## Likely Interview Q&A Talking Points
1. **Why not let the LLM make the final approve/reject decision alone?**
   - Determinism & auditability. LLMs are great at OCR/Vision on messy scans and synthesizing human-readable explanations, while Python guarantees exact math (IBAN mod-97, ABA checksums, SHA-256 bank fingerprint collisions, regex tax rules) and ensures a prompt injection inside a vendor PDF can never force an `APPROVED` status.
2. **How did you handle false positives / avoiding rejecting good vendors?**
   - Separated `REJECTED` (critical fraud: 3rd-party foreign bank beneficiary, duplicate bank fingerprint across entities, lookalike BEC domain) from `PENDING` (legitimate DBA name variance, expired COI, misfiled invoice, missing SOC 2 for >$100k contracts, fuzzy watchlist hit needing compliance officer clearance).
3. **What would you add in production at scale?**
   - Live KYB registry APIs (IRS TIN Match, EU VIES VAT API, OpenCorporates, Micro-deposit / Plaid bank ownership check), webhook trigger directly from Coupa/NetSuite/email inbox, and human-in-the-loop "Approve / Override Watchlist" buttons inside the Dashboard.
