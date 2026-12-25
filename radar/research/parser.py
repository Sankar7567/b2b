"""HTML parsing into clean text, metadata, links, forms, and public contact info."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Comment

from radar.utils.normalization import clean_text, normalize_email, normalize_url

_EMAIL_FIND_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE_FIND_RE = re.compile(r"(?:\+?91[\s\-]?)?[6-9]\d{4}[\s\-]?\d{5}|(?:\+91[\s\-]?)?0?\d{2,4}[\s\-]\d{6,8}")
_NOISE_TAGS = ("script", "style", "noscript", "svg", "iframe", "template")
_IGNORED_EMAIL_DOMAINS = (
    "example.com",
    "sentry.io",
    "wixpress.com",
    "schema.org",
    "w3.org",
    "cloudflare.com",
    "googleapis.com",
    "googleusercontent.com",
)
_IGNORED_EMAIL_TLDS = frozenset({"png", "jpg", "jpeg", "gif", "svg", "webp", "css", "js", "ico", "woff", "woff2"})


@dataclass
class FormSummary:
    action: str
    input_names: list[str] = field(default_factory=list)
    submit_text: str = ""
    looks_like_enquiry_form: bool = False


@dataclass
class LinkSummary:
    url: str
    anchor_text: str


@dataclass
class ParsedPage:
    url: str
    title: str = ""
    meta_description: str = ""
    headings: list[str] = field(default_factory=list)
    clean_text: str = ""
    links: list[LinkSummary] = field(default_factory=list)
    forms: list[FormSummary] = field(default_factory=list)
    emails: list[str] = field(default_factory=list)
    phones: list[str] = field(default_factory=list)
    whatsapp_links: list[str] = field(default_factory=list)
    content_hash: str = ""


def parse_html(url: str, html: str, *, max_text_chars: int = 12_000) -> ParsedPage:
    """Parse raw HTML into structured public content without executing scripts."""
    soup = BeautifulSoup(html or "", "html.parser")

    for comment in soup.find_all(string=lambda s: isinstance(s, Comment)):
        comment.extract()
    for tag in soup.find_all(_NOISE_TAGS):
        tag.decompose()

    title = clean_text(soup.title.string) if soup.title and soup.title.string else ""

    meta_description = ""
    meta_tag = soup.find("meta", attrs={"name": re.compile("^description$", re.I)})
    if meta_tag and meta_tag.get("content"):
        meta_description = clean_text(meta_tag.get("content"))

    headings: list[str] = []
    for h_tag in soup.find_all(("h1", "h2", "h3")):
        txt = clean_text(h_tag.get_text(" "))
        if txt and len(txt) <= 180 and txt not in headings:
            headings.append(txt)
        if len(headings) >= 20:
            break

    links: list[LinkSummary] = []
    seen_links: set[str] = set()
    emails: list[str] = []
    seen_emails: set[str] = set()
    phones: list[str] = []
    seen_phones: set[str] = set()
    whatsapp_links: list[str] = []

    for anchor in soup.find_all("a", href=True):
        href = str(anchor.get("href", "")).strip()
        anchor_text = clean_text(anchor.get_text(" "))
        low_href = href.lower()
        if low_href.startswith("mailto:"):
            addr = normalize_email(href)
            if addr and addr not in seen_emails and not _is_ignored_email(addr):
                seen_emails.add(addr)
                emails.append(addr)
            continue
        if low_href.startswith("tel:"):
            phone_val = clean_text(href[4:].split("?", 1)[0])
            if phone_val and phone_val not in seen_phones:
                seen_phones.add(phone_val)
                phones.append(phone_val)
            continue
        if "wa.me/" in low_href or "api.whatsapp.com/" in low_href:
            wa_url = normalize_url(urljoin(url, href))
            if wa_url and wa_url not in whatsapp_links:
                whatsapp_links.append(wa_url)
            continue
        resolved = normalize_url(urljoin(url, href))
        if resolved and resolved not in seen_links:
            seen_links.add(resolved)
            links.append(LinkSummary(url=resolved, anchor_text=anchor_text[:100]))

    forms: list[FormSummary] = []
    for form in soup.find_all("form"):
        action_raw = str(form.get("action", "")).strip()
        action = urljoin(url, action_raw) if action_raw else url
        field_tokens: list[str] = []
        has_password = False
        for inp in form.find_all(("input", "textarea", "select")):
            inp_type = str(inp.get("type", "")).lower()
            if inp_type == "password":
                has_password = True
            if inp_type in ("hidden", "submit", "button", "reset"):
                continue
            token = " ".join(
                filter(
                    None,
                    [
                        str(inp.get("name", "")).strip(),
                        str(inp.get("id", "")).strip(),
                        str(inp.get("placeholder", "")).strip(),
                        inp_type,
                    ],
                )
            )
            if token:
                field_tokens.append(token[:80])

        btn = form.find(("button", "input"), attrs={"type": re.compile("submit", re.I)}) or form.find("button")
        submit_text = ""
        if btn is not None:
            submit_text = clean_text(btn.get("value") or btn.get_text(" "))[:80]

        combined = " ".join(field_tokens + [submit_text, clean_text(form.get_text(" "))[:250]]).lower()
        # Exclude login/search-only forms from counting as enquiry forms.
        is_search_only = ("search" in combined and len(field_tokens) <= 1 and "phone" not in combined and "email" not in combined)
        looks_enquiry = (
            not has_password
            and not is_search_only
            and bool(
                any(
                    kw in combined
                    for kw in (
                        "enquir",
                        "inquir",
                        "admission",
                        "callback",
                        "call back",
                        "counselling",
                        "counseling",
                        "course",
                        "batch",
                        "demo",
                        "register",
                        "apply",
                        "contact",
                        "message",
                    )
                )
                and any(ch in combined for ch in ("email", "phone", "mobile", "name", "tel", "number"))
            )
        )
        forms.append(
            FormSummary(
                action=action,
                input_names=field_tokens[:10],
                submit_text=submit_text,
                looks_like_enquiry_form=looks_enquiry,
            )
        )

    body_text = clean_text(soup.get_text(" "))
    if len(body_text) > max_text_chars:
        body_text = body_text[:max_text_chars]

    for m in _EMAIL_FIND_RE.findall(body_text):
        addr = normalize_email(m)
        if addr and addr not in seen_emails and not _is_ignored_email(addr):
            seen_emails.add(addr)
            emails.append(addr)

    for m in _PHONE_FIND_RE.findall(body_text):
        cleaned = clean_text(m)
        if cleaned and cleaned not in seen_phones:
            seen_phones.add(cleaned)
            phones.append(cleaned)
        if len(phones) >= 10:
            break

    digest = hashlib.sha256(body_text.encode("utf-8", errors="ignore")).hexdigest()[:16]
    return ParsedPage(
        url=url,
        title=title,
        meta_description=meta_description,
        headings=headings,
        clean_text=body_text,
        links=links,
        forms=forms,
        emails=emails[:10],
        phones=phones[:10],
        whatsapp_links=whatsapp_links[:5],
        content_hash=digest,
    )


def _is_ignored_email(addr: str) -> bool:
    if "@" not in addr:
        return True
    local, domain = addr.rsplit("@", 1)
    if not local or "." not in domain:
        return True
    tld = domain.rsplit(".", 1)[1].lower()
    if tld in _IGNORED_EMAIL_TLDS:
        return True
    if local.startswith(("noreply", "no-reply", "donotreply", "sentry", "privacy")):
        return True
    return any(domain == bad or domain.endswith(f".{bad}") for bad in _IGNORED_EMAIL_DOMAINS)
