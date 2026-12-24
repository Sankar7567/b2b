"""Shared pytest fixtures for RADAR tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from radar.database.connection import Database
from radar.database.repository import RadarRepository


@pytest.fixture
def tmp_db(tmp_path: Path) -> Database:
    db = Database(tmp_path / "test_radar.db")
    db.initialize()
    return db


@pytest.fixture
def repo(tmp_db: Database) -> RadarRepository:
    return RadarRepository(tmp_db)


@pytest.fixture
def sample_lead_payload() -> dict[str, object]:
    return {
        "business_name": "Apex JEE Academy",
        "industry": "Coaching & Training Institute",
        "sub_industry": "JEE / NEET Coaching",
        "website": "https://apexjee.example",
        "domain": "apexjee.example",
        "city": "Pune",
        "state": "Maharashtra",
        "country": "India",
        "public_email": "admissions@apexjee.example",
        "public_phone": "+919876543210",
        "contact_person": "Asha Verma",
        "contact_role": "Director",
        "source_url": "https://apexjee.example/contact",
        "source_type": "manual",
        "is_demo": True,
    }
