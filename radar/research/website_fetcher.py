"""Responsible, SSRF-safe, robots.txt-compliant website fetcher with caching."""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import requests

from radar.config import ResearchConfig
from radar.database.repository import RadarRepository
from radar.utils.logging import get_logger
from radar.utils.validation import ResolverFn, validate_public_url

logger = get_logger("research.fetcher")

_ALLOWED_CONTENT_TYPES = ("text/html", "application/xhtml+xml", "text/plain")
_RETRYABLE_STATUS_CODES = frozenset({502, 503, 504})
_CAPTCHA_SIGNATURES = (
    "cf-browser-verification",
    "checking your browser before accessing",
    "g-recaptcha",
    "hcaptcha",
    "verify you are human",
)


@dataclass
class FetchResult:
    ok: bool
    requested_url: str
    final_url: str = ""
    status_code: int = 0
    content_type: str = ""
    html: str = ""
    from_cache: bool = False
    blocked_by_robots: bool = False
    access_restricted: bool = False
    redirects: list[str] | None = None
    error: str = ""


class WebsiteFetcher:
    """Fetches public business pages within strict politeness and security limits."""

    def __init__(
        self,
        config: ResearchConfig,
        repo: RadarRepository | None = None,
        *,
        session: requests.Session | None = None,
        resolver: ResolverFn | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.config = config
        self.repo = repo
        self.session = session or requests.Session()
        self.resolver = resolver
        self.sleep_fn = sleep_fn
        self._last_request_monotonic: float | None = None
        self._robots_cache: dict[str, tuple[bool, RobotFileParser | None, str, float]] = {}

    def _respect_delay(self, min_delay: float | None = None) -> None:
        delay = max(self.config.request_delay_seconds, min_delay or 0.0)
        if delay <= 0:
            return
        if self._last_request_monotonic is not None:
            elapsed = time.monotonic() - self._last_request_monotonic
            remaining = delay - elapsed
            if remaining > 0:
                self.sleep_fn(remaining)
        self._last_request_monotonic = time.monotonic()

    def _read_bounded(self, resp: requests.Response, max_bytes: int) -> tuple[bytes, bool]:
        chunks: list[bytes] = []
        total = 0
        truncated = False
        for chunk in resp.iter_content(chunk_size=16_384):
            if not chunk:
                continue
            remaining = max_bytes - total
            if len(chunk) > remaining:
                chunks.append(chunk[:remaining])
                total += remaining
                truncated = True
                break
            chunks.append(chunk)
            total += len(chunk)
        return b"".join(chunks), truncated

    def _safe_get_following_redirects(
        self,
        url: str,
        *,
        max_bytes: int,
        require_text: bool = True,
        min_delay: float | None = None,
    ) -> FetchResult:
        current_url = url
        redirects: list[str] = []

        for hop in range(self.config.max_redirects + 1):
            ok, normalized, err = validate_public_url(current_url, resolver=self.resolver)
            if not ok:
                return FetchResult(ok=False, requested_url=url, final_url=current_url, error=err, redirects=redirects)
            current_url = normalized

            resp: requests.Response | None = None
            last_exc: Exception | None = None
            for attempt in range(self.config.max_retries + 1):
                self._respect_delay(min_delay=min_delay)
                try:
                    resp = self.session.get(
                        current_url,
                        headers={"User-Agent": self.config.user_agent},
                        timeout=self.config.request_timeout_seconds,
                        allow_redirects=False,
                        stream=True,
                    )
                except (requests.Timeout, requests.ConnectionError) as exc:
                    last_exc = exc
                    if attempt < self.config.max_retries:
                        self.sleep_fn(0.5 * (attempt + 1))
                        continue
                    return FetchResult(
                        ok=False,
                        requested_url=url,
                        final_url=current_url,
                        error=f"Network error after {attempt + 1} attempt(s): {exc}",
                        redirects=redirects,
                    )
                except requests.RequestException as exc:
                    return FetchResult(
                        ok=False,
                        requested_url=url,
                        final_url=current_url,
                        error=f"HTTP request failed: {exc}",
                        redirects=redirects,
                    )

                if resp.status_code in _RETRYABLE_STATUS_CODES and attempt < self.config.max_retries:
                    resp.close()
                    self.sleep_fn(0.5 * (attempt + 1))
                    continue
                break

            if resp is None:
                return FetchResult(
                    ok=False,
                    requested_url=url,
                    final_url=current_url,
                    error=f"Request failed: {last_exc}",
                    redirects=redirects,
                )

            try:
                if resp.status_code in (301, 302, 303, 307, 308):
                    location = resp.headers.get("Location", "").strip()
                    if not location:
                        return FetchResult(
                            ok=False,
                            requested_url=url,
                            final_url=current_url,
                            status_code=resp.status_code,
                            error="Redirect response missing Location header.",
                            redirects=redirects,
                        )
                    if hop >= self.config.max_redirects:
                        return FetchResult(
                            ok=False,
                            requested_url=url,
                            final_url=current_url,
                            status_code=resp.status_code,
                            error=f"Exceeded maximum redirects ({self.config.max_redirects}).",
                            redirects=redirects,
                        )
                    next_url = urljoin(current_url, location)
                    redirects.append(next_url)
                    current_url = next_url
                    continue

                content_type = resp.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
                if resp.status_code in (401, 403, 429):
                    return FetchResult(
                        ok=False,
                        requested_url=url,
                        final_url=current_url,
                        status_code=resp.status_code,
                        content_type=content_type,
                        access_restricted=True,
                        error=f"Access restricted (HTTP {resp.status_code}); did not retry or bypass.",
                        redirects=redirects,
                    )

                if resp.status_code >= 400:
                    return FetchResult(
                        ok=False,
                        requested_url=url,
                        final_url=current_url,
                        status_code=resp.status_code,
                        content_type=content_type,
                        error=f"HTTP {resp.status_code} returned for {current_url}.",
                        redirects=redirects,
                    )

                if require_text and content_type and content_type not in _ALLOWED_CONTENT_TYPES:
                    return FetchResult(
                        ok=False,
                        requested_url=url,
                        final_url=current_url,
                        status_code=resp.status_code,
                        content_type=content_type,
                        error=f"Skipped unsupported Content-Type: {content_type}.",
                        redirects=redirects,
                    )

                content_length = resp.headers.get("Content-Length", "").strip()
                raw_bytes, truncated = self._read_bounded(resp, max_bytes)
                if truncated:
                    logger.info(
                        "Truncated response from %s at %d bytes (Content-Length=%s)",
                        current_url,
                        max_bytes,
                        content_length or "unknown",
                    )
                encoding = resp.encoding or "utf-8"
                try:
                    text = raw_bytes.decode(encoding, errors="replace")
                except LookupError:
                    text = raw_bytes.decode("utf-8", errors="replace")

                return FetchResult(
                    ok=True,
                    requested_url=url,
                    final_url=current_url,
                    status_code=resp.status_code,
                    content_type=content_type,
                    html=text,
                    redirects=redirects,
                )
            finally:
                resp.close()

        return FetchResult(
            ok=False,
            requested_url=url,
            final_url=current_url,
            error="Too many redirects.",
            redirects=redirects,
        )

    def _check_robots(self, url: str) -> tuple[bool, str, float]:
        """Return (is_allowed, reason, crawl_delay)."""
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin in self._robots_cache:
            allowed_base, parser, cached_err, cached_delay = self._robots_cache[origin]
            if not allowed_base:
                return False, cached_err, cached_delay
            if parser is None:
                return True, "", cached_delay
            if not parser.can_fetch(self.config.user_agent, url):
                return False, f"Disallowed by {origin}/robots.txt.", cached_delay
            return True, "", cached_delay

        robots_url = f"{origin}/robots.txt"
        result = self._safe_get_following_redirects(
            robots_url,
            max_bytes=min(131_072, self.config.max_page_bytes),
            require_text=False,
        )

        if result.ok:
            rp = RobotFileParser()
            rp.parse(result.html.splitlines())
            crawl_delay_raw = rp.crawl_delay(self.config.user_agent)
            crawl_delay = float(crawl_delay_raw) if crawl_delay_raw is not None else 0.0
            if crawl_delay > self.config.max_crawl_delay_seconds:
                msg = (
                    f"robots.txt crawl-delay ({crawl_delay:.1f}s) exceeds configured limit "
                    f"({self.config.max_crawl_delay_seconds:.1f}s)."
                )
                self._robots_cache[origin] = (False, rp, msg, crawl_delay)
                return False, msg, crawl_delay
            self._robots_cache[origin] = (True, rp, "", crawl_delay)
            if not rp.can_fetch(self.config.user_agent, url):
                return False, f"Disallowed by {robots_url}.", crawl_delay
            return True, "", crawl_delay

        # 404 / 410 means no robots.txt restrictions exist.
        if result.status_code in (404, 410):
            self._robots_cache[origin] = (True, None, "", 0.0)
            return True, "", 0.0

        # Conservative fail-closed: do not crawl if robots.txt returns 401/403/429/5xx or network error.
        msg = f"Could not verify {robots_url} ({result.error}); skipped conservatively."
        self._robots_cache[origin] = (False, None, msg, 0.0)
        return False, msg, 0.0

    def fetch(self, raw_url: str, *, use_cache: bool = True) -> FetchResult:
        ok, normalized, err = validate_public_url(raw_url, resolver=self.resolver)
        if not ok:
            return FetchResult(ok=False, requested_url=raw_url, error=err)

        if use_cache and self.repo is not None and self.config.cache_ttl_hours > 0:
            cached = self.repo.get_cached_page(normalized)
            if cached is not None:
                return FetchResult(
                    ok=True,
                    requested_url=normalized,
                    final_url=cached["final_url"],
                    status_code=int(cached["status_code"]),
                    content_type=cached["content_type"],
                    html=cached["body"],
                    from_cache=True,
                )

        allowed, robots_reason, crawl_delay = self._check_robots(normalized)
        if not allowed:
            return FetchResult(
                ok=False,
                requested_url=normalized,
                final_url=normalized,
                blocked_by_robots=True,
                error=robots_reason,
            )

        result = self._safe_get_following_redirects(
            normalized,
            max_bytes=self.config.max_page_bytes,
            require_text=True,
            min_delay=crawl_delay,
        )
        if not result.ok:
            return result

        # Detect CAPTCHA / bot-challenge interstitials and refuse to bypass or pollute observations.
        low_html = result.html[:8000].lower()
        if any(sig in low_html for sig in _CAPTCHA_SIGNATURES):
            return FetchResult(
                ok=False,
                requested_url=normalized,
                final_url=result.final_url,
                status_code=result.status_code,
                content_type=result.content_type,
                access_restricted=True,
                redirects=result.redirects,
                error="Page appears to show a CAPTCHA or bot-verification challenge; skipped.",
            )

        if self.repo is not None and self.config.cache_ttl_hours > 0:
            expires_at = (
                datetime.now(timezone.utc) + timedelta(hours=self.config.cache_ttl_hours)
            ).strftime("%Y-%m-%dT%H:%M:%SZ")
            self.repo.put_cached_page(
                url=normalized,
                final_url=result.final_url,
                status_code=result.status_code,
                content_type=result.content_type,
                body=result.html,
                expires_at=expires_at,
            )

        return result
