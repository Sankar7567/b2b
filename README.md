# RADAR

**Research. Analyse. Discover. Approach. Respond.**

RADAR is a local-first B2B customer acquisition and sales intelligence application built for an independent software developer acquiring paying clients among coaching institutes and training centres in India.

It automates repetitive research, qualification, drafting, and pipeline administration while keeping humans explicitly in control of outreach approval, sending, and commercial commitments.

> **Works with zero external credentials:** No LLM API key, no Gmail OAuth setup, no paid cloud service, and no GPU are required to run RADAR locally.

---

## Features

- **Automated Public Lead Discovery** — discovers real coaching & training institutes from free, unauthenticated OpenStreetMap APIs (**Overpass API** + **Photon OSM POI search**), with configurable states (Telangana, Andhra Pradesh, and major Indian cities), keywords, maximum count, website/email prioritization, optional robots-safe website research to verify public emails and courses, deduplication, and CSV export to `data/discovered_leads.csv`.
- **Lead Discovery & Ingestion** — manual entry, CSV upload with preview and column mapping, URL/email/phone normalization, row-level error reporting (no silent drops), multi-signal duplicate detection (`domain`, `email`, `name + city`), human duplicate review queue, and formula-safe CSV export.
- **Responsible Website Research** — SSRF-safe public HTTP(S) fetching, per-hop redirect validation, conservative `robots.txt` compliance, timeouts, page-size limits, per-site page caps, polite request delays, SQLite HTTP caching, HTML parsing, and evidence-backed observations separated from hypotheses. Records exact `email_source_url` and `contact_verification_status` (`verified_website_page`, `listed_public_source`, `unverified_manual`, or `missing`).
- **Transparent Qualification Scoring** — configurable 100-point rubric across 6 dimensions with explicit reasons, evidence URLs, and clear `HIGH` / `MEDIUM` / `LOW` priority tiers. Out-of-niche businesses are capped as `Unqualified` (`LOW`).
- **Personalised Outreach** — generates three editable variants for coaching institutes offering an admission enquiry & follow-up system: **Short (curiosity-driven)**, **Standard (business-focused)**, and **Problem-oriented (persuasive)**, grounded in stored website observations with honest hedging and plain-text opt-out lines.
- **One-Time Gmail Campaigns & Manual Reply Tracking** — select qualified (`HIGH`/`MEDIUM`) leads with verified public emails, preview/edit every email, enforce suppression and duplicate-send checks, confirm explicitly, and send one initial email per prospect via Gmail API with a conservative 10/day default cap (halts immediately on provider/auth errors). Retains local `.eml` export when Gmail is not configured. Mark outcomes (`Interested`, `Not interested`, `Converted`) manually after checking your inbox.
- **CRM Pipeline & Analytics** — 14 lifecycle stages with controlled transitions (`WON` requires explicit commercial-agreement confirmation; `DO_NOT_CONTACT` syncs with the suppression list), manual call/meeting/demo notes, follow-up reminders, and real-DB-only Overview KPIs. Demo records (`is_demo = 1`) are isolated from production Overview metrics by default.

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

## Step-by-Step Workflow (v0.4 — General-Purpose Multi-Industry B2B Acquisition)

1. **Starting RADAR**
   ```bash
   source .venv/bin/activate
   streamlit run app.py
   ```
   Open the local URL printed by Streamlit (typically `http://localhost:8501`).

2. **Configuring Gmail OAuth (Optional)**
   - Install optional packages: `pip install -r requirements-gmail.txt`
   - In Google Cloud Console, enable **Gmail API** and create an OAuth 2.0 **Desktop app** client ID.
   - Save the downloaded JSON outside Git (e.g., `~/.config/radar/credentials.json`).
   - Add to `.env`: `GMAIL_CREDENTIALS_PATH`, `GMAIL_TOKEN_PATH=data/gmail_token.json`, and `GMAIL_SENDER_ADDRESS`.
   - Restart Streamlit, go to **Settings → Identity & defaults** to enter your real sender name/email/phone, then go to **Settings → Email & AI status → Authorize Gmail OAuth**.
   - Without Gmail OAuth, you can still use **Export .eml draft** to open and send individual messages in your email client.

3. **Selecting an Industry Profile**
   - Go to **Lead discovery → Public discovery**. Choose an **Industry profile**: Education & Coaching, Real Estate, Hospitality, Professional Services, or E-commerce.
   - The profile sets default discovery keywords, business categories, research questions, operational problems, services offered, outreach instructions, and qualification rules — all configurable via `config/industry_profiles/*.json` without touching code.
   - Each profile supports sub-industries (e.g. Real Estate → Residential Property Development, Commercial Real Estate, Real Estate Agency).

4. **Selecting a Location**
   - Choose one or more **States** and then **Cities** for discovery. The default covers Telangana & Andhra Pradesh; major Indian cities are available for national expansion.

5. **Discovering Businesses**
   - Click **Run public discovery**. RADAR queries permitted public OpenStreetMap APIs (Overpass + Photon) filtered by industry, category, location, keywords, and maximum records.
   - Results are deduplicated by source URL, domain, email, and name+city. Businesses are stored in `data/radar.db` with industry, sub-industry, business category, industry profile, discovery source, and contact provenance.
   - Never fabricates businesses or contact addresses. Respects `robots.txt`, rate limits, and public access controls.

6. **Revisiting & Researching Contact Details**
   - Open **Lead research** and click **Research website** for each business. RADAR fetches permitted public pages (homepage plus `/contact`, `/contact-us`, `/admissions`, `/about-us` fallbacks), extracting industry-relevant information per profile with source-backed evidence and confidence levels.
   - Each found email is stored with its exact `email_source_url` and verification status (`verified_website_page` or `listed_public_source`). Missing emails are **never guessed**.

7. **Businesses Without Email Addresses**
   - Download **leads_without_email.csv** for the separate list of businesses with no sourced email. Kept for manual review or future follow-up.

8. **Reviewing Prospects & Manual Review Queue**
   - Open **Lead discovery → Search & export** to filter by industry, business category, location, city, state, priority tier (`HIGH`, `MEDIUM`, `LOW`), email availability, and contact verification status.
   - Open **Outreach & campaigns → One-time campaigns → MANUAL_REVIEW queue** for uncertain businesses flagged for human review rather than automatic exclusion.
   - Qualification scores are sorting aids only — not purchase predictions. Out-of-scope organisations are excluded only when demonstrably outside the target scope.

9. **Generating Personalised Emails per Industry**
   - Open **Outreach & campaigns → Compose single draft** or **One-time campaigns**.
   - Pick a variant: **Short (curiosity-driven)**, **Standard (business-focused)**, or **Detailed (problem-oriented and persuasive)**.
   - Each draft references actual verified observations, the selected industry profile, the service offered, and a relevant operational opportunity — professional, natural, concise, persuasive, and never fabricated.
   - Every draft includes your real sender signature and a plain-text opt-out line.

10. **Managing Multiple Campaigns**
    - Open **Outreach & campaigns → One-time campaigns**.
    - Each campaign has its own industry profile, target location, service offer, lead list, message template, and sending eligibility policy.
    - Multiple campaigns can coexist simultaneously.
    - Select in-scope prospects (any tier), pick a variant and daily batch limit (default: **10 messages/day**), prepare drafts, then **explicitly approve each individual message** before launch.
    - Explicit campaign confirmation required. RADAR sends one initial email per prospect, logs results (`SENT`, `FAILED`, `SKIPPED_SUPPRESSED`, `SKIPPED_DUPLICATE`, `STOPPED`), and halts immediately on provider/auth errors.
    - After checking your Gmail inbox personally, mark manual outcomes in **CRM pipeline**: Replied, Interested, Demo Requested, Proposal Sent, Not Interested, Converted (requires agreement confirmation).
    - Record observed bounces on **Sent** drafts.
    - No automatic sending on startup. No spam-filter evasion, fake identities, or disguised automation.

11. **Actual Sales Outcome Reporting**
    - Open **Overview** for real-database KPIs: businesses contacted, provider submissions, bounced messages (observed), replies recorded manually, interested businesses, demos requested, proposals sent, paying customers — plus qualification score distribution (not interpreted as purchase predictions).

12. **Exporting CSV Files**
   - Click **Lead discovery → Public discovery → Save real leads & no-email CSVs** to refresh `data/discovered_leads.csv` and `data/leads_without_email.csv`, or use **Download discovered_leads.csv** / **Export filtered leads to CSV** for any filtered view. All exports neutralize spreadsheet formula prefixes (`=`, `+`, `-`, `@`).

---

## Configurable Industry Profiles

Profiles live in `config/industry_profiles/` as JSON files. Each profile defines industry name, sub-industries, discovery keywords, business categories, research questions, operational problems, services offered, outreach instructions, and qualification rules. Add or edit profiles without modifying the core discovery, research, or outreach engines. The built-in `education_coaching` profile preserves existing RADAR behaviour so current education campaigns keep working unchanged.

## Optional Integrations

1. **Starting RADAR**
   ```bash
   source .venv/bin/activate
   streamlit run app.py
   ```
   Open the local URL printed by Streamlit (typically `http://localhost:8501`).

2. **Configuring Gmail OAuth (Optional)**
   - Install optional packages: `pip install -r requirements-gmail.txt`
   - In Google Cloud Console, enable **Gmail API** and create an OAuth 2.0 **Desktop app** client ID.
   - Save the downloaded JSON outside Git (e.g., `~/.config/radar/credentials.json`).
   - Add to `.env`: `GMAIL_CREDENTIALS_PATH`, `GMAIL_TOKEN_PATH=data/gmail_token.json`, and `GMAIL_SENDER_ADDRESS`.
   - Restart Streamlit, go to **Settings → Identity & defaults** to enter your real sender name/email/phone, then go to **Settings → Email & AI status → Authorize Gmail OAuth**.
   - Without Gmail OAuth, you can still use **Export .eml draft** to open and send individual messages in your email client.

3. **Discovering Leads**
   - Open **Lead discovery → Public discovery**.
   - Choose your target industry, states (default: Telangana & Andhra Pradesh; expandable to other Indian states), cities, keywords, and maximum prospects.
   - Leave **Prioritise businesses with websites & publicly listed email addresses** and **Auto-research official websites** enabled.
   - Click **Run public discovery**. RADAR queries permitted public OpenStreetMap APIs, deduplicates businesses, fetches official website contact/course pages (respecting `robots.txt`), scores each lead, and saves results to `data/radar.db`.

4. **Revisiting & Verifying Contact Details for Existing Records**
   - Open **Lead research** and click **Research website** for each business to revisit its official website.
   - RADAR fetches permitted public pages — homepage plus `/contact`, `/contact-us`, `/admissions`, and `/about-us` fallbacks when the homepage has no navigation links — looking for published admissions, administration, and general business email addresses.
   - Each found email is stored with its exact source URL and a `contact_verification_status` of `verified_website_page` (official website) or `listed_public_source` (third-party directory such as OpenStreetMap). Missing emails are **never guessed**.

5. **Businesses Without Email Addresses**
   - Download **leads_without_email.csv** from **Lead discovery → Public discovery** for the separate list of businesses with no sourced email. These are kept for manual review or future follow-up through other channels.

6. **Reviewing Qualified Prospects & Manual Review Queue**
   - Open **Lead discovery → Search & export** to filter by city, state, industry, priority tier (`HIGH`, `MEDIUM`, `LOW`), email availability, and contact verification status.
   - Open **Outreach & campaigns → One-time campaigns** → **MANUAL_REVIEW queue** for uncertain businesses flagged as needing human review rather than automatic exclusion.
   - Qualification scores are sorting aids only — not purchase predictions. Out-of-scope organisations are excluded only when demonstrably outside the target scope.

7. **Generating Personalised Emails**
   - Open **Outreach & campaigns → Compose single draft** (for individual review) or **One-time campaigns** (for batch preparation).
   - Pick from three editable variants: **Short (curiosity-driven)**, **Standard (business-focused)**, or **Problem-oriented (persuasive)**.
   - Each draft references actual observations — courses/programmes, location, admission enquiry process, organised follow-up benefits — and avoids fabricated claims, exaggerated urgency, or generic AI marketing language.
   - Every draft includes your real sender signature and a plain-text opt-out line.

8. **Launching a One-Time Campaign**
   - Open **Outreach & campaigns → One-time campaigns**.
   - Eligible in-scope prospects (**HIGH**, **MEDIUM**, and **LOW**) with sourced public emails, no suppression, no duplicate history appear in the eligible list.
   - Select recipients, pick a variant and daily batch limit (default: **10 messages/day**), and click **Prepare campaign & generate drafts**.
   - Preview and edit every message inline, then **explicitly approve each individual message** — unapproved drafts are never sent automatically.
   - Tick the explicit confirmation checkbox and click **Launch campaign**. RADAR sends one initial email per prospect (no automated follow-ups), logs individual results (`SENT`, `FAILED`, `SKIPPED_SUPPRESSED`, `SKIPPED_DUPLICATE`, `STOPPED`), and halts immediately on auth/provider errors.
   - After checking your Gmail inbox personally, use **CRM pipeline → Quick reply outcome** to mark outcomes: **Replied**, **Interested**, **Demo Requested**, **Proposal Sent**, **Not Interested**, or **Converted** (requires agreement confirmation).
   - Record observed bounces directly on a **Sent** draft in **Outreach & campaigns → Review, approve & send**.
   - No automatic sending happens on application startup.

9. **Actual Sales Outcome Reporting**
   - Open **Overview** for real-database KPIs: businesses contacted, provider submissions, bounced messages (observed), replies recorded manually, interested businesses, demos requested, proposals sent, and paying customers — plus qualification score distribution, which is not interpreted as purchase prediction.

10. **Exporting CSV Files**
   - Click **Lead discovery → Public discovery → Save real leads & no-email CSVs** to refresh `data/discovered_leads.csv` and `data/leads_without_email.csv`, or use **Download discovered_leads.csv** / **Export filtered leads to CSV** for any filtered view. All exports neutralize spreadsheet formula prefixes (`=`, `+`, `-`, `@`).

---

## Optional Integrations

1. **Starting RADAR**
   ```bash
   source .venv/bin/activate
   streamlit run app.py
   ```
   Open the local URL printed by Streamlit (typically `http://localhost:8501`).

2. **Configuring Gmail OAuth (Optional)**
   - Install optional packages: `pip install -r requirements-gmail.txt`
   - In Google Cloud Console, enable **Gmail API** and create an OAuth 2.0 **Desktop app** client ID.
   - Save the downloaded JSON outside Git (e.g., `~/.config/radar/credentials.json`).
   - Add to `.env`: `GMAIL_CREDENTIALS_PATH`, `GMAIL_TOKEN_PATH=data/gmail_token.json`, and `GMAIL_SENDER_ADDRESS`.
   - Restart Streamlit, go to **Settings → Identity & defaults** to enter your real sender name/email/phone, then go to **Settings → Email & AI status → Authorize Gmail OAuth**.
   - Without Gmail OAuth, you can still use **Export .eml draft** to open and send individual messages in your email client.

3. **Discovering Leads**
   - Open **Lead discovery → Public discovery**.
   - Choose your target industry, states (default: Telangana & Andhra Pradesh; expandable to other Indian states), cities, keywords, and maximum prospects.
   - Leave **Prioritise businesses with websites & publicly listed email addresses** and **Auto-research official websites** enabled.
   - Click **Run public discovery**. RADAR queries permitted public OpenStreetMap APIs, deduplicates businesses, fetches official website contact/course pages (respecting `robots.txt`), scores each lead, and saves results to `data/radar.db`.

4. **Reviewing Qualified Prospects**
   - Open **Lead discovery → Search & export** to filter by city, state, industry, priority tier (`HIGH`, `MEDIUM`, `LOW`), email availability, and contact verification status.
   - Open **Lead research** to inspect the per-dimension qualification breakdown, source URLs, verified observations, and hypotheses. Records without email addresses stay available for manual review but are excluded from email campaigns.

5. **Generating Personalised Emails**
   - Open **Outreach & campaigns → Compose single draft** (for individual review) or **One-time campaigns** (for batch preparation).
   - Pick from three editable variants: **Short (curiosity-driven)**, **Standard (business-focused)**, or **Problem-oriented (persuasive)**.
   - Every draft uses verified observations from research, avoids fabricated claims, includes your real sender signature, and ends with a plain-text opt-out line.

6. **Launching a One-Time Campaign**
   - Open **Outreach & campaigns → One-time campaigns**.
   - Only qualified (`HIGH`/`MEDIUM`) real leads with verified public emails (`verified_website_page` or `listed_public_source`), no prior sent message, and no suppression rule appear in the eligible list.
   - Select recipients, pick a variant and daily batch limit (default: **10 messages/day**), and click **Prepare campaign & generate drafts**.
   - Preview and edit every message inline, check the suppression/duplicate counters, tick the explicit confirmation checkbox, and click **Launch campaign**.
   - RADAR sends one initial email per prospect (no automated follow-ups), logs individual results (`SENT`, `FAILED`, `SKIPPED_SUPPRESSED`, `SKIPPED_DUPLICATE`, `STOPPED`), and halts immediately on auth/provider errors.
   - After checking your Gmail inbox personally, use **CRM pipeline → Quick reply outcome** to mark prospects as **Interested**, **Not interested**, or **Converted** (requires agreement confirmation).

7. **Exporting CSV Files**
   - Click **Lead discovery → Public discovery → Save real leads to `data/discovered_leads.csv`** to refresh the real-prospect CSV file on disk, or use **Download discovered_leads.csv** / **Export filtered leads to CSV** for any filtered view. All exports neutralize spreadsheet formula prefixes (`=`, `+`, `-`, `@`).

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
