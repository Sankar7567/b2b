"""Discovery coordinator that manages multiple provider-independent connectors.

RADAR v0.4 generalises public lead discovery across industries. The coordinator
selects and runs enabled ``DiscoveryProvider`` instances against a ``DiscoveryQuery``,
deduplicates results, and returns ``LeadCandidate`` records ready for import.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from radar.discovery.base import DiscoveryProvider, DiscoveryQuery, DiscoveryResult, LeadCandidate


@dataclass
class DiscoveryConfig:
    """Configuration controlling which providers are active and how they behave."""

    providers: dict[str, DiscoveryProvider] = field(default_factory=dict)
    default_provider: str = ""
    dedupe: bool = True
    max_total_records: int = 100


class DiscoveryCoordinator:
    """Coordinate discovery across multiple independent public providers."""

    def __init__(self, config: DiscoveryConfig | None = None) -> None:
        self.config = config or DiscoveryConfig()
        self._providers: dict[str, DiscoveryProvider] = dict(self.config.providers)

    def register(self, provider: DiscoveryProvider) -> None:
        self._providers[provider.name] = provider
        if not self.config.default_provider:
            self.config.default_provider = provider.name

    def discover(self, query: DiscoveryQuery) -> DiscoveryResult:
        result = DiscoveryResult(query=query)

        if not self._providers:
            result.errors.append("No discovery providers are registered.")
            return result

        chosen: list[DiscoveryProvider] = []
        if query.source and query.source in self._providers:
            provider = self._providers[query.source]
            if provider.supports(query):
                chosen = [provider]
        if not chosen:
            default = self._providers.get(self.config.default_provider)
            if default and default.supports(query):
                chosen = [default]
        if not chosen:
            chosen = [p for p in self._providers.values() if p.supports(query)]

        seen_urls: set[str] = set()
        seen_domains: set[str] = set()
        seen_emails: set[str] = set()
        seen_name_city: set[tuple[str, str]] = set()

        for provider in chosen:
            try:
                candidates = provider.discover(query)
            except Exception as exc:  # pragma: no cover - defensive per provider
                result.errors.append(f"{provider.name}: {exc}")
                continue

            result.add_provider(provider.name, len(candidates))

            for cand in candidates:
                if len(result.candidates) >= int(self.config.max_total_records or 100):
                    break
                if not cand.is_valid:
                    continue
                if cand.source_url and cand.source_url in seen_urls:
                    continue
                if cand.domain and cand.domain in seen_domains:
                    continue
                if cand.public_email and cand.public_email in seen_emails:
                    continue
                key = (cand.business_name.lower().strip(), cand.city.lower().strip())
                if key[0] and key in seen_name_city:
                    continue

                seen_urls.add(cand.source_url)
                seen_domains.add(cand.domain)
                seen_emails.add(cand.public_email)
                seen_name_city.add(key)
                result.candidates.append(cand)

        return result

    def import_candidates(
        self,
        repo: Any,
        result: DiscoveryResult,
        *,
        campaign_id: int | None = None,
        auto_research_websites: bool = False,
        fetcher: Any | None = None,
        delay_seconds: float = 0.0,
        progress_cb: Any | None = None,
    ) -> dict[str, Any]:
        """Import discovered candidates into the repository as leads.

        Returns a summary dict with imported/skipped counts and lead ids.
        """
        from radar.database.repository import RadarRepository
        from radar.discovery.deduplication import check_duplicate
        from radar.qualification.scoring import score_and_persist_lead
        from radar.research.researcher import research_lead

        if not isinstance(repo, RadarRepository):
            raise TypeError("repo must be a RadarRepository instance")

        imported = 0
        duplicates_skipped = 0
        ambiguous = 0
        researched = 0
        lead_ids: list[int] = []
        errors: list[str] = list(result.errors)

        existing = repo.find_leads_for_dedup()

        for idx, cand in enumerate(result.candidates):
            payload = cand.to_dict()
            if campaign_id is not None:
                payload["campaign_id"] = campaign_id

            dup = check_duplicate(existing, payload)
            if dup is not None:
                if dup.match_type == "exact":
                    duplicates_skipped += 1
                else:
                    ambiguous += 1
                    repo.create_duplicate_review(
                        payload,
                        candidate_lead_id=dup.candidate_lead_id,
                        match_signals=dup.signals,
                        match_type=dup.match_type,
                    )
                continue

            lead_id = repo.create_lead(payload)
            repo.add_activity(
                lead_id=lead_id,
                activity_type="LEAD_DISCOVERED",
                description=f"Discovered via {cand.discovery_source or 'public provider'} ({cand.source_url}).",
                metadata={"query": cand.discovery_query, "source_type": cand.source_type},
            )
            snapshot = dict(payload)
            snapshot["id"] = lead_id
            existing.append(snapshot)
            imported += 1
            lead_ids.append(lead_id)

            if auto_research_websites and fetcher is not None and cand.website:
                if progress_cb:
                    progress_cb(
                        f"Researching website ({idx + 1}/{len(result.candidates)}): {cand.business_name}"
                    )
                res = research_lead(repo, lead_id, fetcher, use_cache=True)
                if res.status in ("COMPLETED", "PARTIAL"):
                    researched += 1

            score_and_persist_lead(repo, lead_id)
            if delay_seconds > 0:
                import time

                time.sleep(delay_seconds)

        return {
            "discovered": result.count,
            "imported": imported,
            "duplicates_skipped": duplicates_skipped,
            "ambiguous_duplicates": ambiguous,
            "researched": researched,
            "lead_ids": lead_ids,
            "errors": errors,
        }
