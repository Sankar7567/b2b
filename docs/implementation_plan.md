# RADAR — Implementation Plan (v0.1)

## Sequence of Phases

### Phase 0 — Repository Inspection & Planning
- Inspect directory, Python version, tools, git status, virtualenv.
- Initialise Git repo (`main`) and `.venv`.
- Install core dependencies (`streamlit`, `pandas`, `requests`, `beautifulsoup4`, `python-dotenv`, `pydantic`, `pytest`).
- Write `docs/architecture.md`, `docs/implementation_plan.md`, `docs/progress.md`.
- Write `.gitignore`, `.env.example`, `requirements.txt`, `requirements-gmail.txt`.

### Phase 1 — Foundation
- `radar/config.py`, `radar/models.py`.
- `radar/utils/logging.py` (with secret redaction), `radar/utils/normalization.py`, `radar/utils/validation.py`.
- `radar/database/connection.py`, `schema.py`, `migrations.py`, `repository.py`.
- `radar/discovery/base.py`, `deduplication.py`, `manual_import.py`, `csv_importer.py`.
- Initial `data/sample_leads_template.csv` and `data/demo_fictional_leads.csv` (clearly marked fictional).
- Tests: `test_database.py`, `test_import.py`, `test_deduplication.py`.
- Verify all Phase 1 tests pass before Phase 2.

### Phase 2 — Research & Qualification
- `radar/research/website_fetcher.py` (URL validation, SSRF protection, redirects, robots.txt, size/page limits, delays, caching, retries).
- `radar/research/parser.py`, `extractor.py`, `researcher.py`.
- `prompts/research_prompt.md`.
- `radar/integrations/llm_base.py` (Null + OpenAI-compatible optional provider, prompt-injection framing, fallback).
- `radar/qualification/rules.py`, `scoring.py` (transparent 100-point rubric + evidence-cited reasons).
- Tests: `test_research.py`, `test_scoring.py`.
- Verify all Phase 2 tests pass before Phase 3.

### Phase 3 — Outreach & Email Integration
- `radar/crm/suppression.py` (email/domain/subdomain matching, opt-outs).
- `radar/outreach/templates.py`, `validator.py`, `composer.py` (Short/Standard/Detailed, deterministic + optional LLM enhancement, approval/rejection, `.eml` export).
- `radar/integrations/email_base.py`, `gmail.py` (lazy Google SDK import, OAuth draft + send with suppression & duplicate-send guards).
- Tests: `test_suppression.py`, `test_outreach.py`.
- Verify all Phase 3 tests pass before Phase 4.

### Phase 4 — CRM, Analytics & Streamlit Dashboard
- `radar/crm/pipeline.py` (controlled transitions, `WON` confirmation, `DO_NOT_CONTACT` suppression sync, follow-ups).
- `radar/crm/activities.py`, `analytics.py`.
- `app.py` and `dashboard/`: `theme.py`, `overview.py`, `leads.py`, `research.py`, `outreach.py`, `pipeline.py`, `settings.py` (guided by `dataviz` skill for KPI cards & funnel/charts).
- Tests: `test_crm.py`.
- Verify all Phase 4 tests pass before Phase 5.

### Phase 5 — Final Verification & Documentation
- `tests/test_e2e.py`: CSV import → mocked research → scoring → outreach draft → edit/approve → mocked Gmail send → CRM update → suppression check → DB restart persistence.
- Smoke-test Streamlit startup & headless render checks (via `streamlit.testing.v1.AppTest` and live server check).
- Write `README.md`, `docs/proposal_template.md`, `docs/sow_template.md`, `docs/compliance_notes.md`, `docs/limitations_and_roadmap.md`.
- Security & error-handling review across all modules.
- Update `docs/progress.md` and present honest final report.
