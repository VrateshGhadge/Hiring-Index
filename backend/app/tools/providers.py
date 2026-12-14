from contextvars import ContextVar
from dataclasses import dataclass
from typing import Protocol

from app.models.domain import JobPosting, SearchQuery

provider_run_id: ContextVar[str] = ContextVar("provider_run_id", default="standalone")


@dataclass(frozen=True)
class ProviderPage:
    postings: list[JobPosting]
    total_count: int
    page: int
    has_more: bool
    warnings: list[str]


class JobsProvider(Protocol):
    async def search(self, query: SearchQuery) -> ProviderPage: ...


class ProviderRouter:
    """Expose the primary provider through the same interface used by the search tool."""

    def __init__(self, primary: JobsProvider) -> None:
        self.primary = primary

    async def search(self, query: SearchQuery) -> ProviderPage:
        return await self.primary.search(query)
