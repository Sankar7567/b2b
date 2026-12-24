# Limitations & Future Roadmap (v0.1 → v0.2+)

## Known Limitations in v0.1

1. **Static HTML website research only:** `requests` + `BeautifulSoup` cannot execute client-side JavaScript. Heavily JS-rendered single-page apps may yield minimal text (marked transparently as low evidence / needs manual review rather than guessing).
2. **Heuristic rule-based extraction & scoring:** keyword rules can miss phrasing variations or non-English (e.g., Hindi/regional language) copy on Indian institute sites. Manual review remains essential.
3. **No automated inbox reply sync:** Gmail integration creates drafts and sends individually approved emails using the narrow `gmail.compose` scope; replies must currently be recorded manually in the CRM (`REPLIED` status + note).
4. **No automated follow-up email sequences:** by design in v0.1 to avoid accidental spam. Follow-up reminders are tracked in the CRM so the operator sends any follow-up deliberately.
5. **Single-user local SQLite:** designed for one developer on one laptop. Not intended for concurrent multi-user web hosting without migrating the repository adapter to PostgreSQL and adding authentication.
6. **Sub-directory / multi-branch nuances:** two branches sharing a website domain will be flagged as duplicates unless manually marked `keep_separate` in the review queue.
7. **Live Gmail OAuth requires user-supplied GCP project:** automated tests verify Gmail draft/send via mocks; real OAuth consent flow requires the operator's Google Cloud Desktop credentials JSON.

## Recommended Next Milestones

### Milestone v0.2 (After first 20–30 real outreach conversations)
- Track which subject lines, draft variants (`short`/`standard`/`detailed`), and observed signals produce replies — refine scoring weights using real outcomes instead of guesses.
- Add optional read-only reply matching (`gmail.readonly` opt-in) or manual `.eml` reply import.
- Support optional Hindi/bilingual keyword patterns if needed for regional coaching institutes.

### Milestone v0.3 (Only when justified by paying customer traction)
- Permitted discovery-provider plugins (e.g., official public datasets or licensed APIs) implementing `DiscoveryProvider`.
- PostgreSQL adapter behind `radar/database/` if multi-device/team access becomes necessary.
- Simple cohort/time-series conversion analytics once months of real outreach history exist.
