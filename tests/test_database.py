"""Tests for SQLite schema initialization, migrations, FKs, and persistence."""

from __future__ import annotations

from pathlib import Path
import sqlite3

import pytest

from radar.database.connection import Database
from radar.database.repository import RadarRepository
from radar.utils.logging import SecretRedactionFilter, configure_logging


def test_database_initializes_all_tables_and_idempotent_migrations(tmp_path: Path) -> None:
    db_path = tmp_path / "radar.db"
    db = Database(db_path)
    applied_first = db.initialize()
    assert applied_first == [1, 2, 3, 4]

    # Re-running initialization must be a no-op.
    applied_second = db.initialize()
    assert applied_second == []

    with db.connect() as conn:
        tables = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table';"
            ).fetchall()
        }
    expected = {
        "schema_migrations",
        "campaigns",
        "leads",
        "research_records",
        "outreach_messages",
        "crm_activities",
        "suppression_records",
        "duplicate_reviews",
        "follow_ups",
        "http_cache",
        "settings",
        "email_campaigns",
        "campaign_recipients",
    }
    assert expected.issubset(tables)


def test_foreign_key_cascade_and_transaction_rollback(tmp_db: Database, repo: RadarRepository) -> None:
    lead_id = repo.create_lead({"business_name": "Cascade Test Institute"})
    repo.add_research_record(
        lead_id=lead_id,
        page_url="https://cascade.example",
        observation="Offers coaching.",
        evidence="JEE classes",
    )
    repo.add_activity(lead_id=lead_id, activity_type="NOTE", description="Initial note")

    assert len(repo.list_research_records(lead_id)) == 1
    assert len(repo.list_activities(lead_id)) == 1

    # Invalid foreign key must raise IntegrityError.
    with pytest.raises(sqlite3.IntegrityError):
        repo.add_activity(lead_id=999999, activity_type="NOTE", description="Orphan")

    # Deleting lead cascades to child records.
    assert repo.delete_lead(lead_id) is True
    assert repo.list_research_records(lead_id) == []
    assert repo.list_activities(lead_id) == []


def test_persistence_across_database_restart(tmp_path: Path) -> None:
    db_path = tmp_path / "persist.db"
    db1 = Database(db_path)
    db1.initialize()
    repo1 = RadarRepository(db1)
    camp_id = repo1.create_campaign("Pune JEE Q1", industry="Coaching", target_location="Pune")
    lead_id = repo1.create_lead(
        {
            "business_name": "Persistent Academy",
            "city": "Pune",
            "campaign_id": camp_id,
            "qualification_score": 78,
        }
    )
    repo1.set_setting("sender_profile", {"sender_name": "Test Dev"})

    # Re-open a fresh Database + Repository instance mimicking app restart.
    db2 = Database(db_path)
    db2.initialize()
    repo2 = RadarRepository(db2)
    loaded = repo2.get_lead(lead_id)
    assert loaded is not None
    assert loaded["business_name"] == "Persistent Academy"
    assert loaded["campaign_id"] == camp_id
    assert loaded["qualification_score"] == 78
    assert repo2.get_setting("sender_profile") == {"sender_name": "Test Dev"}


def test_backup_creates_valid_copy(tmp_path: Path, tmp_db: Database, repo: RadarRepository) -> None:
    repo.create_lead({"business_name": "Backup Verify Institute"})
    backup_path = tmp_path / "backups" / "radar_backup.db"
    tmp_db.backup_to(backup_path)
    assert backup_path.exists()

    restored_repo = RadarRepository(Database(backup_path))
    leads = restored_repo.list_leads()
    assert len(leads) == 1
    assert leads[0]["business_name"] == "Backup Verify Institute"


def test_logging_redacts_secrets(tmp_path: Path) -> None:
    logger = configure_logging(
        log_dir=tmp_path / "logs",
        level="INFO",
        explicit_secrets=["super-secret-value-999"],
    )
    logger.info("Connecting with Bearer abc123DEF456ghi and key=super-secret-value-999 sk-1234567890abcdef")
    for handler in logger.handlers:
        handler.flush()
    log_text = (tmp_path / "logs" / "radar.jsonl").read_text(encoding="utf-8")
    assert "abc123DEF456ghi" not in log_text
    assert "super-secret-value-999" not in log_text
    assert "sk-1234567890abcdef" not in log_text
    assert "[REDACTED]" in log_text

    # Sanity check filter directly.
    f = SecretRedactionFilter(["my-custom-key"])
    assert f._redact("token=my-custom-key") == "token=[REDACTED]"
