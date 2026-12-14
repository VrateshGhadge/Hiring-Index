import re
from collections import defaultdict
from collections.abc import Iterable
from datetime import UTC, datetime
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from rapidfuzz.fuzz import token_set_ratio

from app.models.domain import JobPosting

from .salary import normalise_salary

TITLE_NOISE = {"sr", "senior", "jr", "junior", "lead", "principal", "staff", "associate"}
LEGAL_SUFFIXES = {
    "ltd",
    "limited",
    "pvt",
    "private",
    "inc",
    "incorporated",
    "llc",
    "gmbh",
    "corp",
    "corporation",
    "plc",
}
TRACKING_PARAMS = {"gclid", "fbclid", "ref", "source", "campaign"}


def canonical_url(url: str | None) -> str | None:
    if not url:
        return None
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return None
    if not parts.hostname or parts.scheme.lower() not in {"http", "https"}:
        return None
    query = sorted(
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if not key.casefold().startswith("utm_") and key.casefold() not in TRACKING_PARAMS
    )
    return urlunsplit(
        (
            "https",
            parts.netloc.lower().removeprefix("www."),
            parts.path.rstrip("/"),
            urlencode(query),
            "",
        )
    )


def _words(value: str | None) -> list[str]:
    return re.findall(r"[^\W_]+", (value or "").casefold())


def employer_key(company: str | None) -> str:
    words = _words(company)
    while words and words[-1] in LEGAL_SUFFIXES:
        words.pop()
    return " ".join(words)


def _identity(posting: JobPosting) -> tuple[str, str, str]:
    title_words = _words(posting.title)
    title = " ".join(word for word in title_words if word not in TITLE_NOISE)
    company = employer_key(posting.company)
    # Adzuna's display name leads with the locality, its area ends with the locality.
    location = posting.location_text or (posting.area[-1] if posting.area else "")
    city = " ".join(_words(location.split(",", 1)[0]))
    return title or " ".join(title_words), company, city


def _completeness(posting: JobPosting) -> tuple[bool, int, datetime]:
    created = posting.created_at or datetime.min.replace(tzinfo=UTC)
    if created.tzinfo is None:
        created = created.replace(tzinfo=UTC)
    return normalise_salary(posting) is not None, len(posting.description), created


def dedupe_postings(postings: Iterable[JobPosting]) -> tuple[list[JobPosting], int, dict[str, int]]:
    preferred = sorted(postings, key=_completeness, reverse=True)
    reasons = {"provider_id": 0, "canonical_url": 0, "normalised_key": 0, "fuzzy_title": 0}
    seen_ids: set[tuple[str, str]] = set()
    seen_urls: set[str] = set()
    distinct = []
    for posting in preferred:
        provider_id = (posting.source, posting.id)
        url = canonical_url(posting.url)
        if provider_id in seen_ids:
            reasons["provider_id"] += 1
        elif url and url in seen_urls:
            reasons["canonical_url"] += 1
        else:
            distinct.append(posting)
        seen_ids.add(provider_id)
        if url:
            seen_urls.add(url)

    seen_keys: set[tuple[str, str, str, str]] = set()
    groups: defaultdict[tuple[str, str, str], list[str]] = defaultdict(list)
    deduped = []
    for posting in distinct:
        title, company, city = _identity(posting)
        country = posting.country_code or ""
        if not (title and company and city):
            deduped.append((posting, None, title))
            continue
        key = (country, company, city, title)
        if key in seen_keys:
            reasons["normalised_key"] += 1
            continue
        seen_keys.add(key)
        deduped.append((posting, (country, company, city), title))

    kept = []
    for posting, group, title in deduped:
        if group is not None:
            if any(token_set_ratio(title, prior) >= 92 for prior in groups[group]):
                reasons["fuzzy_title"] += 1
                continue
            groups[group].append(title)
        kept.append(posting)
    return kept, sum(reasons.values()), reasons
