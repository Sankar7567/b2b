"""Deterministic evidence-backed extraction from parsed business webpages."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from radar.research.parser import LinkSummary, ParsedPage
from radar.utils.normalization import extract_domain

_PRIORITY_PATTERNS: list[tuple[str, tuple[str, ...]]] = [
    ("about", ("about", "who-we-are", "overview", "our-story", "faculty", "institute")),
    ("courses", ("course", "program", "programme", "batch", "class", "coaching", "curriculum", "exam")),
    ("admissions", ("admission", "enrol", "enroll", "apply", "register", "scholarship", "counselling", "counseling")),
    ("contact", ("contact", "reach-us", "enquir", "inquir", "center", "centre", "branch", "location")),
]

_COURSE_KEYWORDS = (
    "jee",
    "neet",
    "gate",
    "ese",
    "upsc",
    "ssc",
    "cat",
    "clat",
    "cuet",
    "ca foundation",
    "ca inter",
    "foundation course",
    "crash course",
    "test series",
    "python",
    "java",
    "full stack",
    "full-stack",
    "data science",
    "web development",
    "digital marketing",
    "tally",
    "programming",
    "coding",
    "classroom program",
    "online batch",
    "weekend batch",
    "coaching",
)

_AUDIENCE_KEYWORDS = (
    "class 8",
    "class 9",
    "class 10",
    "class 11",
    "class 12",
    "11th",
    "12th",
    "droppers",
    "repeaters",
    "aspirants",
    "undergraduate",
    "graduates",
    "engineering students",
    "working professionals",
    "freshers",
    "college students",
    "school students",
)

_ADMISSION_KEYWORDS = (
    "admissions open",
    "admission open",
    "admission process",
    "enrol now",
    "enroll now",
    "register now",
    "book a demo",
    "free demo",
    "free counselling",
    "free counseling",
    "scholarship test",
    "entrance test",
    "apply online",
    "new batch",
    "batch starting",
    "limited seats",
)

_ANNOUNCEMENT_RE = re.compile(
    r"([^.!?]{0,60}\b(?:admissions?\s+open|new\s+batch|batch\s+start\w*|scholarship\s+test|"
    r"registration\s+open|demo\s+class|counselling\s+session|enrol\w*\s+open)\b[^.!?]{0,100})",
    re.IGNORECASE,
)


@dataclass
class ExtractedInsight:
    page_url: str
    page_title: str
    page_kind: str
    category: str  # description | courses | audience | admissions | enquiry_channel | enquiry_form | announcement | contact | hypothesis
    observation: str
    evidence: str
    confidence: str  # high | medium | low
    record_type: str = "observation"  # observation | hypothesis


def classify_page_kind(url: str, anchor_text: str = "") -> str:
    parts = urlsplit(url)
    path = parts.path.strip("/").lower()
    if not path or path in ("index.html", "index.php", "home"):
        return "homepage"
    haystack = f"{path} {anchor_text.lower()}"
    for kind, tokens in _PRIORITY_PATTERNS:
        if any(tok in haystack for tok in tokens):
            return kind
    return "other"


def select_priority_links(
    homepage_url: str,
    links: list[LinkSummary],
    *,
    max_additional_pages: int = 4,
) -> list[tuple[str, str]]:
    """Select same-domain priority pages (About, Courses, Admissions, Contact)."""
    home_domain = extract_domain(homepage_url)
    selected: list[tuple[str, str]] = []
    seen_urls: set[str] = {homepage_url.rstrip("/")}
    seen_kinds: set[str] = set()

    # Skip obvious non-HTML downloads.
    skip_exts = (".pdf", ".jpg", ".jpeg", ".png", ".gif", ".svg", ".zip", ".mp4", ".docx", ".xlsx")

    scored: list[tuple[int, str, str]] = []
    for link in links:
        norm = link.url.rstrip("/")
        if norm in seen_urls:
            continue
        if extract_domain(link.url) != home_domain:
            continue
        if urlsplit(link.url).path.lower().endswith(skip_exts):
            continue
        kind = classify_page_kind(link.url, link.anchor_text)
        if kind in ("homepage", "other"):
            continue
        priority_idx = next(
            (i for i, (k, _) in enumerate(_PRIORITY_PATTERNS) if k == kind), 99
        )
        scored.append((priority_idx, kind, link.url))

    # First pass: one page per priority kind (about, courses, admissions, contact).
    for _, kind, url in sorted(scored, key=lambda item: (item[0], len(item[2]))):
        if len(selected) >= max_additional_pages:
            break
        if kind in seen_kinds:
            continue
        seen_kinds.add(kind)
        seen_urls.add(url.rstrip("/"))
        selected.append((kind, url))

    # Second pass: fill any remaining slots with other priority pages.
    if len(selected) < max_additional_pages:
        for _, kind, url in sorted(scored, key=lambda item: (item[0], len(item[2]))):
            if len(selected) >= max_additional_pages:
                break
            if url.rstrip("/") in seen_urls:
                continue
            seen_urls.add(url.rstrip("/"))
            selected.append((kind, url))

    return selected


def _snippet_around(text: str, keyword: str, radius: int = 85) -> str:
    idx = text.lower().find(keyword.lower())
    if idx < 0:
        return ""
    start = max(0, idx - radius // 2)
    end = min(len(text), idx + len(keyword) + radius)
    return text[start:end].strip()


def extract_insights_from_page(page: ParsedPage, page_kind: str) -> list[ExtractedInsight]:
    """Extract only observations directly evidenced by retrieved page text/HTML."""
    insights: list[ExtractedInsight] = []
    text = page.clean_text
    low_text = text.lower()

    # 1. Business description
    desc = page.meta_description
    if not desc and page_kind in ("homepage", "about") and len(text) >= 60:
        desc = text[:240].strip()
    if desc:
        insights.append(
            ExtractedInsight(
                page_url=page.url,
                page_title=page.title,
                page_kind=page_kind,
                category="description",
                observation=f"Public business description: {desc[:220]}",
                evidence=desc[:280],
                confidence="high" if page.meta_description else "medium",
            )
        )

    # 2. Courses / programmes
    matched_courses = [kw for kw in _COURSE_KEYWORDS if re.search(rf"\b{re.escape(kw)}\b", low_text)]
    if matched_courses:
        sample_snippet = _snippet_around(text, matched_courses[0])
        display = ", ".join(matched_courses[:8])
        insights.append(
            ExtractedInsight(
                page_url=page.url,
                page_title=page.title,
                page_kind=page_kind,
                category="courses",
                observation=f"Mentions courses/programmes related to: {display}.",
                evidence=sample_snippet[:280],
                confidence="high" if len(matched_courses) >= 2 else "medium",
            )
        )

    # 3. Intended student audience
    matched_audience = [kw for kw in _AUDIENCE_KEYWORDS if kw in low_text]
    if matched_audience:
        sample_snippet = _snippet_around(text, matched_audience[0])
        insights.append(
            ExtractedInsight(
                page_url=page.url,
                page_title=page.title,
                page_kind=page_kind,
                category="audience",
                observation=f"References intended student groups: {', '.join(matched_audience[:6])}.",
                evidence=sample_snippet[:280],
                confidence="medium",
            )
        )

    # 4. Admission-related info
    matched_adm = [kw for kw in _ADMISSION_KEYWORDS if kw in low_text]
    if matched_adm:
        sample_snippet = _snippet_around(text, matched_adm[0])
        insights.append(
            ExtractedInsight(
                page_url=page.url,
                page_title=page.title,
                page_kind=page_kind,
                category="admissions",
                observation=f"Includes admission/enrolment signals: {', '.join(matched_adm[:6])}.",
                evidence=sample_snippet[:280],
                confidence="high" if page_kind == "admissions" or len(matched_adm) >= 2 else "medium",
            )
        )

    # 5. Announcements
    announcements: list[str] = []
    for match in _ANNOUNCEMENT_RE.finditer(text):
        snippet = match.group(1).strip()
        if snippet and snippet not in announcements:
            announcements.append(snippet)
        if len(announcements) >= 2:
            break
    for ann in announcements:
        insights.append(
            ExtractedInsight(
                page_url=page.url,
                page_title=page.title,
                page_kind=page_kind,
                category="announcement",
                observation=f"Visible announcement: {ann[:200]}",
                evidence=ann[:280],
                confidence="medium",
            )
        )

    # 6. Visible enquiry forms
    enquiry_forms = [f for f in page.forms if f.looks_like_enquiry_form]
    if enquiry_forms:
        f = enquiry_forms[0]
        fields_desc = ", ".join(f.input_names[:6]) or "contact fields"
        insights.append(
            ExtractedInsight(
                page_url=page.url,
                page_title=page.title,
                page_kind=page_kind,
                category="enquiry_form",
                observation=(
                    f"Observed {len(enquiry_forms)} online enquiry/admission form(s) "
                    f"(fields: {fields_desc})."
                ),
                evidence=f"Form action={f.action}; submit='{f.submit_text}'; inputs=[{fields_desc}]",
                confidence="high",
            )
        )

    # 7. Public enquiry channels & contact details
    channels: list[str] = []
    if page.emails:
        channels.append(f"email ({', '.join(page.emails[:2])})")
    if page.phones:
        channels.append(f"phone ({', '.join(page.phones[:2])})")
    if page.whatsapp_links:
        channels.append("WhatsApp link")
    if channels:
        insights.append(
            ExtractedInsight(
                page_url=page.url,
                page_title=page.title,
                page_kind=page_kind,
                category="contact",
                observation=f"Public business contact channels listed: {'; '.join(channels)}.",
                evidence="; ".join(page.emails[:2] + page.phones[:2] + page.whatsapp_links[:1])[:280],
                confidence="high",
            )
        )

    return insights


def build_workflow_hypotheses(
    page_url: str,
    insights: list[ExtractedInsight],
) -> list[ExtractedInsight]:
    """Generate explicitly-labeled hypotheses (NOT facts) from observed channels."""
    categories = {i.category for i in insights}
    hypotheses: list[ExtractedInsight] = []
    has_form = "enquiry_form" in categories
    has_courses = "courses" in categories
    has_admissions = "admissions" in categories
    has_contact = "contact" in categories

    channel_count = int(has_form) + int(
        any("whatsapp" in i.observation.lower() for i in insights if i.category == "contact")
    ) + int(
        any("phone" in i.observation.lower() for i in insights if i.category == "contact")
    ) + int(
        any("email" in i.observation.lower() for i in insights if i.category == "contact")
    )

    if has_form and channel_count >= 2:
        hypotheses.append(
            ExtractedInsight(
                page_url=page_url,
                page_title="",
                page_kind="hypothesis",
                category="hypothesis",
                observation=(
                    "Hypothesis (not verified): Multiple public enquiry channels appear alongside a web form, "
                    "so staff may benefit from keeping enquiries and follow-ups in one structured tracker."
                ),
                evidence=f"Observed enquiry form plus {channel_count} enquiry channels across fetched pages.",
                confidence="low",
                record_type="hypothesis",
            )
        )
    elif has_courses and has_admissions and has_contact:
        hypotheses.append(
            ExtractedInsight(
                page_url=page_url,
                page_title="",
                page_kind="hypothesis",
                category="hypothesis",
                observation=(
                    "Hypothesis (not verified): Because courses and admission details are actively promoted, "
                    "a lightweight enquiry and follow-up workflow could potentially help if leads are currently "
                    "tracked manually."
                ),
                evidence="Observed course listings, admission references, and public contact channels.",
                confidence="low",
                record_type="hypothesis",
            )
        )
    return hypotheses
