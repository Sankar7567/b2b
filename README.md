# RADAR

**Research. Analyse. Discover. Approach. Respond.**

RADAR is a local-first B2B customer acquisition and sales intelligence application built for an independent software developer acquiring paying clients among coaching institutes and training centres in India.

It automates repetitive research, qualification, drafting, and pipeline administration while keeping humans explicitly in control of outreach approval, sending, and commercial commitments.

> **Works with zero external credentials:** No LLM API key, no Gmail OAuth setup, no paid cloud service, and no GPU are required to run RADAR locally.

---

## Features

- **Lead Discovery & Ingestion** — manual entry, CSV upload with preview and column mapping, URL/email/phone normalization, row-level error reporting (no silent drops), multi-signal duplicate detection (`domain`, `email`, `name + city`), human duplicate review queue, and formula-safe CSV export.
- **Responsible Website Research** — SSRF-safe public HTTP(S) fetching, per-hop redirect validation, conservative `robots.txt` compliance, timeouts, page-size limits, per-site page caps, polite request delays, SQLite HTTP caching, HTML parsing, and evidence-backed observations separated from hypotheses.
- **Transparent Qualification Scoring** — configurable 100-point rubric across 6 dimensions with explicit reasons and evidence URLs. Never uses protected or sensitive personal attributes.
- **Personalised Outreach** — generates Short, Standard, and Detailed drafts plus subject-line suggestions grounded in stored website observations (deterministic MODE A, or optional MODE B AI polish). Enforces validation for sender identity, unreplaced placeholders, fabricated claims, manipulative urgency, and suppression rules.
- **Human-Approved Email Workflow** — edit every field (editing resets approval), approve or reject explicitly, export unsent RFC 5322 `.eml` drafts locally, or connect official Gmail API OAuth to create individual drafts and send one explicitly confirmed message at a time with duplicate-send protection.
- **CRM Pipeline & Analytics** — 14 lifecycle stages with controlled transitions (`WON` requires explicit commercial-agreement confirmation; `DO_NOT_CONTACT` syncs with the suppression list), manual call/meeting/demo notes, follow-up reminders, and real-DB-only funnel analytics. Demo records (`is_demo = 1`) are isolated from production Overview metrics by default.

---

## Quick Start (Ubuntu Linux / Python 3.11+)

```bash
# 1. Create and activate a virtual environment
python3 -m venv .venv
source .venv/bin/activate

# 2. Install core dependencies
pip install --upgrade pip
pip install -r requirements.txt

# 3. Copy environment template (optional; works with defaults too)
cp .env.example .env

# 4. Run automated tests
pytest -v

# 5. Launch the Streamlit application
streamlit run app.py
```

Open the local URL printed by Streamlit (typically `http://localhost:8501`).

The SQLite database initializes automatically on first launch at `data/radar.db`.

---

## Optional Integrations

### 1. Gmail API OAuth (Optional)

If omitted, RADAR runs smoothly in **local `.eml` draft export mode** — download generated drafts and open them in Thunderbird or any mail client.

To enable Gmail draft creation and single-message confirmed sending:

1. Install optional Google SDK dependencies:
   ```bash
   pip install -r requirements-gmail.txt
   ```
2. In Google Cloud Console, create an OAuth 2.0 **Desktop app** client ID and enable the **Gmail API**.
3. Download the credentials JSON to a safe local path **outside Git** (e.g., `~/.config/radar/credentials.json`).
4. Set in `.env`:
   ```env
   GMAIL_CREDENTIALS_PATH=/home/<you>/.config/radar/credentials.json
   GMAIL_TOKEN_PATH=data/gmail_token.json
   GMAIL_SENDER_ADDRESS=you@yourdomain.com
   ```
5. Restart Streamlit, open **Settings → Email & AI status**, and click **Authorize Gmail OAuth**.

RADAR requests only the conservative `https://www.googleapis.com/auth/gmail.compose` scope (no full mailbox read/delete).

### 2. Optional AI Provider (MODE B)

RADAR runs in **MODE A (deterministic templates & rules)** by default. To enable optional OpenAI-compatible AI polishing and research summarization, set all of the following in `.env` (no model names or URLs are hardcoded):

```env
LLM_PROVIDER=openai_compatible
LLM_BASE_URL=https://your-endpoint/v1
LLM_API_KEY=your-runtime-api-key
LLM_MODEL=your-model-id
```

All external website content is wrapped as untrusted data (`<untrusted_website_data>`). If the AI endpoint fails or returns output failing validation, RADAR automatically falls back to deterministic mode.

---

## Demo Data (Fictional Only)

Two CSV files are included under `data/`:

- `data/sample_leads_template.csv` — blank-style schema template showing expected columns.
- `data/demo_fictional_leads.csv` — clearly marked `[FICTIONAL DEMO]` institutes using reserved `.example` domains.

You can load or delete the fictional demo dataset from **Settings → Backup & demo data**. Overview metrics exclude demo records by default (`is_demo = 0`).

---

## Backup & Restore

- **In-app backup:** go to **Settings → Backup & demo data → Prepare consistent database snapshot**, then download `radar_backup.db`.
- **CLI backup (safe while app is running):**
  ```bash
  sqlite3 data/radar.db ".backup 'data/backups/radar_$(date +%Y%m%d).db'"
  ```
- **Restore:** stop Streamlit, keep a copy of the existing DB, and replace `data/radar.db` with your backup file (remove stale `-wal`/`-shm` files if replacing from a cold backup).

---

## Documentation Index

- `docs/architecture.md` — layer design, database entities, and key decisions.
- `docs/implementation_plan.md` — phased implementation plan.
- `docs/progress.md` — build and verification log.
- `docs/compliance_notes.md` — operator responsibilities (India DPDP Act 2023 & commercial email norms).
- `docs/proposal_template.md` — sample client implementation proposal.
- `docs/sow_template.md` — sample statement of work (SOW).
- `docs/limitations_and_roadmap.md` — current limitations and recommended next milestones.
- `prompts/research_prompt.md` — prompt template for optional AI research summaries.

---

## Troubleshooting

- **`ModuleNotFoundError: No module named 'radar'`** when running `pytest`: run `.venv/bin/pytest` from the repository root (`pyproject.toml` adds `.` to `pythonpath`).
- **Website research shows `BLOCKED_ROBOTS` or `FAILED`:** RADAR fails closed if `robots.txt` disallows crawling, returns `401/403/429/5xx`, or fails DNS resolution (`.example` demo domains never resolve publicly). Review manually instead of bypassing controls.
- **Approve button reports blocking errors:** configure your sender name and reply-to email in **Settings → Identity & defaults**, remove any `[Placeholder]` text, and ensure the lead is not on the suppression list.
- **Gmail send button is disabled:** verify `requirements-gmail.txt` is installed, `GMAIL_CREDENTIALS_PATH` points to an existing JSON file, the message is `APPROVED`, and the confirmation checkbox is checked.
- **Logs:** structured redacted logs are written to `logs/radar.jsonl` (API keys and Bearer tokens are scrubbed automatically).

---

## License & Operator Responsibility

Built as a private local-first software project. Having suppression, opt-out, and `robots.txt` safeguards in code does **not** constitute legal compliance by itself — see `docs/compliance_notes.md`.
