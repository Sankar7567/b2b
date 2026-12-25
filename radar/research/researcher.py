"""Orchestrates website research, evidence persistence, and optional AI summarisation."""

from __future__ import annotations

from dataclasses import dataclass, field

from radar.database.repository import RadarRepository
from radar.integrations.llm_base import (
    LLMProvider,
    NullLLMProvider,
    load_research_prompt_template,
    wrap_untrusted_content,
)
from radar.industry.profiles import IndustryProfile
from radar.models import ResearchStatus
from radar.research.extractor import (
    ExtractedInsight,
    build_workflow_hypotheses,
    extract_insights_from_page,
    select_priority_links,
)
from radar.research.parser import parse_html
from radar.research.website_fetcher import WebsiteFetcher
from radar.utils.logging import get_logger
from radar.utils.normalization import utc_now_iso

logger = get_logger("research.orchestrator")


@dataclass
class ResearchResult:
    lead_id: int
    status: str
    pages_fetched: int = 0
    pages_failed: int = 0
    observations_stored: int = 0
    hypotheses_stored: int = 0
    summary: str = ""
    summary_mode: str = "deterministic"
    errors: list[str] = field(default_factory=list)
    used_cache_pages: int = 0


def _build_deterministic_summary(
    business_name: str, insights: list[ExtractedInsight], pages_fetched: int
) -> str:
    if not insights:
        return f"Fetched {pages_fetched} page(s) for {business_name}, with limited extractable business details."
    obs = [i for i in insights if i.record_type == "observation"]
    hyps = [i for i in insights if i.record_type == "hypothesis"]
    lines: list[str] = [f"Deterministic summary from {pages_fetched} permitted public page(s):"]
    seen_obs: set[str] = set()
    for item in obs:
        short = item.observation[:180]
        if short in seen_obs:
            continue
        seen_obs.add(short)
        lines.append(f"- Observed: {short} (source: {item.page_url})")
        if len(seen_obs) >= 5:
            break
    if hyps:
        lines.append(f"- {hyps[0].observation}")
    return "\n".join(lines)


def research_lead(
    repo: RadarRepository,
    lead_id: int,
    fetcher: WebsiteFetcher,
    *,
    llm_provider: LLMProvider | None = None,
    use_cache: bool = True,
    industry_profile: IndustryProfile | None = None,
) -> ResearchResult:
    """Research one lead's official website and persist sourced evidence records.

    Never crashes the caller when a site fails, blocks crawling, or lacks a URL.

    If ``industry_profile`` is supplied, the research prioritises pages and
    observations relevant to that industry while preserving source-backed
    evidence and confidence levels.
    """
    from radar.industry.profiles import profile_for_key

    lead = repo.get_lead(lead_id)
    if not lead:
        raise ValueError(f"Lead #{lead_id} not found.")

    if industry_profile is None:
        industry_profile = profile_for_key(
            None, lead.get("industry_profile") or None
        )

    website = (lead.get("website") or "").strip()
    if not website:
        repo.update_lead(
            lead_id,
            {
                "research_status": ResearchStatus.NO_WEBSITE.value,
                "last_research_error": "No website URL configured for this lead.",
                "last_researched_at": utc_now_iso(),
            },
        )
        repo.add_activity(
            lead_id=lead_id,
            activity_type="RESEARCH_SKIPPED",
            description="Skipped website research: no website URL recorded.",
        )
        return ResearchResult(
            lead_id=lead_id,
            status=ResearchStatus.NO_WEBSITE.value,
            errors=["No website URL configured."],
        )

    repo.update_lead(
        lead_id,
        {"research_status": ResearchStatus.IN_PROGRESS.value, "last_research_error": ""},
    )

    result = ResearchResult(lead_id=lead_id, status=ResearchStatus.FAILED.value)
    records_to_store: list[dict[str, object]] = []
    all_insights: list[ExtractedInsight] = []
    discovered_emails: list[str] = []
    email_sources: dict[str, str] = {}
    discovered_phones: list[str] = []

    home_fetch = fetcher.fetch(website, use_cache=use_cache)
    if not home_fetch.ok:
        status = (
            ResearchStatus.BLOCKED_ROBOTS.value
            if home_fetch.blocked_by_robots
            else ResearchStatus.FAILED.value
        )
        result.status = status
        result.pages_failed = 1
        result.errors.append(home_fetch.error)
        repo.update_lead(
            lead_id,
            {
                "research_status": status,
                "last_research_error": home_fetch.error,
                "last_researched_at": utc_now_iso(),
            },
        )
        repo.add_activity(
            lead_id=lead_id,
            activity_type="RESEARCH_FAILED",
            description=f"Website research stopped ({status}): {home_fetch.error}",
            metadata={"url": website},
        )
        return result

    home_parsed = parse_html(home_fetch.final_url, home_fetch.html)
    result.pages_fetched += 1
    if home_fetch.from_cache:
        result.used_cache_pages += 1
    for em in home_parsed.emails:
        if em not in email_sources:
            email_sources[em] = home_fetch.final_url
            discovered_emails.append(em)
    discovered_phones.extend(home_parsed.phones)

    records_to_store.append(
        {
            "page_url": home_fetch.final_url,
            "page_title": home_parsed.title,
            "extracted_content": home_parsed.clean_text[:5000],
            "observation": f"Fetched homepage ({home_fetch.status_code}).",
            "evidence": home_parsed.meta_description or home_parsed.title or home_fetch.final_url,
            "confidence": "high",
            "record_type": "page",
            "page_kind": "homepage",
            "content_hash": home_parsed.content_hash,
        }
    )
    home_insights = extract_insights_from_page(home_parsed, "homepage")
    all_insights.extend(home_insights)

    max_extra = max(0, fetcher.config.max_pages_per_site - 1)
    extra_targets = list(
        select_priority_links(
            home_fetch.final_url, home_parsed.links, max_additional_pages=max_extra
        )
    )
    # Add standard permitted public contact/admissions paths as fallback when
    # homepage navigation lacks explicit links (e.g. JS menus) and budget remains.
    # Only when the homepage exposes no links at all — never when links already exist.
    if not extra_targets:
        from urllib.parse import urljoin, urlsplit

        parsed_home = urlsplit(home_fetch.final_url)
        base_origin = f"{parsed_home.scheme}://{parsed_home.netloc}/"
        existing_urls = {home_fetch.final_url.rstrip("/")} | {u.rstrip("/") for _, u in extra_targets}
        fallback_paths = (
            ("contact", "contact"),
            ("contact", "contact-us"),
            ("admissions", "admissions"),
            ("about", "about-us"),
        )
        for kind, rel_path in fallback_paths:
            if len(extra_targets) >= max_extra:
                break
            candidate_url = urljoin(base_origin, rel_path)
            if candidate_url.rstrip("/") not in existing_urls:
                extra_targets.append((kind, candidate_url))
                existing_urls.add(candidate_url.rstrip("/"))

    for page_kind, target_url in extra_targets:
        fetch_res = fetcher.fetch(target_url, use_cache=use_cache)
        if not fetch_res.ok:
            result.pages_failed += 1
            result.errors.append(f"{target_url}: {fetch_res.error}")
            logger.info("Skipping subpage %s: %s", target_url, fetch_res.error)
            continue

        parsed = parse_html(fetch_res.final_url, fetch_res.html)
        result.pages_fetched += 1
        if fetch_res.from_cache:
            result.used_cache_pages += 1
        for em in parsed.emails:
            if em not in email_sources:
                email_sources[em] = fetch_res.final_url
                discovered_emails.append(em)
        discovered_phones.extend(parsed.phones)

        records_to_store.append(
            {
                "page_url": fetch_res.final_url,
                "page_title": parsed.title,
                "extracted_content": parsed.clean_text[:5000],
                "observation": f"Fetched {page_kind} page ({fetch_res.status_code}).",
                "evidence": parsed.meta_description or parsed.title or fetch_res.final_url,
                "confidence": "high",
                "record_type": "page",
                "page_kind": page_kind,
                "content_hash": parsed.content_hash,
            }
        )
        all_insights.extend(extract_insights_from_page(parsed, page_kind))

    hypotheses = build_workflow_hypotheses(home_fetch.final_url, all_insights)
    all_insights.extend(hypotheses)

    for ins in all_insights:
        records_to_store.append(
            {
                "page_url": ins.page_url,
                "page_title": ins.page_title,
                "extracted_content": "",
                "observation": ins.observation,
                "evidence": ins.evidence,
                "confidence": ins.confidence,
                "record_type": ins.record_type,
                "page_kind": ins.page_kind,
                "content_hash": "",
            }
        )
        if ins.record_type == "hypothesis":
            result.hypotheses_stored += 1
        else:
            result.observations_stored += 1

    # Deterministic summary (always computed as safe baseline / fallback).
    summary = _build_deterministic_summary(
        lead["business_name"], all_insights, result.pages_fetched
    )
    summary_mode = "deterministic"

    # Optional AI enhancement (MODE B) — strictly treats website data as untrusted.
    active_llm = llm_provider or NullLLMProvider()
    if active_llm.is_configured and all_insights:
        excerpt_lines = [
            f"- [{ins.record_type}] ({ins.page_url}) {ins.observation} | Evidence: {ins.evidence[:180]}"
            for ins in all_insights[:15]
        ]
        sys_prompt, user_tmpl = load_research_prompt_template()
        location = ", ".join(filter(None, [lead.get("city", ""), lead.get("state", "")])) or "Unknown"
        user_prompt = user_tmpl.format(
            business_name=lead["business_name"],
            location=location,
            industry=lead.get("industry", ""),
            extracted_excerpts=wrap_untrusted_content("\n".join(excerpt_lines)),
        )
        llm_res = active_llm.generate(sys_prompt, user_prompt, max_tokens=420)
        if llm_res.ok and llm_res.text:
            summary = llm_res.text
            summary_mode = "llm"
            records_to_store.append(
                {
                    "page_url": home_fetch.final_url,
                    "page_title": "AI Summary (derived from stored evidence)",
                    "extracted_content": "",
                    "observation": llm_res.text[:2000],
                    "evidence": "Generated from extracted excerpts listed above.",
                    "confidence": "medium",
                    "record_type": "ai_summary",
                    "page_kind": "summary",
                    "content_hash": "",
                }
            )
        else:
            result.errors.append(f"AI summary skipped (fallback to deterministic): {llm_res.error}")

    repo.replace_research_records(lead_id, records_to_store)

    final_status = (
        ResearchStatus.PARTIAL.value
        if result.pages_failed > 0
        else ResearchStatus.COMPLETED.value
    )
    result.status = final_status
    result.summary = summary
    result.summary_mode = summary_mode

    lead_updates: dict[str, object] = {
        "research_status": final_status,
        "research_summary": summary,
        "last_researched_at": utc_now_iso(),
        "last_research_error": "; ".join(result.errors[:3]),
    }
    # Fill blank public contact fields or confirm existing emails ONLY when directly observed on official site.
    existing_email = (lead.get("public_email") or "").strip().lower()
    lead_domain = (lead.get("domain") or "").strip().lower()
    if discovered_emails:
        # Prefer email matching the lead's official website domain, then admissions/info/contact prefixes.
        def _email_rank(addr: str) -> tuple[int, int]:
            dom = addr.rsplit("@", 1)[-1].lower()
            same_dom = 0 if (lead_domain and (dom == lead_domain or dom.endswith(f".{lead_domain}"))) else 1
            local = addr.split("@", 1)[0].lower()
            pref = 0 if local.startswith(("admissions", "admission", "info", "contact", "enquiry", "enquiries", "office", "admin", "hello", "desk")) else 1
            return (same_dom, pref)

        best_email = sorted(discovered_emails, key=_email_rank)[0]
        if existing_email and existing_email in email_sources:
            lead_updates["contact_verification_status"] = "verified_website_page"
            lead_updates["email_source_url"] = email_sources[existing_email]
        elif not existing_email:
            lead_updates["public_email"] = best_email
            lead_updates["contact_verification_status"] = "verified_website_page"
            lead_updates["email_source_url"] = email_sources[best_email]
    elif not existing_email:
        lead_updates["contact_verification_status"] = "missing"

    if not (lead.get("public_phone") or "").strip() and discovered_phones:
        lead_updates["public_phone"] = discovered_phones[0]

    # Move NEW -> RESEARCHING gently (leave later CRM statuses untouched).
    if lead.get("lifecycle_status") == "NEW":
        lead_updates["lifecycle_status"] = "RESEARCHING"

    repo.update_lead(lead_id, lead_updates)
    repo.add_activity(
        lead_id=lead_id,
        activity_type="RESEARCH_COMPLETED",
        description=(
            f"Researched {result.pages_fetched} page(s); stored {result.observations_stored} "
            f"observation(s) and {result.hypotheses_stored} hypothesis/hypotheses ({summary_mode})."
        ),
        metadata={
            "status": final_status,
            "pages_fetched": result.pages_fetched,
            "pages_failed": result.pages_failed,
            "used_cache_pages": result.used_cache_pages,
        },
    )
    return result
