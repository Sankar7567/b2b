"""Versioned schema migration runner."""

from __future__ import annotations

from typing import TYPE_CHECKING

from radar.database.schema import (
    SCHEMA_V1_STATEMENTS,
    SCHEMA_V2_STATEMENTS,
    SCHEMA_V3_STATEMENTS,
    SCHEMA_V4_STATEMENTS,
)
from radar.utils.normalization import utc_now_iso

if TYPE_CHECKING:
    from radar.database.connection import Database

MIGRATIONS: list[tuple[int, str, list[str]]] = [
    (1, "initial_radar_v0_1_schema", SCHEMA_V1_STATEMENTS),
    (2, "v0_2_discovery_verification_and_email_campaigns", SCHEMA_V2_STATEMENTS),
    (3, "v0_3_bounce_tracking", SCHEMA_V3_STATEMENTS),
    (4, "v0_4_general_purpose_multi_industry", SCHEMA_V4_STATEMENTS),
]


def run_migrations(db: Database) -> list[int]:
    """Apply all pending migrations in order inside transactions.

    Returns the list of migration versions applied during this call.
    """
    applied_now: list[int] = []
    with db.transaction() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                applied_at TEXT NOT NULL
            );
            """
        )
        rows = conn.execute("SELECT version FROM schema_migrations;").fetchall()
        applied = {int(row["version"]) for row in rows}

        for version, name, statements in MIGRATIONS:
            if version in applied:
                continue
            for stmt in statements:
                conn.execute(stmt)
            conn.execute(
                "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?);",
                (version, name, utc_now_iso()),
            )
            applied_now.append(version)

    return applied_now
