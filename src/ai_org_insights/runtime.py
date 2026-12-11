"""Wire settings to providers, metadata, and the on-disk cache."""

from __future__ import annotations

from dataclasses import replace

from ai_org_insights.errors import AoiError
from ai_org_insights.http import HttpClient
from ai_org_insights.metadata import EmptyMetadata, ProjectMetadataSource, load_metadata
from ai_org_insights.providers.demo import DemoOpenAI, DemoXAI, demo_metadata
from ai_org_insights.providers.openai import OpenAIProvider
from ai_org_insights.providers.xai import XAIProvider
from ai_org_insights.settings import Settings
from ai_org_insights.storage.cache import DatasetStore, JsonCache

DEMO_COMBINED_BUDGET = 350.0


def build_providers(settings: Settings) -> list:
    if settings.demo:
        now = settings.clock()
        return [DemoOpenAI(now), DemoXAI(now)]
    http = HttpClient(timeout=settings.http_timeout)
    providers = []
    if settings.openai.configured:
        providers.append(
            OpenAIProvider(
                org_id=settings.openai.account_id or "",
                api_key=settings.openai.api_key or "",
                base_url=settings.openai.base_url,
                http=http,
            )
        )
    if settings.xai.configured:
        providers.append(
            XAIProvider(
                team_id=settings.xai.account_id or "",
                api_key=settings.xai.api_key or "",
                team_name=settings.xai.display_name,
                base_url=settings.xai.base_url,
                http=http,
            )
        )
    return providers


def select_providers(providers: list, which: str) -> list:
    if which == "all":
        selected = list(providers)
    else:
        selected = [provider for provider in providers if provider.name == which]
    if not selected:
        if which == "all":
            raise AoiError(
                "no providers configured. Set OPENAI_ADMIN_KEY and OPENAI_ORG_ID, "
                "and/or XAI_MANAGEMENT_KEY and XAI_TEAM_ID, or pass --demo."
            )
        raise AoiError(f"provider {which!r} is not configured")
    return selected


def resolve_metadata(settings: Settings) -> ProjectMetadataSource:
    if settings.metadata_path is not None:
        return load_metadata(settings.metadata_path)
    if settings.demo:
        return demo_metadata()
    return EmptyMetadata()


def dataset_store(settings: Settings) -> DatasetStore:
    return DatasetStore(JsonCache(settings.cache_dir), settings.clock())


def with_demo_budget(settings: Settings) -> tuple[Settings, str | None]:
    if settings.demo and settings.budget_usd is None:
        return (
            replace(settings, budget_usd=DEMO_COMBINED_BUDGET),
            f"demo combined budget {DEMO_COMBINED_BUDGET:.2f} USD applied; pass --budget to override",
        )
    return settings, None
