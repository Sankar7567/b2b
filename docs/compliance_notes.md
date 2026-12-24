# Compliance, Privacy & Security Notes (Operator Responsibilities)

> **Important:** RADAR provides technical guardrails (provenance tracking, `robots.txt` checks, suppression lists, human review, redacted logging). Those features **do not by themselves constitute legal compliance**. The operator remains responsible for complying with applicable laws and platform terms.

## 1. Data Source & Crawling Rules

- Collect only publicly available business information from permitted sources (manual entry, your own research, or licensed datasets).
- Do **not** scrape search engine result pages, restricted business directories, or login-walled sites.
- Do **not** bypass `robots.txt`, CAPTCHAs, rate limits, authentication, or technical access controls.
- Maintain `source_url` provenance for each lead so you know where information came from.

## 2. Indian Data Protection (DPDP Act, 2023) & Privacy Hygiene

- Focus on **business/institutional contact details** (`admissions@`, `info@`, official phone numbers) rather than collecting sensitive or unnecessary personal data.
- Do not store protected/sensitive personal attributes (religion, caste, health, politics, biometrics, etc.) or use them in qualification scoring.
- Honour requests for access, correction, or deletion promptly: delete the lead record if asked, and retain only the minimal suppression entry (`email` or `business_domain`) needed to respect future do-not-contact wishes.
- Keep `data/radar.db`, backups, exports, `.env`, and Gmail tokens protected with appropriate local OS file permissions and full-disk encryption where available.

## 3. Responsible B2B Email Outreach

- Use your real name, honest business identity, and a working reply-to email/phone.
- Never fabricate previous conversations, mutual connections, customer testimonials, research claims, or metrics.
- Review and approve every initial email individually before sending.
- Always include a clear, frictionless opt-out instruction (e.g., reply `"no thanks"`).
- Immediately add opt-outs to **Settings → Suppression list** (or transition the lead to `DO_NOT_CONTACT`, which adds a suppression entry automatically).
- Verify whether any target country outside India imposes stricter B2B electronic-mail consent requirements before contacting businesses there.

## 4. Optional AI Provider Data Handling

- Do not paste private student data, client PII, or secrets into external LLM endpoints.
- External website text is treated strictly as untrusted data inside `<untrusted_website_data>` tags to reduce prompt-injection risk, but operators should still review every AI-assisted summary and draft before approval.
- Keep coding-assistant API credentials separate from RADAR's runtime `.env`.

## 5. Secrets & Version Control

- Never commit `.env`, `credentials.json`, `token.json`, `data/*.db`, exports, or logs to Git (`.gitignore` excludes them by default).
- RADAR scrubs `LLM_API_KEY`, `Bearer` tokens, and `sk-...` patterns from log files, but always inspect before sharing logs externally.
