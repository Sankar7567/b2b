"""CSV preview, column mapping, validated batch import, and safe CSV export."""

from __future__ import annotations

import csv
import io
from typing import Any

from radar.database.repository import RadarRepository
from radar.discovery.base import (
    DiscoveryProvider,
    DiscoveryQuery,
    ImportReport,
    ImportRowResult,
    LeadCandidate,
)
from radar.discovery.deduplication import check_duplicate
from radar.discovery.manual_import import validate_and_normalize_lead
from radar.utils.logging import get_logger
from radar.utils.validation import sanitize_csv_cell

logger = get_logger("discovery.csv")

LEAD_FIELDS: list[str] = [
    "business_name",
    "industry",
    "sub_industry",
    "website",
    "city",
    "state",
    "country",
    "public_email",
    "public_phone",
    "contact_person",
    "contact_role",
    "source_url",
    "source_type",
    "notes",
    "is_demo",
]

_COLUMN_SYNONYMS: dict[str, tuple[str, ...]] = {
    "business_name": ("business_name", "business", "name", "institute", "institute_name", "company", "academy", "organisation", "organization", "centre", "center"),
    "industry": ("industry", "sector", "category"),
    "sub_industry": ("sub_industry", "subindustry", "niche", "exam_focus", "specialization", "specialisation", "courses", "type"),
    "website": ("website", "url", "web", "site", "homepage", "website_url", "domain"),
    "city": ("city", "town", "location"),
    "state": ("state", "region", "province"),
    "country": ("country",),
    "public_email": ("public_email", "email", "email_address", "business_email", "contact_email", "mail"),
    "public_phone": ("public_phone", "phone", "telephone", "mobile", "contact_phone", "phone_number"),
    "contact_person": ("contact_person", "contact", "owner", "director", "founder", "principal", "contact_name"),
    "contact_role": ("contact_role", "role", "designation", "title", "position"),
    "source_url": ("source_url", "source", "source_link", "reference_url"),
    "source_type": ("source_type", "channel_source"),
    "notes": ("notes", "note", "comments", "remarks", "description"),
    "is_demo": ("is_demo", "demo", "fictional"),
}

EXPORT_COLUMNS: list[str] = [
    "id",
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
    "discovery_query",
    "qualification_score",
    "priority_tier",
    "qualification_status",
    "contact_verification_status",
    "email_source_url",
    "lifecycle_status",
    "research_status",
    "research_summary",
    "last_contacted_at",
    "discovered_at",
    "is_demo",
    "notes",
]


def _decode_csv_bytes(data: bytes | str) -> str:
    if isinstance(data, str):
        return data.lstrip("\ufeff")
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def preview_csv_content(
    content: bytes | str, max_preview_rows: int = 10
) -> tuple[list[str], list[dict[str, str]], int]:
    """Parse CSV headers and preview rows safely without modifying the DB."""
    text = _decode_csv_bytes(content)
    if not text.strip():
        return [], [], 0
    reader = csv.DictReader(io.StringIO(text))
    headers = [h.strip() for h in (reader.fieldnames or []) if h is not None]
    preview: list[dict[str, str]] = []
    total = 0
    for row in reader:
        # Skip completely empty blank trailing lines only if every field is empty.
        cleaned = {k.strip(): (v or "") for k, v in row.items() if k is not None}
        if not any(v.strip() for v in cleaned.values()):
            continue
        total += 1
        if len(preview) < max_preview_rows:
            preview.append(cleaned)
    return headers, preview, total


def build_column_mapping(headers: list[str]) -> dict[str, str]:
    """Suggest a mapping of RADAR lead field -> CSV column header."""
    normalized_headers = {h.strip().lower().replace(" ", "_").replace("-", "_"): h for h in headers}
    mapping: dict[str, str] = {}
    used: set[str] = set()
    for field_name in LEAD_FIELDS:
        for syn in _COLUMN_SYNONYMS.get(field_name, (field_name,)):
            header = normalized_headers.get(syn)
            if header and header not in used:
                mapping[field_name] = header
                used.add(header)
                break
    return mapping


def import_csv_content(
    repo: RadarRepository,
    content: bytes | str,
    *,
    column_mapping: dict[str, str] | None = None,
    default_industry: str = "Coaching & Training Institute",
    default_country: str = "India",
    source_type: str = "csv_import",
    campaign_id: int | None = None,
    mark_as_demo: bool = False,
) -> ImportReport:
    """Import leads from CSV text/bytes with validation, normalization, and deduplication.

    Never silently discards rows: every non-blank row appears in `report.row_results`.
    """
    report = ImportReport()
    text = _decode_csv_bytes(content)
    if not text.strip():
        report.warnings.append("CSV file is empty.")
        return report

    reader = csv.DictReader(io.StringIO(text))
    headers = [h.strip() for h in (reader.fieldnames or []) if h is not None]
    if not headers:
        report.warnings.append("CSV file has no header row.")
        return report

    mapping = column_mapping if column_mapping is not None else build_column_mapping(headers)
    if not mapping.get("business_name"):
        report.warnings.append(
            "Column mapping is missing 'business_name'. Map a CSV column to Business Name."
        )
        # Still record each row as invalid so nothing is silently dropped.

    existing_leads = repo.find_leads_for_dedup()

    for idx, raw_row in enumerate(reader, start=2):  # 1-indexed header is row 1
        row_map = {k.strip(): (v or "") for k, v in raw_row.items() if k is not None}
        if not any(v.strip() for v in row_map.values()):
            continue

        report.total_rows += 1
        mapped_payload: dict[str, Any] = {}
        for field_name, csv_col in mapping.items():
            if csv_col and csv_col in row_map:
                mapped_payload[field_name] = row_map[csv_col]

        if campaign_id is not None:
            mapped_payload["campaign_id"] = campaign_id
        if mark_as_demo:
            mapped_payload["is_demo"] = True
        if not mapped_payload.get("source_type"):
            mapped_payload["source_type"] = source_type

        candidate, errors, warnings = validate_and_normalize_lead(
            mapped_payload,
            default_industry=default_industry,
            default_country=default_country,
            source_type=source_type,
        )

        raw_name = str(mapped_payload.get("business_name") or "").strip()
        if errors or candidate is None:
            report.invalid_count += 1
            report.row_results.append(
                ImportRowResult(
                    row_number=idx,
                    business_name=raw_name or "(blank)",
                    status="invalid",
                    errors=errors,
                    warnings=warnings,
                )
            )
            continue

        payload = candidate.to_dict()
        dup = check_duplicate(payload, existing_leads)
        if dup is not None:
            review_id = repo.create_duplicate_review(
                payload,
                candidate_lead_id=dup.candidate_lead_id,
                match_signals=dup.signals,
                match_type=dup.match_type,
            )
            if dup.match_type == "exact":
                report.exact_duplicate_count += 1
                row_status = "duplicate_exact"
            else:
                report.ambiguous_duplicate_count += 1
                row_status = "duplicate_ambiguous"

            report.row_results.append(
                ImportRowResult(
                    row_number=idx,
                    business_name=candidate.business_name,
                    status=row_status,
                    duplicate_review_id=review_id,
                    candidate_lead_id=dup.candidate_lead_id,
                    signals=dup.signals,
                    warnings=warnings,
                )
            )
            continue

        lead_id = repo.create_lead(payload)
        repo.add_activity(
            lead_id=lead_id,
            activity_type="LEAD_IMPORTED",
            description=f"Imported from CSV row {idx} ({payload['source_type']}).",
            metadata={"row_number": idx, "is_demo": payload["is_demo"]},
        )
        # Track newly inserted lead so duplicates within the same CSV are caught too.
        snapshot = dict(payload)
        snapshot["id"] = lead_id
        existing_leads.append(snapshot)

        report.imported_count += 1
        report.row_results.append(
            ImportRowResult(
                row_number=idx,
                business_name=candidate.business_name,
                status="imported",
                lead_id=lead_id,
                warnings=warnings,
            )
        )

    logger.info(
        "CSV import finished: total=%d imported=%d exact_dup=%d ambiguous_dup=%d invalid=%d",
        report.total_rows,
        report.imported_count,
        report.exact_duplicate_count,
        report.ambiguous_duplicate_count,
        report.invalid_count,
    )
    return report


def export_leads_to_csv(leads: list[dict[str, Any]], columns: list[str] | None = None) -> str:
    """Export filtered lead dicts to a formula-safe UTF-8 CSV string."""
    cols = columns or EXPORT_COLUMNS
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(cols)
    for lead in leads:
        writer.writerow([sanitize_csv_cell(lead.get(col, "")) for col in cols])
    return buffer.getvalue()


class CsvDiscoveryProvider(DiscoveryProvider):
    """Concrete DiscoveryProvider backed by a user-supplied CSV file payload."""

    def __init__(
        self,
        content: bytes | str,
        *,
        column_mapping: dict[str, str] | None = None,
        default_industry: str = "Coaching & Training Institute",
        default_country: str = "India",
    ) -> None:
        self._content = content
        self._column_mapping = column_mapping
        self._default_industry = default_industry
        self._default_country = default_country

    @property
    def provider_name(self) -> str:
        return "csv_import"

    def discover(self, query: DiscoveryQuery) -> list[LeadCandidate]:
        text = _decode_csv_bytes(self._content)
        reader = csv.DictReader(io.StringIO(text))
        headers = [h.strip() for h in (reader.fieldnames or []) if h is not None]
        mapping = (
            self._column_mapping
            if self._column_mapping is not None
            else build_column_mapping(headers)
        )
        candidates: list[LeadCandidate] = []
        limit = int(query.max_records or 0)
        for raw_row in reader:
            if limit and len(candidates) >= limit:
                break
            row_map = {k.strip(): (v or "") for k, v in raw_row.items() if k is not None}
            if not any(v.strip() for v in row_map.values()):
                continue
            payload = {
                field: row_map[col] for field, col in mapping.items() if col and col in row_map
            }
            if query.industry and not payload.get("industry"):
                payload["industry"] = query.industry
            if query.location and not payload.get("city"):
                payload["city"] = query.location
            candidate, errors, _ = validate_and_normalize_lead(
                payload,
                default_industry=self._default_industry,
                default_country=self._default_country,
                source_type=self.provider_name,
            )
            if not errors and candidate is not None:
                candidates.append(candidate)
        return candidates
