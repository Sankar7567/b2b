"""Parameterized repository operations for all RADAR SQLite tables."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from radar.database.connection import Database
from radar.utils.normalization import utc_now_iso


def _row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return dict(row)


def _rows_to_dicts(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [dict(r) for r in rows]


_LEAD_ALLOWED_UPDATE_FIELDS = frozenset(
    {
        "business_name",
        "industry",
        "sub_industry",
        "website",
        "domain",
        "city",
        "state",
        "country",
        "public_email",
        "public_phone",
        "contact_person",
        "contact_role",
        "source_url",
        "source_type",
        "qualification_score",
        "qualification_status",
        "lifecycle_status",
        "research_status",
        "notes",
        "campaign_id",
        "is_demo",
        "score_breakdown_json",
        "research_summary",
        "last_researched_at",
        "last_research_error",
        "last_contacted_at",
        "won_confirmed_at",
        "won_notes",
        "follow_up_at",
        "follow_up_note",
        "contact_verification_status",
        "priority_tier",
        "discovery_query",
        "email_source_url",
        "business_category",
        "industry_profile",
        "discovery_source",
        "contact_provenance",
    }
)

_OUTREACH_ALLOWED_UPDATE_FIELDS = frozenset(
    {
        "subject",
        "body",
        "channel",
        "variant",
        "recipient_email",
        "status",
        "relevance_explanation",
        "validation_warnings_json",
        "generation_mode",
        "approved_at",
        "rejected_at",
        "rejection_reason",
        "sent_at",
        "provider_draft_id",
        "provider_message_id",
        "idempotency_key",
        "last_error",
        "bounced_at",
        "bounce_reason",
    }
)


class RadarRepository:
    """Data access layer isolating all SQL queries from domain logic and UI."""

    def __init__(self, db: Database) -> None:
        self.db = db

    # ------------------------------------------------------------------
    # Campaigns
    # ------------------------------------------------------------------
    def create_campaign(
        self,
        name: str,
        industry: str = "",
        target_location: str = "",
        campaign_description: str = "",
        status: str = "ACTIVE",
    ) -> int:
        now = utc_now_iso()
        with self.db.transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO campaigns (name, industry, target_location, campaign_description, created_at, status)
                VALUES (?, ?, ?, ?, ?, ?);
                """,
                (name.strip(), industry.strip(), target_location.strip(), campaign_description.strip(), now, status),
            )
            return int(cur.lastrowid)

    def get_campaign(self, campaign_id: int) -> dict[str, Any] | None:
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM campaigns WHERE id = ?;", (campaign_id,)).fetchone()
            return _row_to_dict(row)

    def get_campaign_by_name(self, name: str) -> dict[str, Any] | None:
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM campaigns WHERE name = ?;", (name.strip(),)).fetchone()
            return _row_to_dict(row)

    def list_campaigns(self) -> list[dict[str, Any]]:
        with self.db.connect() as conn:
            rows = conn.execute("SELECT * FROM campaigns ORDER BY created_at DESC, id DESC;").fetchall()
            return _rows_to_dicts(rows)

    def update_campaign_status(self, campaign_id: int, status: str) -> bool:
        with self.db.transaction() as conn:
            cur = conn.execute(
                "UPDATE campaigns SET status = ? WHERE id = ?;",
                (status, campaign_id),
            )
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Leads
    # ------------------------------------------------------------------
    def create_lead(self, data: dict[str, Any]) -> int:
        now = utc_now_iso()
        with self.db.transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO leads (
                    business_name, industry, sub_industry, website, domain,
                    city, state, country, public_email, public_phone,
                    contact_person, contact_role, source_url, source_type,
                    discovered_at, updated_at, qualification_score,
                    qualification_status, lifecycle_status, research_status,
                    notes, campaign_id, is_demo,
                    contact_verification_status, priority_tier, discovery_query, email_source_url,
                    business_category, industry_profile, discovery_source, contact_provenance
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    data["business_name"],
                    data.get("industry", ""),
                    data.get("sub_industry", ""),
                    data.get("website", ""),
                    data.get("domain", ""),
                    data.get("city", ""),
                    data.get("state", ""),
                    data.get("country", "India"),
                    data.get("public_email", ""),
                    data.get("public_phone", ""),
                    data.get("contact_person", ""),
                    data.get("contact_role", ""),
                    data.get("source_url", ""),
                    data.get("source_type", "manual"),
                    data.get("discovered_at", now),
                    now,
                    int(data.get("qualification_score", 0)),
                    data.get("qualification_status", "Needs manual review"),
                    data.get("lifecycle_status", "NEW"),
                    data.get("research_status", "NOT_STARTED"),
                    data.get("notes", ""),
                    data.get("campaign_id"),
                    1 if data.get("is_demo") else 0,
                    data.get("contact_verification_status")
                    or ("unverified_manual" if data.get("public_email") else "missing"),
                    data.get("priority_tier", "LOW"),
                    data.get("discovery_query", ""),
                    data.get("email_source_url", ""),
                    data.get("business_category", ""),
                    data.get("industry_profile", ""),
                    data.get("discovery_source", ""),
                    data.get("contact_provenance", ""),
                ),
            )
            return int(cur.lastrowid)

    def get_lead(self, lead_id: int) -> dict[str, Any] | None:
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM leads WHERE id = ?;", (lead_id,)).fetchone()
            return _row_to_dict(row)

    def update_lead(self, lead_id: int, updates: dict[str, Any]) -> bool:
        filtered = {k: v for k, v in updates.items() if k in _LEAD_ALLOWED_UPDATE_FIELDS}
        if not filtered:
            return False
        if "is_demo" in filtered:
            filtered["is_demo"] = 1 if filtered["is_demo"] else 0
        filtered["updated_at"] = utc_now_iso()

        assignments = ", ".join(f"{col} = ?" for col in filtered)
        params = list(filtered.values()) + [lead_id]
        with self.db.transaction() as conn:
            cur = conn.execute(f"UPDATE leads SET {assignments} WHERE id = ?;", params)
            return cur.rowcount > 0

    def delete_lead(self, lead_id: int) -> bool:
        with self.db.transaction() as conn:
            cur = conn.execute("DELETE FROM leads WHERE id = ?;", (lead_id,))
            return cur.rowcount > 0

    def delete_demo_leads(self) -> int:
        with self.db.transaction() as conn:
            cur = conn.execute("DELETE FROM leads WHERE is_demo = 1;")
            return cur.rowcount

    def list_leads(
        self,
        *,
        search: str = "",
        lifecycle_statuses: list[str] | None = None,
        qualification_statuses: list[str] | None = None,
        industry: str = "",
        location: str = "",
        city: str = "",
        state: str = "",
        priority_tiers: list[str] | None = None,
        verification_statuses: list[str] | None = None,
        has_email: str = "all",  # "all" | "with_email" | "without_email"
        min_score: int | None = None,
        max_score: int | None = None,
        campaign_id: int | None = None,
        include_demo: bool = True,
        only_demo: bool = False,
        discovered_from: str = "",
        discovered_to: str = "",
        contacted_from: str = "",
        contacted_to: str = "",
        research_status: str = "",
        limit: int = 1000,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []

        if only_demo:
            clauses.append("is_demo = 1")
        elif not include_demo:
            clauses.append("is_demo = 0")

        if search.strip():
            like = f"%{search.strip()}%"
            clauses.append(
                "(business_name LIKE ? OR domain LIKE ? OR public_email LIKE ? "
                "OR city LIKE ? OR state LIKE ? OR sub_industry LIKE ? OR notes LIKE ?)"
            )
            params.extend([like] * 7)

        if lifecycle_statuses:
            placeholders = ", ".join("?" for _ in lifecycle_statuses)
            clauses.append(f"lifecycle_status IN ({placeholders})")
            params.extend(lifecycle_statuses)

        if qualification_statuses:
            placeholders = ", ".join("?" for _ in qualification_statuses)
            clauses.append(f"qualification_status IN ({placeholders})")
            params.extend(qualification_statuses)

        if industry.strip():
            like_ind = f"%{industry.strip()}%"
            clauses.append("(industry LIKE ? OR sub_industry LIKE ?)")
            params.extend([like_ind, like_ind])

        if location.strip():
            like_loc = f"%{location.strip()}%"
            clauses.append("(city LIKE ? OR state LIKE ? OR country LIKE ?)")
            params.extend([like_loc, like_loc, like_loc])

        if city.strip():
            clauses.append("city LIKE ?")
            params.append(f"%{city.strip()}%")

        if state.strip():
            clauses.append("state LIKE ?")
            params.append(f"%{state.strip()}%")

        if priority_tiers:
            placeholders = ", ".join("?" for _ in priority_tiers)
            clauses.append(f"priority_tier IN ({placeholders})")
            params.extend(priority_tiers)

        if verification_statuses:
            placeholders = ", ".join("?" for _ in verification_statuses)
            clauses.append(f"contact_verification_status IN ({placeholders})")
            params.extend(verification_statuses)

        if has_email == "with_email":
            clauses.append("public_email != ''")
        elif has_email == "without_email":
            clauses.append("public_email = ''")

        if min_score is not None:
            clauses.append("qualification_score >= ?")
            params.append(int(min_score))

        if max_score is not None:
            clauses.append("qualification_score <= ?")
            params.append(int(max_score))

        if campaign_id is not None:
            clauses.append("campaign_id = ?")
            params.append(int(campaign_id))

        if discovered_from:
            clauses.append("substr(discovered_at, 1, 10) >= ?")
            params.append(discovered_from[:10])

        if discovered_to:
            clauses.append("substr(discovered_at, 1, 10) <= ?")
            params.append(discovered_to[:10])

        if contacted_from:
            clauses.append("last_contacted_at IS NOT NULL AND substr(last_contacted_at, 1, 10) >= ?")
            params.append(contacted_from[:10])

        if contacted_to:
            clauses.append("last_contacted_at IS NOT NULL AND substr(last_contacted_at, 1, 10) <= ?")
            params.append(contacted_to[:10])

        if research_status.strip():
            clauses.append("research_status = ?")
            params.append(research_status.strip())

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = (
            f"SELECT * FROM leads {where_sql} "
            "ORDER BY qualification_score DESC, updated_at DESC, id DESC LIMIT ?;"
        )
        params.append(int(limit))

        with self.db.connect() as conn:
            rows = conn.execute(sql, params).fetchall()
            return _rows_to_dicts(rows)

    def find_leads_for_dedup(self) -> list[dict[str, Any]]:
        with self.db.connect() as conn:
            rows = conn.execute(
                """
                SELECT id, business_name, domain, website, public_email, public_phone,
                       city, state, country, is_demo, industry, sub_industry,
                       contact_person, contact_role, notes
                FROM leads;
                """
            ).fetchall()
            return _rows_to_dicts(rows)

    # ------------------------------------------------------------------
    # Duplicate reviews
    # ------------------------------------------------------------------
    def create_duplicate_review(
        self,
        incoming_payload: dict[str, Any],
        candidate_lead_id: int,
        match_signals: list[str],
        match_type: str,
    ) -> int:
        with self.db.transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO duplicate_reviews (
                    incoming_payload_json, candidate_lead_id, match_signals_json,
                    match_type, status, created_at
                ) VALUES (?, ?, ?, ?, 'pending', ?);
                """,
                (
                    json.dumps(incoming_payload, ensure_ascii=False),
                    candidate_lead_id,
                    json.dumps(match_signals, ensure_ascii=False),
                    match_type,
                    utc_now_iso(),
                ),
            )
            return int(cur.lastrowid)

    def list_duplicate_reviews(self, status: str = "pending") -> list[dict[str, Any]]:
        with self.db.connect() as conn:
            if status == "all":
                rows = conn.execute(
                    """
                    SELECT dr.*, l.business_name AS candidate_business_name,
                           l.domain AS candidate_domain, l.public_email AS candidate_email,
                           l.city AS candidate_city, l.state AS candidate_state
                    FROM duplicate_reviews dr
                    JOIN leads l ON l.id = dr.candidate_lead_id
                    ORDER BY dr.created_at DESC, dr.id DESC;
                    """
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT dr.*, l.business_name AS candidate_business_name,
                           l.domain AS candidate_domain, l.public_email AS candidate_email,
                           l.city AS candidate_city, l.state AS candidate_state
                    FROM duplicate_reviews dr
                    JOIN leads l ON l.id = dr.candidate_lead_id
                    WHERE dr.status = ?
                    ORDER BY dr.created_at DESC, dr.id DESC;
                    """,
                    (status,),
                ).fetchall()
            return _rows_to_dicts(rows)

    def get_duplicate_review(self, review_id: int) -> dict[str, Any] | None:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM duplicate_reviews WHERE id = ?;", (review_id,)
            ).fetchone()
            return _row_to_dict(row)

    def resolve_duplicate_review(
        self, review_id: int, status: str, resolution_note: str = ""
    ) -> bool:
        with self.db.transaction() as conn:
            cur = conn.execute(
                """
                UPDATE duplicate_reviews
                SET status = ?, resolution_note = ?, resolved_at = ?
                WHERE id = ?;
                """,
                (status, resolution_note, utc_now_iso(), review_id),
            )
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Research records
    # ------------------------------------------------------------------
    def add_research_record(
        self,
        *,
        lead_id: int,
        page_url: str,
        page_title: str = "",
        extracted_content: str = "",
        observation: str = "",
        evidence: str = "",
        confidence: str = "medium",
        record_type: str = "observation",
        page_kind: str = "other",
        content_hash: str = "",
    ) -> int:
        with self.db.transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO research_records (
                    lead_id, page_url, page_title, extracted_content, observation,
                    evidence, confidence, record_type, page_kind, content_hash, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    lead_id,
                    page_url,
                    page_title,
                    extracted_content,
                    observation,
                    evidence,
                    confidence,
                    record_type,
                    page_kind,
                    content_hash,
                    utc_now_iso(),
                ),
            )
            return int(cur.lastrowid)

    def replace_research_records(
        self, lead_id: int, records: list[dict[str, Any]]
    ) -> list[int]:
        """Atomically replace research records for a lead upon a fresh research run."""
        now = utc_now_iso()
        ids: list[int] = []
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM research_records WHERE lead_id = ?;", (lead_id,))
            for rec in records:
                cur = conn.execute(
                    """
                    INSERT INTO research_records (
                        lead_id, page_url, page_title, extracted_content, observation,
                        evidence, confidence, record_type, page_kind, content_hash, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        lead_id,
                        rec["page_url"],
                        rec.get("page_title", ""),
                        rec.get("extracted_content", ""),
                        rec.get("observation", ""),
                        rec.get("evidence", ""),
                        rec.get("confidence", "medium"),
                        rec.get("record_type", "observation"),
                        rec.get("page_kind", "other"),
                        rec.get("content_hash", ""),
                        now,
                    ),
                )
                ids.append(int(cur.lastrowid))
        return ids

    def list_research_records(
        self, lead_id: int, record_type: str | None = None
    ) -> list[dict[str, Any]]:
        with self.db.connect() as conn:
            if record_type:
                rows = conn.execute(
                    """
                    SELECT * FROM research_records
                    WHERE lead_id = ? AND record_type = ?
                    ORDER BY id ASC;
                    """,
                    (lead_id, record_type),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM research_records WHERE lead_id = ? ORDER BY id ASC;",
                    (lead_id,),
                ).fetchall()
            return _rows_to_dicts(rows)

    # ------------------------------------------------------------------
    # HTTP Cache
    # ------------------------------------------------------------------
    def get_cached_page(self, url: str) -> dict[str, Any] | None:
        now = utc_now_iso()
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM http_cache WHERE url = ? AND expires_at > ?;",
                (url, now),
            ).fetchone()
            return _row_to_dict(row)

    def put_cached_page(
        self,
        *,
        url: str,
        final_url: str,
        status_code: int,
        content_type: str,
        body: str,
        expires_at: str,
    ) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO http_cache (url, final_url, status_code, content_type, body, fetched_at, expires_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(url) DO UPDATE SET
                    final_url = excluded.final_url,
                    status_code = excluded.status_code,
                    content_type = excluded.content_type,
                    body = excluded.body,
                    fetched_at = excluded.fetched_at,
                    expires_at = excluded.expires_at;
                """,
                (url, final_url, status_code, content_type, body, utc_now_iso(), expires_at),
            )

    def clear_http_cache(self) -> int:
        with self.db.transaction() as conn:
            cur = conn.execute("DELETE FROM http_cache;")
            return cur.rowcount

    # ------------------------------------------------------------------
    # Outreach messages
    # ------------------------------------------------------------------
    def create_outreach_message(self, data: dict[str, Any]) -> int:
        now = utc_now_iso()
        with self.db.transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO outreach_messages (
                    lead_id, subject, body, channel, variant, recipient_email,
                    status, relevance_explanation, validation_warnings_json,
                    generation_mode, created_at, updated_at, idempotency_key
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    data["lead_id"],
                    data["subject"],
                    data["body"],
                    data.get("channel", "email"),
                    data.get("variant", "standard"),
                    data.get("recipient_email", ""),
                    data.get("status", "DRAFT"),
                    data.get("relevance_explanation", ""),
                    json.dumps(data.get("validation_warnings", []), ensure_ascii=False),
                    data.get("generation_mode", "deterministic"),
                    now,
                    now,
                    data.get("idempotency_key"),
                ),
            )
            return int(cur.lastrowid)

    def get_outreach_message(self, message_id: int) -> dict[str, Any] | None:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM outreach_messages WHERE id = ?;", (message_id,)
            ).fetchone()
            return _row_to_dict(row)

    def update_outreach_message(self, message_id: int, updates: dict[str, Any]) -> bool:
        filtered = {k: v for k, v in updates.items() if k in _OUTREACH_ALLOWED_UPDATE_FIELDS}
        if not filtered:
            return False
        filtered["updated_at"] = utc_now_iso()
        assignments = ", ".join(f"{col} = ?" for col in filtered)
        params = list(filtered.values()) + [message_id]
        with self.db.transaction() as conn:
            cur = conn.execute(
                f"UPDATE outreach_messages SET {assignments} WHERE id = ?;", params
            )
            return cur.rowcount > 0

    def claim_outreach_for_sending(self, message_id: int, idempotency_key: str) -> bool:
        """Atomically transition an approved message to SENDING to prevent double sends."""
        with self.db.transaction() as conn:
            cur = conn.execute(
                """
                UPDATE outreach_messages
                SET status = 'SENDING', idempotency_key = ?, updated_at = ?, last_error = ''
                WHERE id = ? AND status IN ('APPROVED', 'GMAIL_DRAFT_CREATED')
                  AND sent_at IS NULL AND provider_message_id = '';
                """,
                (idempotency_key, utc_now_iso(), message_id),
            )
            return cur.rowcount == 1

    def list_outreach_messages(
        self,
        *,
        lead_id: int | None = None,
        status: str = "",
        include_demo: bool = True,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if lead_id is not None:
            clauses.append("m.lead_id = ?")
            params.append(lead_id)
        if status.strip():
            clauses.append("m.status = ?")
            params.append(status.strip())
        if not include_demo:
            clauses.append("l.is_demo = 0")
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
            SELECT m.*, l.business_name, l.domain, l.lifecycle_status, l.is_demo
            FROM outreach_messages m
            JOIN leads l ON l.id = m.lead_id
            {where_sql}
            ORDER BY m.updated_at DESC, m.id DESC;
        """
        with self.db.connect() as conn:
            rows = conn.execute(sql, params).fetchall()
            return _rows_to_dicts(rows)

    def has_sent_message_to_lead_or_email(
        self, lead_id: int, recipient_email: str, exclude_message_id: int | None = None
    ) -> bool:
        with self.db.connect() as conn:
            if exclude_message_id is not None:
                row = conn.execute(
                    """
                    SELECT 1 FROM outreach_messages
                    WHERE status = 'SENT' AND id != ?
                      AND (lead_id = ? OR (recipient_email != '' AND recipient_email = ?))
                    LIMIT 1;
                    """,
                    (exclude_message_id, lead_id, recipient_email),
                ).fetchone()
            else:
                row = conn.execute(
                    """
                    SELECT 1 FROM outreach_messages
                    WHERE status = 'SENT'
                      AND (lead_id = ? OR (recipient_email != '' AND recipient_email = ?))
                    LIMIT 1;
                    """,
                    (lead_id, recipient_email),
                ).fetchone()
            return row is not None

    # ------------------------------------------------------------------
    # CRM Activities
    # ------------------------------------------------------------------
    def add_activity(
        self,
        *,
        lead_id: int,
        activity_type: str,
        description: str,
        metadata: dict[str, Any] | None = None,
        timestamp: str | None = None,
    ) -> int:
        with self.db.transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO crm_activities (lead_id, activity_type, description, metadata_json, timestamp)
                VALUES (?, ?, ?, ?, ?);
                """,
                (
                    lead_id,
                    activity_type,
                    description,
                    json.dumps(metadata or {}, ensure_ascii=False),
                    timestamp or utc_now_iso(),
                ),
            )
            return int(cur.lastrowid)

    def list_activities(
        self, lead_id: int | None = None, limit: int = 200
    ) -> list[dict[str, Any]]:
        with self.db.connect() as conn:
            if lead_id is not None:
                rows = conn.execute(
                    """
                    SELECT a.*, l.business_name
                    FROM crm_activities a
                    JOIN leads l ON l.id = a.lead_id
                    WHERE a.lead_id = ?
                    ORDER BY a.timestamp DESC, a.id DESC
                    LIMIT ?;
                    """,
                    (lead_id, int(limit)),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT a.*, l.business_name
                    FROM crm_activities a
                    JOIN leads l ON l.id = a.lead_id
                    ORDER BY a.timestamp DESC, a.id DESC
                    LIMIT ?;
                    """,
                    (int(limit),),
                ).fetchall()
            return _rows_to_dicts(rows)

    # ------------------------------------------------------------------
    # Follow-ups
    # ------------------------------------------------------------------
    def create_follow_up(self, lead_id: int, due_at: str, note: str = "") -> int:
        with self.db.transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO follow_ups (lead_id, due_at, note, status, created_at)
                VALUES (?, ?, ?, 'open', ?);
                """,
                (lead_id, due_at, note.strip(), utc_now_iso()),
            )
            conn.execute(
                "UPDATE leads SET follow_up_at = ?, follow_up_note = ?, updated_at = ? WHERE id = ?;",
                (due_at, note.strip(), utc_now_iso(), lead_id),
            )
            return int(cur.lastrowid)

    def list_follow_ups(
        self, *, status: str = "open", include_demo: bool = True
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if status != "all":
            clauses.append("f.status = ?")
            params.append(status)
        if not include_demo:
            clauses.append("l.is_demo = 0")
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
            SELECT f.*, l.business_name, l.lifecycle_status, l.public_email, l.is_demo
            FROM follow_ups f
            JOIN leads l ON l.id = f.lead_id
            {where_sql}
            ORDER BY f.due_at ASC, f.id ASC;
        """
        with self.db.connect() as conn:
            rows = conn.execute(sql, params).fetchall()
            return _rows_to_dicts(rows)

    def update_follow_up_status(self, follow_up_id: int, status: str) -> bool:
        completed_at = utc_now_iso() if status in ("done", "cancelled") else None
        with self.db.transaction() as conn:
            cur = conn.execute(
                "UPDATE follow_ups SET status = ?, completed_at = ? WHERE id = ?;",
                (status, completed_at, follow_up_id),
            )
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Suppression records
    # ------------------------------------------------------------------
    def add_suppression(
        self, *, email: str = "", business_domain: str = "", reason: str = ""
    ) -> int:
        with self.db.transaction() as conn:
            # Return existing ID if already suppressed.
            if email and not business_domain:
                existing = conn.execute(
                    "SELECT id FROM suppression_records WHERE email = ?;", (email,)
                ).fetchone()
                if existing:
                    return int(existing["id"])
            if business_domain and not email:
                existing = conn.execute(
                    "SELECT id FROM suppression_records WHERE business_domain = ?;",
                    (business_domain,),
                ).fetchone()
                if existing:
                    return int(existing["id"])
            if email and business_domain:
                existing = conn.execute(
                    "SELECT id FROM suppression_records WHERE email = ? OR business_domain = ?;",
                    (email, business_domain),
                ).fetchone()
                if existing:
                    return int(existing["id"])

            cur = conn.execute(
                """
                INSERT INTO suppression_records (email, business_domain, reason, created_at)
                VALUES (?, ?, ?, ?);
                """,
                (email, business_domain, reason or "Opt-out / do not contact", utc_now_iso()),
            )
            return int(cur.lastrowid)

    def list_suppressions(self) -> list[dict[str, Any]]:
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM suppression_records ORDER BY created_at DESC, id DESC;"
            ).fetchall()
            return _rows_to_dicts(rows)

    def delete_suppression(self, suppression_id: int) -> bool:
        with self.db.transaction() as conn:
            cur = conn.execute(
                "DELETE FROM suppression_records WHERE id = ?;", (suppression_id,)
            )
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------
    def get_setting(self, key: str, default: Any = None) -> Any:
        with self.db.connect() as conn:
            row = conn.execute("SELECT value_json FROM settings WHERE key = ?;", (key,)).fetchone()
            if row is None:
                return default
            try:
                return json.loads(row["value_json"])
            except json.JSONDecodeError:
                return default

    def set_setting(self, key: str, value: Any) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO settings (key, value_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value_json = excluded.value_json,
                    updated_at = excluded.updated_at;
                """,
                (key, json.dumps(value, ensure_ascii=False), utc_now_iso()),
            )

    def get_all_settings(self) -> dict[str, Any]:
        with self.db.connect() as conn:
            rows = conn.execute("SELECT key, value_json FROM settings;").fetchall()
        result: dict[str, Any] = {}
        for row in rows:
            try:
                result[row["key"]] = json.loads(row["value_json"])
            except json.JSONDecodeError:
                continue
        return result

    # ------------------------------------------------------------------
    # Analytics aggregations (real DB values only)
    # ------------------------------------------------------------------
    def count_leads_by_lifecycle(self, *, include_demo: bool = False) -> dict[str, int]:
        where = "" if include_demo else "WHERE is_demo = 0"
        with self.db.connect() as conn:
            rows = conn.execute(
                f"SELECT lifecycle_status, COUNT(*) AS cnt FROM leads {where} GROUP BY lifecycle_status;"
            ).fetchall()
        return {row["lifecycle_status"]: int(row["cnt"]) for row in rows}

    def count_leads_by_qualification(self, *, include_demo: bool = False) -> dict[str, int]:
        where = "" if include_demo else "WHERE is_demo = 0"
        with self.db.connect() as conn:
            rows = conn.execute(
                f"SELECT qualification_status, COUNT(*) AS cnt FROM leads {where} GROUP BY qualification_status;"
            ).fetchall()
        return {row["qualification_status"]: int(row["cnt"]) for row in rows}

    def count_outreach_by_status(self, *, include_demo: bool = False) -> dict[str, int]:
        where = "" if include_demo else "WHERE l.is_demo = 0"
        with self.db.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT m.status, COUNT(*) AS cnt
                FROM outreach_messages m
                JOIN leads l ON l.id = m.lead_id
                {where}
                GROUP BY m.status;
                """
            ).fetchall()
        return {row["status"]: int(row["cnt"]) for row in rows}

    def count_demo_leads(self) -> int:
        with self.db.connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM leads WHERE is_demo = 1;").fetchone()
            return int(row["cnt"])

    def campaign_performance(self, *, include_demo: bool = False) -> list[dict[str, Any]]:
        demo_clause = "" if include_demo else "AND l.is_demo = 0"
        with self.db.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT c.id, c.name, c.industry, c.target_location, c.status,
                       COUNT(l.id) AS total_leads,
                       SUM(CASE WHEN l.lifecycle_status IN (
                           'QUALIFIED','DRAFT_READY','APPROVED','CONTACTED','REPLIED',
                           'INTERESTED','DEMO_SCHEDULED','PROPOSAL_SENT','NEGOTIATING','WON'
                       ) THEN 1 ELSE 0 END) AS qualified_leads,
                       SUM(CASE WHEN l.lifecycle_status IN (
                           'CONTACTED','REPLIED','INTERESTED','DEMO_SCHEDULED',
                           'PROPOSAL_SENT','NEGOTIATING','WON','LOST'
                       ) THEN 1 ELSE 0 END) AS contacted_leads,
                       SUM(CASE WHEN l.lifecycle_status IN (
                           'REPLIED','INTERESTED','DEMO_SCHEDULED','PROPOSAL_SENT',
                           'NEGOTIATING','WON'
                       ) THEN 1 ELSE 0 END) AS replied_leads,
                       SUM(CASE WHEN l.lifecycle_status = 'WON' THEN 1 ELSE 0 END) AS won_leads
                FROM campaigns c
                LEFT JOIN leads l ON l.campaign_id = c.id {demo_clause}
                GROUP BY c.id
                ORDER BY total_leads DESC, c.created_at DESC;
                """
            ).fetchall()
            return _rows_to_dicts(rows)

    def source_performance(self, *, include_demo: bool = False) -> list[dict[str, Any]]:
        where = "" if include_demo else "WHERE is_demo = 0"
        with self.db.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT source_type,
                       COUNT(*) AS total_leads,
                       ROUND(AVG(qualification_score), 1) AS avg_score,
                       SUM(CASE WHEN lifecycle_status IN (
                           'REPLIED','INTERESTED','DEMO_SCHEDULED','PROPOSAL_SENT',
                           'NEGOTIATING','WON'
                       ) THEN 1 ELSE 0 END) AS replied_leads,
                       SUM(CASE WHEN lifecycle_status = 'WON' THEN 1 ELSE 0 END) AS won_leads
                FROM leads
                {where}
                GROUP BY source_type
                ORDER BY total_leads DESC;
                """
            ).fetchall()
            return _rows_to_dicts(rows)

    # ------------------------------------------------------------------
    # One-time Email Campaigns (v0.2)
    # ------------------------------------------------------------------
    def create_email_campaign(
        self,
        *,
        name: str,
        daily_limit: int = 10,
        variant: str = "standard",
        status: str = "READY",
        notes: str = "",
        industry_profile: str = "",
        service_offer: str = "",
    ) -> int:
        with self.db.transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO email_campaigns (
                    name, daily_limit, variant, status, created_at, notes,
                    industry_profile, service_offer
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    name.strip(),
                    int(daily_limit),
                    variant,
                    status,
                    utc_now_iso(),
                    notes.strip(),
                    industry_profile.strip(),
                    service_offer.strip(),
                ),
            )
            return int(cur.lastrowid)

    def get_email_campaign(self, campaign_id: int) -> dict[str, Any] | None:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM email_campaigns WHERE id = ?;", (campaign_id,)
            ).fetchone()
            return _row_to_dict(row)

    def list_email_campaigns(self) -> list[dict[str, Any]]:
        with self.db.connect() as conn:
            rows = conn.execute(
                """
                SELECT ec.*,
                       COUNT(cr.id) AS recipient_count,
                       SUM(CASE WHEN cr.status = 'SENT' THEN 1 ELSE 0 END) AS sent_count,
                       SUM(CASE WHEN cr.status = 'FAILED' THEN 1 ELSE 0 END) AS failed_count,
                       SUM(CASE WHEN cr.status = 'PENDING' THEN 1 ELSE 0 END) AS pending_count,
                       SUM(CASE WHEN cr.status LIKE 'SKIPPED_%' THEN 1 ELSE 0 END) AS skipped_count
                FROM email_campaigns ec
                LEFT JOIN campaign_recipients cr ON cr.email_campaign_id = ec.id
                GROUP BY ec.id
                ORDER BY ec.created_at DESC, ec.id DESC;
                """
            ).fetchall()
            return _rows_to_dicts(rows)

    def update_email_campaign(
        self,
        campaign_id: int,
        *,
        status: str | None = None,
        launched_at: str | None = None,
        completed_at: str | None = None,
        last_error: str | None = None,
    ) -> bool:
        updates: dict[str, Any] = {}
        if status is not None:
            updates["status"] = status
        if launched_at is not None:
            updates["launched_at"] = launched_at
        if completed_at is not None:
            updates["completed_at"] = completed_at
        if last_error is not None:
            updates["last_error"] = last_error
        if not updates:
            return False
        assignments = ", ".join(f"{k} = ?" for k in updates)
        params = list(updates.values()) + [campaign_id]
        with self.db.transaction() as conn:
            cur = conn.execute(
                f"UPDATE email_campaigns SET {assignments} WHERE id = ?;", params
            )
            return cur.rowcount > 0

    def add_campaign_recipient(
        self,
        *,
        email_campaign_id: int,
        lead_id: int,
        outreach_message_id: int,
        recipient_email: str,
        status: str = "PENDING",
    ) -> int:
        with self.db.transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO campaign_recipients (
                    email_campaign_id, lead_id, outreach_message_id,
                    recipient_email, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?);
                """,
                (
                    email_campaign_id,
                    lead_id,
                    outreach_message_id,
                    recipient_email,
                    status,
                    utc_now_iso(),
                ),
            )
            return int(cur.lastrowid)

    def list_campaign_recipients(self, email_campaign_id: int) -> list[dict[str, Any]]:
        with self.db.connect() as conn:
            rows = conn.execute(
                """
                SELECT cr.*,
                       l.business_name, l.city, l.state, l.qualification_score,
                       l.priority_tier, l.contact_verification_status, l.domain,
                       l.lifecycle_status, l.is_demo,
                       m.subject, m.body, m.status AS message_status, m.variant
                FROM campaign_recipients cr
                JOIN leads l ON l.id = cr.lead_id
                JOIN outreach_messages m ON m.id = cr.outreach_message_id
                WHERE cr.email_campaign_id = ?
                ORDER BY cr.id ASC;
                """,
                (email_campaign_id,),
            ).fetchall()
            return _rows_to_dicts(rows)

    def update_campaign_recipient(
        self,
        recipient_id: int,
        *,
        status: str,
        sent_at: str | None = None,
        provider_message_id: str = "",
        error_message: str = "",
    ) -> bool:
        with self.db.transaction() as conn:
            cur = conn.execute(
                """
                UPDATE campaign_recipients
                SET status = ?, sent_at = ?, provider_message_id = ?, error_message = ?
                WHERE id = ?;
                """,
                (status, sent_at, provider_message_id, error_message, recipient_id),
            )
            return cur.rowcount > 0

    def count_outreach_sent_since(self, iso_cutoff: str) -> int:
        with self.db.connect() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*) AS cnt FROM outreach_messages
                WHERE status = 'SENT' AND sent_at IS NOT NULL AND sent_at >= ?;
                """,
                (iso_cutoff,),
            ).fetchone()
            return int(row["cnt"])

    def count_verified_email_leads(self, *, include_demo: bool = False) -> int:
        demo_clause = "" if include_demo else "AND is_demo = 0"
        with self.db.connect() as conn:
            row = conn.execute(
                f"""
                SELECT COUNT(*) AS cnt FROM leads
                WHERE public_email != ''
                  AND contact_verification_status IN ('verified_website_page', 'listed_public_source')
                  {demo_clause};
                """
            ).fetchone()
            return int(row["cnt"])

    def count_ready_for_outreach_leads(self, *, include_demo: bool = False) -> int:
        demo_clause = "" if include_demo else "AND l.is_demo = 0"
        with self.db.connect() as conn:
            row = conn.execute(
                f"""
                SELECT COUNT(*) AS cnt FROM leads l
                WHERE l.public_email != ''
                  AND l.email_source_url != ''
                  AND l.contact_verification_status IN ('verified_website_page', 'listed_public_source')
                  AND l.qualification_status != 'Unqualified'
                  AND l.lifecycle_status NOT IN ('DO_NOT_CONTACT', 'CONTACTED', 'REPLIED', 'INTERESTED', 'DEMO_SCHEDULED', 'PROPOSAL_SENT', 'NEGOTIATING', 'WON', 'LOST')
                  AND NOT EXISTS (
                      SELECT 1 FROM outreach_messages m
                      WHERE m.status = 'SENT'
                        AND (m.lead_id = l.id OR (m.recipient_email != '' AND m.recipient_email = l.public_email))
                  )
                  {demo_clause};
                """
            ).fetchone()
            return int(row["cnt"])

    def count_bounced_messages(self, *, include_demo: bool = False) -> int:
        demo_clause = "" if include_demo else "AND l.is_demo = 0"
        with self.db.connect() as conn:
            row = conn.execute(
                f"""
                SELECT COUNT(*) AS cnt FROM outreach_messages m
                JOIN leads l ON l.id = m.lead_id
                WHERE m.bounced_at IS NOT NULL AND m.bounced_at != ''
                  {demo_clause};
                """
            ).fetchone()
            return int(row["cnt"])

    def count_manual_review_leads(self, *, include_demo: bool = False) -> int:
        demo_clause = "" if include_demo else "AND is_demo = 0"
        with self.db.connect() as conn:
            row = conn.execute(
                f"""
                SELECT COUNT(*) AS cnt FROM leads
                WHERE qualification_status = 'Needs manual review'
                  {demo_clause};
                """
            ).fetchone()
            return int(row["cnt"])
