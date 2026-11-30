"""FastAPI backend for VeriFlow — live SSE vendor onboarding execution and operations dashboard."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Optional

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from openai import OpenAI
from pydantic import BaseModel, ValidationError

from app.database import Database
from app.models import OnboardingDecision, VendorSubmissionInput
from app.pipeline import run_onboarding_pipeline, stream_onboarding_pipeline

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent
SAMPLE_DIR = BASE_DIR / "sample_data"
STATIC_DIR = BASE_DIR / "static"


class RuntimeConfigState:
    """In-memory runtime AI configuration synchronized with environment defaults."""

    def __init__(self) -> None:
        self.session_api_key: Optional[str] = None
        self.model: str = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

    def resolve_key(self, override_key: Optional[str] = None) -> Optional[str]:
        if override_key and override_key.strip():
            return override_key.strip()
        if self.session_api_key and self.session_api_key.strip():
            return self.session_api_key.strip()
        env_key = os.getenv("OPENAI_API_KEY", "").strip()
        return env_key or None

    def status(self) -> dict[str, Any]:
        env_key = bool(os.getenv("OPENAI_API_KEY", "").strip())
        sess_key = bool(self.session_api_key and self.session_api_key.strip())
        return {
            "ai_configured": env_key or sess_key,
            "source": "session" if sess_key else ("env" if env_key else "none"),
            "model": self.model,
        }


class ConfigUpdatePayload(BaseModel):
    openai_api_key: Optional[str] = None
    model: Optional[str] = None
    persist_to_env: bool = False


def create_app(db_path: Optional[Path | str] = None) -> FastAPI:
    app = FastAPI(
        title="VeriFlow — Vendor Onboarding & KYB Automation",
        version="1.0.0",
        description="Automated vendor submission verification, document extraction, risk scoring, and outreach.",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    db = Database(db_path=db_path)
    config_state = RuntimeConfigState()
    app.state.db = db
    app.state.config = config_state

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", response_class=HTMLResponse)
    async def serve_index() -> HTMLResponse:
        index_file = STATIC_DIR / "index.html"
        if not index_file.exists():
            return HTMLResponse("<h1>VeriFlow UI not built yet.</h1>")
        return HTMLResponse(index_file.read_text(encoding="utf-8"))

    @app.get("/api/health")
    async def health_check() -> dict[str, Any]:
        return {"ok": True, **config_state.status()}

    @app.get("/api/config")
    async def get_config() -> dict[str, Any]:
        return config_state.status()

    @app.post("/api/config")
    async def update_config(payload: ConfigUpdatePayload) -> dict[str, Any]:
        if payload.model and payload.model.strip():
            config_state.model = payload.model.strip()
        if payload.openai_api_key is not None:
            cleaned = payload.openai_api_key.strip()
            config_state.session_api_key = cleaned or None
            if payload.persist_to_env and cleaned:
                env_file = BASE_DIR / ".env"
                existing_lines = (
                    env_file.read_text(encoding="utf-8").splitlines() if env_file.exists() else []
                )
                updated: list[str] = []
                replaced_key = False
                replaced_model = False
                for line in existing_lines:
                    if line.startswith("OPENAI_API_KEY="):
                        updated.append(f"OPENAI_API_KEY={cleaned}")
                        replaced_key = True
                    elif line.startswith("OPENAI_MODEL="):
                        updated.append(f"OPENAI_MODEL={config_state.model}")
                        replaced_model = True
                    else:
                        updated.append(line)
                if not replaced_key:
                    updated.append(f"OPENAI_API_KEY={cleaned}")
                if not replaced_model:
                    updated.append(f"OPENAI_MODEL={config_state.model}")
                env_file.write_text("\n".join(updated) + "\n", encoding="utf-8")
                os.environ["OPENAI_API_KEY"] = cleaned
                os.environ["OPENAI_MODEL"] = config_state.model
        return config_state.status()

    @app.post("/api/config/test")
    async def test_openai_connection(
        x_openai_api_key: Optional[str] = Header(default=None),
    ) -> dict[str, Any]:
        key = config_state.resolve_key(x_openai_api_key)
        if not key:
            return {"ok": False, "error": "No OpenAI API key configured."}
        try:
            client = OpenAI(api_key=key)
            resp = client.chat.completions.create(
                model=config_state.model,
                max_tokens=12,
                messages=[{"role": "user", "content": "Reply with OK."}],
            )
            reply = (resp.choices[0].message.content or "").strip()
            return {"ok": True, "model": config_state.model, "reply": reply}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    @app.get("/api/scenarios")
    async def list_scenarios() -> list[dict[str, Any]]:
        manifest_path = SAMPLE_DIR / "scenarios.json"
        if not manifest_path.exists():
            return []
        scenarios = json.loads(manifest_path.read_text(encoding="utf-8"))
        for sc in scenarios:
            sc_id = sc["scenario_id"]
            file_items = []
            for fname in sc.get("files", []):
                fpath = SAMPLE_DIR / sc_id / fname
                file_items.append(
                    {
                        "filename": fname,
                        "size_bytes": fpath.stat().st_size if fpath.exists() else 0,
                        "url": f"/api/scenarios/{sc_id}/files/{fname}",
                    }
                )
            sc["file_details"] = file_items
        return scenarios

    @app.get("/api/scenarios/{scenario_id}/files/{filename}")
    async def download_scenario_file(scenario_id: str, filename: str) -> FileResponse:
        safe_sc = Path(scenario_id).name
        safe_fn = Path(filename).name
        target = SAMPLE_DIR / safe_sc / safe_fn
        if not target.exists() or not target.is_file():
            raise HTTPException(status_code=404, detail="Scenario file not found")
        return FileResponse(target, filename=safe_fn)

    async def _collect_submission_and_files(
        submission_json: str,
        files: list[UploadFile],
        scenario_id: Optional[str],
        keep_scenario_files: Optional[str],
    ) -> tuple[VendorSubmissionInput, list[tuple[str, bytes, Optional[str]]]]:
        try:
            raw_obj = json.loads(submission_json)
            submission = VendorSubmissionInput.model_validate(raw_obj)
        except (json.JSONDecodeError, ValidationError) as exc:
            raise HTTPException(status_code=422, detail=f"Invalid vendor submission payload: {exc}")

        attachments: list[tuple[str, bytes, Optional[str]]] = []

        # Include any non-removed scenario bundle files if requested
        if scenario_id:
            sc_dir = SAMPLE_DIR / Path(scenario_id).name
            if sc_dir.exists():
                allowed_names: Optional[set[str]] = None
                if keep_scenario_files:
                    try:
                        allowed_names = set(json.loads(keep_scenario_files))
                    except json.JSONDecodeError:
                        allowed_names = None
                for fpath in sorted(sc_dir.iterdir()):
                    if fpath.is_file() and fpath.name != "submission.json":
                        if allowed_names is None or fpath.name in allowed_names:
                            attachments.append((fpath.name, fpath.read_bytes(), None))

        # Include newly uploaded files (overwriting matching filenames if replaced)
        uploaded_names = set()
        uploaded_items: list[tuple[str, bytes, Optional[str]]] = []
        for uf in files:
            blob = await uf.read()
            if blob:
                fname = Path(uf.filename or "attachment.bin").name
                uploaded_names.add(fname)
                uploaded_items.append((fname, blob, uf.content_type))

        if uploaded_items:
            attachments = [a for a in attachments if a[0] not in uploaded_names] + uploaded_items

        return submission, attachments

    @app.post("/api/onboard/stream")
    async def onboard_stream(
        submission_json: str = Form(...),
        scenario_id: Optional[str] = Form(default=None),
        keep_scenario_files: Optional[str] = Form(default=None),
        model: Optional[str] = Form(default=None),
        files: list[UploadFile] = File(default=[]),
        x_openai_api_key: Optional[str] = Header(default=None),
    ) -> StreamingResponse:
        submission, attachments = await _collect_submission_and_files(
            submission_json=submission_json,
            files=files,
            scenario_id=scenario_id,
            keep_scenario_files=keep_scenario_files,
        )
        api_key = config_state.resolve_key(x_openai_api_key)
        active_model = (model or config_state.model).strip() or "gpt-4o-mini"

        async def event_generator():
            async for evt in stream_onboarding_pipeline(
                submission=submission,
                attachments=attachments,
                db=db,
                openai_api_key=api_key,
                openai_model=active_model,
            ):
                yield f"event: {evt['event']}\ndata: {json.dumps(evt['data'])}\n\n"

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.post("/api/onboard", response_model=OnboardingDecision)
    async def onboard_sync(
        submission_json: str = Form(...),
        scenario_id: Optional[str] = Form(default=None),
        keep_scenario_files: Optional[str] = Form(default=None),
        model: Optional[str] = Form(default=None),
        files: list[UploadFile] = File(default=[]),
        x_openai_api_key: Optional[str] = Header(default=None),
    ) -> OnboardingDecision:
        submission, attachments = await _collect_submission_and_files(
            submission_json=submission_json,
            files=files,
            scenario_id=scenario_id,
            keep_scenario_files=keep_scenario_files,
        )
        api_key = config_state.resolve_key(x_openai_api_key)
        active_model = (model or config_state.model).strip() or "gpt-4o-mini"
        return await run_onboarding_pipeline(
            submission=submission,
            attachments=attachments,
            db=db,
            openai_api_key=api_key,
            openai_model=active_model,
        )

    @app.get("/api/runs")
    async def list_runs(
        status: Optional[str] = Query(default=None),
        q: Optional[str] = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
    ) -> dict[str, Any]:
        runs = db.list_runs(status_filter=status, limit=limit)
        if q and q.strip():
            term = q.strip().lower()
            runs = [
                r
                for r in runs
                if term in r["vendor_name"].lower()
                or term in r["legal_entity_name"].lower()
                or term in r["run_id"].lower()
                or term in r["country"].lower()
            ]
        return {
            "metrics": db.get_dashboard_metrics(),
            "runs": runs,
        }

    @app.get("/api/runs/{run_id}", response_model=OnboardingDecision)
    async def get_run_detail(run_id: str) -> OnboardingDecision:
        decision = db.get_run(run_id)
        if not decision:
            raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found")
        return decision

    @app.get("/api/registry")
    async def get_registry() -> dict[str, Any]:
        return {
            "approved_vendors": db.get_approved_vendors(),
            "watchlist": db.get_watchlist(),
            "rules_catalog": [
                {"id": "TAX-01", "name": "Country Tax ID Format & Checksum", "countries": "US, DE, GB, IN, CA, SG, AU"},
                {"id": "BNK-01", "name": "IBAN Mod-97 / US ABA / IN IFSC Checksum", "countries": "Global ISO 13616 / US / IN"},
                {"id": "BNK-02", "name": "Cross-Border Bank Jurisdiction Consistency", "countries": "IBAN/SWIFT vs Vendor Country"},
                {"id": "DOM-01", "name": "Corporate Domain & BEC Lookalike Screening", "countries": "Website vs Contact Email"},
                {"id": "DUP-01", "name": "SHA-256 Duplicate Bank Account Collision", "countries": "Cross-Vendor Registry"},
                {"id": "DUP-02", "name": "Duplicate Tax ID Across Entities", "countries": "Cross-Vendor Registry"},
                {"id": "SAN-01", "name": "Fuzzy Watchlist & Sanctions Screening", "countries": "OFAC / EU / BIS / UK HMT"},
                {"id": "DOC-01", "name": "Misfiled / Wrong Attachment Classifier", "countries": "PDF & Vision OCR"},
                {"id": "DOC-02", "name": "Mandatory Document Completeness", "countries": "Tax + Bank Letter + COI"},
                {"id": "DOC-03", "name": "Certificate Expiration Check", "countries": "ISO Date vs Current Date"},
                {"id": "CMP-01", "name": "Enterprise Tier SOC 2 / ISO 27001 Gate", "countries": "Contracts >= $100,000/yr"},
                {"id": "XREF-01", "name": "Legal Name vs DBA vs Bank Beneficiary", "countries": "Entity Resolution"},
                {"id": "XREF-02", "name": "Extracted Document vs Form Cross-Reference", "countries": "OCR/PDF vs Intake Payload"},
            ],
        }

    return app


app = create_app()
