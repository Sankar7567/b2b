# RADAR — Architecture Document (v0.1)

## 1. Purpose & Design Goals

RADAR (**Research. Analyse. Discover. Approach. Respond.**) is a local-first B2B customer acquisition and sales intelligence tool built for an independent software developer targeting coaching institutes and training centres in India.

Design goals:
- **Local-first & zero mandatory cloud spend:** runs on Ubuntu Linux, Python 3.11+, SQLite, and Streamlit on a 16 GB laptop without GPU, Redis, Docker, or paid APIs.
- **Works with zero external credentials:** deterministic research summarisation, rule-based qualification, template-based personalised outreach, and local `.eml` draft export work out of the box.
- **Human-in-the-loop by default:** automated research and drafting, explicit human review/approval before contact, explicit confirmation before sending or marking a deal `WON`.
- **Small, testable modules:** business logic lives under `radar/` with no Streamlit dependency; `dashboard/` renders UI and calls `radar/`.
- **PostgreSQL-ready database boundary:** all SQL lives inside `radar/database/` behind parameterized repository methods using standard SQL types and ISO-8601 UTC text timestamps.

## 2. High-Level Layers

```
┌──────────────────────────────────────────────────────────┐
│  app.py + dashboard/ (Streamlit UI layer)                │
│  overview, leads, research, outreach, pipeline, settings │
└─────────────────────────┬────────────────────────────────┘
                          │ calls services & repositories
┌─────────────────────────▼────────────────────────────────┐
│  radar/ (pure Python domain & service layer)             │
│  ├─ discovery/     CSV import, manual entry, dedup       │
│  ├─ research/      SSRF-safe & robots-safe fetch/parse   │
│  ├─ qualification/ Transparent rule-based scorer (0–100) │
│  ├─ outreach/      Templates, composer, claim validator  │
│  ├─ crm/           Pipeline FSM, activities, suppression │
│  ├─ integrations/  EmailProvider, Gmail API, LLMProvider │
│  └─ utils/         Logging (redacted), normalization     │
└─────────────────────────┬────────────────────────────────┘
                          │ parameterized SQL + transactions
┌─────────────────────────▼────────────────────────────────┐
│  radar/database/ (connection, schema, migrations, repo)  │
│  SQLite (WAL mode, foreign_keys=ON, busy_timeout=5000)   │
└──────────────────────────────────────────────────────────┘
```

## 3. Core Entities (SQLite)

- `campaigns` — target outreach campaigns (name, industry, target location, status).
- `leads` — business records with provenance (`source_url`, `source_type`), `is_demo` flag to isolate fictional sample data from real analytics, normalized `domain` and `public_email`, qualification score + breakdown JSON, lifecycle status, research status, and follow-up timestamps.
- `research_records` — every fetched page, verified observation, hypothesis, and optional AI summary linked to `leads.id` with `page_url`, `evidence`, `confidence`, and `created_at`.
- `outreach_messages` — personalised drafts (`short`/`standard`/`detailed`/`custom`), approval/rejection timestamps, validation warnings, `idempotency_key` to prevent duplicate sends, `provider_draft_id`, `provider_message_id`, and `last_error`.
- `crm_activities` — immutable audit trail of imports, research runs, scoring, draft approvals, sends, status changes, and manual call/meeting notes.
- `suppression_records` — opt-out / do-not-contact list keyed by normalized email and/or business domain (including subdomain matching).
- `duplicate_reviews` — human review queue for ambiguous duplicates so records are never auto-merged on similar names alone.
- `follow_ups` — scheduled reminders per lead.
- `http_cache` — cached public page fetches with TTL to avoid unnecessary repeat requests.
- `settings` — JSON key-value persistence for business/sender identity, scoring weights/thresholds, and defaults (never secrets; secrets come from environment variables).
- `schema_migrations` — versioned schema migration ledger.

## 4. Key Architectural Decisions

1. **Pure SQLite with `sqlite3` (stdlib) instead of an ORM:** minimizes dependencies and keeps SQL explicit, auditable, and easy to port to PostgreSQL later by swapping the connection adapter and parameter placeholder (`?` → `%s`).
2. **Demo data isolation via `is_demo`:** fictional demo records live cleanly in the database with `is_demo = 1` and `.example` domains; Overview analytics default to real leads only so metrics are never inflated.
3. **SSRF & robots.txt guardrails in `website_fetcher.py`:** blocks non-HTTP(S) schemes, credentials in URLs, and non-global IP addresses on every redirect hop (`allow_redirects=False`). Respects `robots.txt` conservatively; skips rather than bypasses restrictions.
4. **Suppression & duplicate-send enforcement in the send path:** `EmailProvider` wrappers and the Gmail sender check `suppression_records`, message approval status, valid recipient format, and `sent_at` / `idempotency_key` immediately before every send.
5. **Untrusted-content isolation for optional AI mode:** external webpage text is wrapped inside explicit delimiters in `prompts/research_prompt.md` with system instructions treating it strictly as data. Any LLM failure or validation rejection falls back automatically to deterministic mode.
6. **Optional Gmail & LLM dependencies:** Gmail Google SDK packages live in `requirements-gmail.txt` and are lazily imported inside `radar/integrations/gmail.py`. The app launches and passes all tests without them installed.
7. **Conservative state machine for CRM:** `WON` requires explicit commercial-agreement confirmation; `DO_NOT_CONTACT` automatically adds a suppression record.
8. **CSV export formula neutralization:** text cells starting with `=`, `+`, `-`, `@`, `\t`, or `\r` are prefixed with `'` on export to protect spreadsheet users from formula injection.

## 5. Configuration & Secrets

- Non-secret runtime defaults (sender identity, niche defaults, scoring weights/thresholds) are persisted in the SQLite `settings` table and editable via the Settings page.
- Secrets (`LLM_API_KEY`, Gmail OAuth client secrets path, OAuth token path) are read strictly from environment variables / `.env` (gitignored) and never logged or stored in SQLite.
