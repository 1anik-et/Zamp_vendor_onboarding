"""End-to-end integration tests for FastAPI endpoints, SSE streaming, and all 5 scenarios."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import create_app


def _make_client(tmp_path: Path) -> TestClient:
    app = create_app(db_path=tmp_path / "test_veriflow.db")
    return TestClient(app)


def test_scenarios_and_registry_loaded(tmp_path: Path):
    client = _make_client(tmp_path)
    sc_res = client.get("/api/scenarios")
    assert sc_res.status_code == 200
    scenarios = sc_res.json()
    assert len(scenarios) == 5

    reg_res = client.get("/api/registry")
    assert reg_res.status_code == 200
    reg = reg_res.json()
    assert len(reg["approved_vendors"]) >= 4
    assert len(reg["watchlist"]) >= 4


def test_all_five_scenarios_end_to_end(tmp_path: Path):
    client = _make_client(tmp_path)
    scenarios = client.get("/api/scenarios").json()
    by_id = {s["scenario_id"]: s for s in scenarios}

    # 1. Happy path -> APPROVED
    r1 = client.post(
        "/api/onboard",
        data={
            "submission_json": json.dumps(by_id["happy_path_apex"]["submission"]),
            "scenario_id": "happy_path_apex",
        },
    )
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["status"] == "APPROVED"
    assert d1["erp_provisioning_payload"] is not None
    assert len(d1["extracted_documents"]) == 3

    # Re-running the same approved entity should not self-collide
    r1_repeat = client.post(
        "/api/onboard",
        data={
            "submission_json": json.dumps(by_id["happy_path_apex"]["submission"]),
            "scenario_id": "happy_path_apex",
        },
    )
    assert r1_repeat.status_code == 200
    assert r1_repeat.json()["status"] == "APPROVED"

    # 2. Edge Case 1: BEC lookalike domain + Polish IBAN + 3rd party beneficiary -> REJECTED
    r2 = client.post(
        "/api/onboard",
        data={
            "submission_json": json.dumps(by_id["edge_bec_mismatch_nordic"]["submission"]),
            "scenario_id": "edge_bec_mismatch_nordic",
        },
    )
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["status"] == "REJECTED"
    d2_rules = {r["rule_id"]: r for r in d2["rule_checks"]}
    assert d2_rules["BNK-02"]["status"] == "FAIL"
    assert d2_rules["DOM-01"]["status"] == "FAIL"
    assert d2_rules["XREF-02"]["status"] == "FAIL"
    assert "Krakow Logistics" in d2_rules["XREF-02"]["evidence"]

    # 3. Edge Case 2: DBA variance + misfiled invoice + expired COI -> PENDING
    r3 = client.post(
        "/api/onboard",
        data={
            "submission_json": json.dumps(by_id["edge_dba_misfiled_brightpath"]["submission"]),
            "scenario_id": "edge_dba_misfiled_brightpath",
        },
    )
    assert r3.status_code == 200
    d3 = r3.json()
    assert d3["status"] == "PENDING"
    d3_rules = {r["rule_id"]: r for r in d3["rule_checks"]}
    assert d3_rules["DOC-01"]["status"] == "FAIL"
    assert d3_rules["DOC-03"]["status"] == "FAIL"
    assert d3_rules["XREF-01"]["status"] == "WARN"
    assert d3["communication"]["action_items"]

    # 4. Edge Case 3: Duplicate bank account collision + invalid GSTIN -> REJECTED
    r4 = client.post(
        "/api/onboard",
        data={
            "submission_json": json.dumps(by_id["edge_dup_bank_invalid_gstin_vertex"]["submission"]),
            "scenario_id": "edge_dup_bank_invalid_gstin_vertex",
        },
    )
    assert r4.status_code == 200
    d4 = r4.json()
    assert d4["status"] == "REJECTED"
    d4_rules = {r["rule_id"]: r for r in d4["rule_checks"]}
    assert d4_rules["TAX-01"]["status"] == "FAIL"
    assert d4_rules["DUP-01"]["status"] == "FAIL"
    assert "Kestrel Data Services" in d4_rules["DUP-01"]["evidence"]

    # 5. Edge Case 4: Scanned PNG + >$100k missing SOC2 + fuzzy watchlist -> PENDING
    r5 = client.post(
        "/api/onboard",
        data={
            "submission_json": json.dumps(by_id["edge_scanned_tier_watchlist_meridian"]["submission"]),
            "scenario_id": "edge_scanned_tier_watchlist_meridian",
        },
    )
    assert r5.status_code == 200
    d5 = r5.json()
    assert d5["status"] == "PENDING"
    d5_rules = {r["rule_id"]: r for r in d5["rule_checks"]}
    assert d5_rules["CMP-01"]["status"] == "FAIL"
    assert d5_rules["SAN-01"]["status"] == "WARN"
    png_doc = next(d for d in d5["extracted_documents"] if d["filename"] == "Meridian_Cert_Scan.png")
    assert png_doc["ingestion_method"] == "image_vision_ocr"

    # Dashboard persistence check
    runs_res = client.get("/api/runs")
    assert runs_res.status_code == 200
    runs_data = runs_res.json()
    assert runs_data["metrics"]["total_runs"] == 6
    detail_res = client.get(f"/api/runs/{d2['run_id']}")
    assert detail_res.status_code == 200
    assert detail_res.json()["status"] == "REJECTED"


def test_sse_streaming_and_custom_upload(tmp_path: Path):
    client = _make_client(tmp_path)
    sub = {
        "vendor_name": "Northstar BioTech",
        "legal_entity_name": "Northstar BioTech Inc.",
        "country": "US",
        "tax_id": "82-4910293",
        "contact_name": "Samira Patel",
        "contact_email": "samira@northstarbio.com",
        "website": "https://northstarbio.com",
        "annual_contract_value_usd": 30000.0,
        "payment_currency": "USD",
        "bank_account_holder": "Northstar BioTech Inc.",
        "bank_name": "JPMorgan Chase",
        "bank_country": "US",
        "account_number_or_iban": "771290384712",
        "routing_or_swift": "021000021",
    }
    res = client.post(
        "/api/onboard/stream",
        data={"submission_json": json.dumps(sub)},
        files=[("files", ("notes.txt", b"Legal Name: Northstar BioTech Inc.\nEIN: 82-4910293", "text/plain"))],
    )
    assert res.status_code == 200
    body = res.text
    assert "event: stage" in body
    assert "event: decision" in body
    assert '"status": "PENDING"' in body  # missing bank letter + COI
