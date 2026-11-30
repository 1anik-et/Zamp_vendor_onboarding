"""SQLite database layer for VeriFlow vendor registry, watchlist, and onboarding run logs."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Optional

from app.models import OnboardingDecision

DEFAULT_DB_PATH = Path(os.getenv("DB_PATH", "data/veriflow.db"))


def normalize_token(value: str) -> str:
    """Normalize an identifier by stripping whitespace and punctuation and uppercasing."""
    return re.sub(r"[^A-Z0-9]", "", value.upper())


def compute_bank_fingerprint(routing_or_swift: str, account_or_iban: str) -> str:
    """Compute a deterministic SHA-256 fingerprint for a bank account + routing pair."""
    canonical = f"{normalize_token(routing_or_swift)}|{normalize_token(account_or_iban)}"
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def mask_account(account_or_iban: str) -> str:
    """Mask all but the last 4 characters of a bank account or IBAN."""
    clean = re.sub(r"\s+", "", account_or_iban)
    if len(clean) <= 4:
        return "****"
    return f"{'*' * max(4, len(clean) - 4)}{clean[-4:]}"


class Database:
    """Thread-safe SQLite repository for vendors, watchlists, and run audit records."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = Path(db_path) if db_path else Path(os.getenv("DB_PATH", "data/veriflow.db"))
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def initialize(self) -> None:
        """Create schema tables and seed realistic approved vendors and watchlist entries."""
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS approved_vendors (
                    vendor_id TEXT PRIMARY KEY,
                    legal_entity_name TEXT NOT NULL,
                    country TEXT NOT NULL,
                    tax_id_norm TEXT NOT NULL,
                    bank_fingerprint TEXT NOT NULL,
                    bank_account_masked TEXT NOT NULL,
                    bank_name TEXT NOT NULL,
                    website_domain TEXT,
                    status TEXT NOT NULL DEFAULT 'ACTIVE',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS sanctions_watchlist (
                    entry_id TEXT PRIMARY KEY,
                    entity_name TEXT NOT NULL,
                    country TEXT NOT NULL,
                    list_source TEXT NOT NULL,
                    sector TEXT NOT NULL,
                    reason TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS onboarding_runs (
                    run_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    vendor_name TEXT NOT NULL,
                    legal_entity_name TEXT NOT NULL,
                    country TEXT NOT NULL,
                    status TEXT NOT NULL,
                    risk_score INTEGER NOT NULL,
                    risk_tier TEXT NOT NULL,
                    ai_mode TEXT NOT NULL,
                    total_duration_ms INTEGER NOT NULL,
                    decision_json TEXT NOT NULL
                );
                """
            )
            self._seed_defaults(conn)

    def _seed_defaults(self, conn: sqlite3.Connection) -> None:
        now = datetime.now(timezone.utc).isoformat()
        vendors = [
            (
                "VND-1001",
                "CloudScale Hosting Inc.",
                "US",
                normalize_token("94-3819204"),
                compute_bank_fingerprint("121000358", "8840192837"),
                mask_account("8840192837"),
                "Bank of America",
                "cloudscalehosting.io",
                "ACTIVE",
                now,
            ),
            (
                "VND-1002",
                "Kestrel Data Services Pvt. Ltd.",
                "IN",
                normalize_token("27AAACR5055K1Z7"),
                compute_bank_fingerprint("HDFC0000240", "50200048192011"),
                mask_account("50200048192011"),
                "HDFC Bank Ltd.",
                "kestreldata.in",
                "ACTIVE",
                now,
            ),
            (
                "VND-1003",
                "Bavaria Precision Tools GmbH",
                "DE",
                normalize_token("DE194820193"),
                compute_bank_fingerprint("DEUTDEFF", "DE89370400440532013000"),
                mask_account("DE89370400440532013000"),
                "Deutsche Bank AG",
                "bavariaprecision.de",
                "ACTIVE",
                now,
            ),
            (
                "VND-1004",
                "Thames Security Advisors Ltd.",
                "GB",
                normalize_token("GB829104821"),
                compute_bank_fingerprint("BARCGB22", "GB82WEST12345698765432"),
                mask_account("GB82WEST12345698765432"),
                "Barclays Bank UK",
                "thamessec.co.uk",
                "ACTIVE",
                now,
            ),
        ]
        conn.executemany(
            """
            INSERT OR IGNORE INTO approved_vendors (
                vendor_id, legal_entity_name, country, tax_id_norm,
                bank_fingerprint, bank_account_masked, bank_name, website_domain,
                status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            vendors,
        )

        watchlist = [
            (
                "WL-401",
                "Meridian Maritime Trading Ltd.",
                "PA",
                "OFAC SDN / EU Maritime Sanctions",
                "Maritime Shipping & Freight",
                "Designated for sanctioned dual-use cargo transshipment violations.",
            ),
            (
                "WL-402",
                "Volga Petrochemical Group",
                "RU",
                "EU Asset Freeze List",
                "Energy & Petrochemicals",
                "Restricted state-linked petrochemical conglomerate.",
            ),
            (
                "WL-403",
                "Orion Defense Logistics LLC",
                "AE",
                "BIS Entity List",
                "Defense Procurement",
                "Unauthorized defense technology intermediary.",
            ),
            (
                "WL-404",
                "RedStar Commodity Clearing Ltd.",
                "HK",
                "UK HMT Financial Sanctions",
                "Commodity Finance",
                "Shell clearinghouse flagged for sanctions evasion.",
            ),
        ]
        conn.executemany(
            """
            INSERT OR IGNORE INTO sanctions_watchlist (
                entry_id, entity_name, country, list_source, sector, reason
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            watchlist,
        )

    def get_approved_vendors(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM approved_vendors ORDER BY created_at DESC, vendor_id ASC"
            ).fetchall()
            return [dict(r) for r in rows]

    def get_watchlist(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM sanctions_watchlist ORDER BY entry_id ASC").fetchall()
            return [dict(r) for r in rows]

    def save_run(self, decision: OnboardingDecision) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO onboarding_runs (
                    run_id, created_at, vendor_name, legal_entity_name, country,
                    status, risk_score, risk_tier, ai_mode, total_duration_ms, decision_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    decision.run_id,
                    decision.created_at,
                    decision.submission.vendor_name,
                    decision.submission.legal_entity_name,
                    decision.submission.country.upper(),
                    decision.status,
                    decision.risk_score,
                    decision.risk_tier,
                    decision.ai_mode,
                    decision.total_duration_ms,
                    decision.model_dump_json(),
                ),
            )

    def register_approved_vendor(self, decision: OnboardingDecision) -> Optional[str]:
        """Insert a newly approved vendor into the active vendor registry if not already present."""
        if decision.status != "APPROVED":
            return None
        sub = decision.submission
        tax_norm = normalize_token(sub.tax_id)
        fp = compute_bank_fingerprint(sub.routing_or_swift, sub.account_number_or_iban)
        domain = ""
        if sub.website:
            domain = re.sub(r"^https?://(www\.)?", "", sub.website.strip().lower()).split("/")[0]
        vendor_id = f"VND-{decision.run_id.split('-')[-1]}"
        with self.connect() as conn:
            existing = conn.execute(
                "SELECT vendor_id FROM approved_vendors WHERE tax_id_norm = ? AND bank_fingerprint = ?",
                (tax_norm, fp),
            ).fetchone()
            if existing:
                return existing["vendor_id"]
            conn.execute(
                """
                INSERT INTO approved_vendors (
                    vendor_id, legal_entity_name, country, tax_id_norm,
                    bank_fingerprint, bank_account_masked, bank_name, website_domain,
                    status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'ACTIVE', ?)
                """,
                (
                    vendor_id,
                    sub.legal_entity_name,
                    sub.country.upper(),
                    tax_norm,
                    fp,
                    mask_account(sub.account_number_or_iban),
                    sub.bank_name,
                    domain or None,
                    decision.created_at,
                ),
            )
            return vendor_id

    def list_runs(self, status_filter: Optional[str] = None, limit: int = 100) -> list[dict[str, Any]]:
        with self.connect() as conn:
            if status_filter and status_filter.upper() in {"APPROVED", "PENDING", "REJECTED"}:
                rows = conn.execute(
                    """
                    SELECT run_id, created_at, vendor_name, legal_entity_name, country,
                           status, risk_score, risk_tier, ai_mode, total_duration_ms, decision_json
                    FROM onboarding_runs
                    WHERE status = ?
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (status_filter.upper(), limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT run_id, created_at, vendor_name, legal_entity_name, country,
                           status, risk_score, risk_tier, ai_mode, total_duration_ms, decision_json
                    FROM onboarding_runs
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
            results = []
            for row in rows:
                item = dict(row)
                payload = json.loads(item.pop("decision_json"))
                item["decision_headline"] = payload.get("decision_headline", "")
                item["discrepancies_count"] = len(payload.get("discrepancies", []))
                item["documents_count"] = len(payload.get("extracted_documents", []))
                results.append(item)
            return results

    def get_run(self, run_id: str) -> Optional[OnboardingDecision]:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT decision_json FROM onboarding_runs WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            if not row:
                return None
            return OnboardingDecision.model_validate_json(row["decision_json"])

    def get_dashboard_metrics(self) -> dict[str, Any]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT status, risk_score, total_duration_ms FROM onboarding_runs"
            ).fetchall()
        total = len(rows)
        counts = {"APPROVED": 0, "PENDING": 0, "REJECTED": 0}
        for r in rows:
            if r["status"] in counts:
                counts[r["status"]] += 1
        avg_risk = round(sum(r["risk_score"] for r in rows) / total, 1) if total else 0.0
        avg_ms = round(sum(r["total_duration_ms"] for r in rows) / total) if total else 0
        return {
            "total_runs": total,
            "approved": counts["APPROVED"],
            "pending": counts["PENDING"],
            "rejected": counts["REJECTED"],
            "avg_risk_score": avg_risk,
            "avg_duration_ms": avg_ms,
        }
