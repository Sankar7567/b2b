"""Tests for manual lead creation, normalization, CSV import, validation, and export."""

from __future__ import annotations

import csv
import io
from pathlib import Path

from radar.database.repository import RadarRepository
from radar.discovery.csv_importer import (
    build_column_mapping,
    export_leads_to_csv,
    import_csv_content,
    preview_csv_content,
)
from radar.discovery.manual_import import create_single_lead
from radar.utils.normalization import extract_domain, normalize_email, normalize_url


def test_url_and_domain_normalization() -> None:
    assert normalize_url("example.org") == "https://example.org"
    assert normalize_url("HTTP://WWW.Example.ORG:80/courses/") == "http://www.example.org/courses"
    assert normalize_url("https://sub.example.org:8443/about/#team") == "https://sub.example.org:8443/about"
    assert extract_domain("https://www.ApexCoaching.in/admissions") == "apexcoaching.in"
    assert extract_domain("admissions.apexcoaching.in") == "admissions.apexcoaching.in"

    # Malformed / dangerous schemes rejected.
    assert normalize_url("javascript:alert(1)") == ""
    assert normalize_url("file:///etc/passwd") == ""
    assert normalize_url("ftp://example.com/file") == ""
    assert normalize_url("http://user:pass@example.com") == ""
    assert normalize_url("http://127.0.0.1/admin") == ""
    assert normalize_url("not a url") == ""


def test_email_normalization() -> None:
    assert normalize_email("  Admissions@Apex.IN ") == "admissions@apex.in"
    assert normalize_email("mailto:info@apex.in?subject=Hi") == "info@apex.in"
    assert normalize_email("bad-email") == ""
    assert normalize_email("a@b\r\nBcc:evil@example.com") == ""
    assert normalize_email("user@localhost") == ""
    assert normalize_email("a..b@example.com") == ""


def test_manual_lead_creation_and_validation(repo: RadarRepository) -> None:
    ok = create_single_lead(
        repo,
        {
            "business_name": "  Shikhar GATE Centre ",
            "website": "www.shikhar-gate.in/home/",
            "public_email": "INFO@Shikhar-Gate.IN",
            "public_phone": "+91 98765-43210",
            "city": "Hyderabad",
            "state": "Telangana",
        },
    )
    assert ok["created"] is True
    lead = repo.get_lead(ok["lead_id"])
    assert lead is not None
    assert lead["business_name"] == "Shikhar GATE Centre"
    assert lead["domain"] == "shikhar-gate.in"
    assert lead["public_email"] == "info@shikhar-gate.in"
    assert lead["public_phone"] == "+919876543210"

    bad = create_single_lead(repo, {"business_name": "", "website": "javascript:void(0)"})
    assert bad["created"] is False
    assert bad["status"] == "invalid"
    assert len(bad["errors"]) >= 2


def test_csv_import_mapping_validation_and_no_silent_discards(repo: RadarRepository) -> None:
    raw_csv = (
        "Institute Name,Site,Mail,Town,Region\n"
        "Alpha JEE,alpha-jee.in,info@alpha-jee.in,Pune,Maharashtra\n"
        ",missing-name.in,bad@missing.in,Pune,Maharashtra\n"
        "Bad URL Centre,javascript:alert(1),hello@badurl.in,Kota,Rajasthan\n"
        "Bad Email Centre,bademail.in,not-an-email,Indore,MP\n"
        "Alpha Duplicate,https://www.alpha-jee.in/contact,other@alpha-jee.in,Pune,Maharashtra\n"
    )
    headers, preview, total = preview_csv_content(raw_csv)
    assert total == 5
    assert len(preview) == 5
    mapping = build_column_mapping(headers)
    assert mapping["business_name"] == "Institute Name"
    assert mapping["website"] == "Site"
    assert mapping["public_email"] == "Mail"

    report = import_csv_content(repo, raw_csv, column_mapping=mapping)
    assert report.total_rows == 5
    assert len(report.row_results) == 5  # nothing silently discarded
    assert report.imported_count == 1
    assert report.invalid_count == 3
    assert report.exact_duplicate_count == 1

    invalid_rows = [r for r in report.row_results if r.status == "invalid"]
    assert {r.row_number for r in invalid_rows} == {3, 4, 5}
    assert all(len(r.errors) > 0 for r in invalid_rows)


def test_demo_fictional_csv_loads_cleanly_and_isolated() -> None:
    demo_path = Path(__file__).resolve().parent.parent / "data" / "demo_fictional_leads.csv"
    assert demo_path.exists()
    content = demo_path.read_text(encoding="utf-8")
    headers, preview, total = preview_csv_content(content)
    assert "business_name" in headers
    assert total >= 5
    assert all("[FICTIONAL DEMO]" in row["business_name"] for row in preview)


def test_csv_export_neutralizes_formula_injection() -> None:
    csv_text = export_leads_to_csv(
        [
            {
                "id": 1,
                "business_name": "=CMD|' /C calc'!A0",
                "public_phone": "+919876543210",
                "notes": "@SUM(1+1)",
                "city": "Pune",
            }
        ]
    )
    rows = list(csv.DictReader(io.StringIO(csv_text)))
    assert len(rows) == 1
    assert rows[0]["business_name"].startswith("'=CMD")
    assert rows[0]["public_phone"].startswith("'+91")
    assert rows[0]["notes"].startswith("'@SUM")
    assert rows[0]["city"] == "Pune"
