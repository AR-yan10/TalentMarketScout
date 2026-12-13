from threading import Lock
from time import monotonic
from typing import Any
from datetime import datetime, timezone

import httpx

from app.config import ADZUNA_APP_ID, ADZUNA_APP_KEY

_FEED_URLS = {
    "de": "https://www.arbeitnow.com/api/job-board-api",
    "gb": "https://www.arbeitnow.co.uk/api/job-board-api",
}
_FEED_CACHE_TTL_SECONDS = 3600
_feed_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}
_feed_cache_lock = Lock()


def _normalize_adzuna_job(job: dict[str, Any]) -> dict[str, Any]:
    location = job.get("location")
    company = job.get("company")
    return {
        **job,
        "company": company if isinstance(company, dict) else {},
        "location": location if isinstance(location, dict) else {},
        "salary_period": job.get("salary_period"),
        "source": "Adzuna",
    }


def _search_adzuna(
    role: str,
    location: str,
    country: str,
    page: int,
    results_per_page: int,
    posted_within_days: int | None,
) -> list[dict[str, Any]]:
    if not ADZUNA_APP_ID or not ADZUNA_APP_KEY:
        raise RuntimeError("Adzuna requires both ADZUNA_APP_ID and ADZUNA_APP_KEY.")
    params: dict[str, Any] = {
        "app_id": ADZUNA_APP_ID,
        "app_key": ADZUNA_APP_KEY,
        "what": role,
        "where": location,
        "results_per_page": results_per_page,
        "sort_by": "date",
        "content-type": "application/json",
    }
    if posted_within_days is not None:
        params["max_days_old"] = posted_within_days
    response = httpx.get(
        f"https://api.adzuna.com/v1/api/jobs/{country}/search/{page}",
        params=params,
        timeout=httpx.Timeout(20, connect=5),
    )
    response.raise_for_status()
    payload = response.json()
    results = payload.get("results") if isinstance(payload, dict) else None
    if not isinstance(results, list):
        raise ValueError("Adzuna returned an unexpected job-results format.")
    return [
        _normalize_adzuna_job(job)
        for job in results
        if isinstance(job, dict)
    ]


def _load_public_feed(country: str) -> list[dict[str, Any]]:
    url = _FEED_URLS["gb"] if country == "gb" else _FEED_URLS["de"]
    with _feed_cache_lock:
        cached = _feed_cache.get(url)
        if cached and monotonic() - cached[0] < _FEED_CACHE_TTL_SECONDS:
            return cached[1]

    response = httpx.get(url, timeout=httpx.Timeout(15, connect=5))
    response.raise_for_status()
    payload = response.json()
    jobs = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(jobs, list):
        raise ValueError("Arbeitnow returned an unexpected job-feed format.")
    normalized_jobs = [job for job in jobs if isinstance(job, dict)]
    with _feed_cache_lock:
        _feed_cache[url] = (monotonic(), normalized_jobs)
    return normalized_jobs


def _matches_role(job: dict[str, Any], terms: list[str]) -> bool:
    title = job.get("title")
    tags = job.get("tags")
    if isinstance(title, str) and all(term in title.casefold() for term in terms):
        return True
    return isinstance(tags, list) and any(
        isinstance(tag, str) and all(term in tag.casefold() for term in terms)
        for tag in tags
    )


def _matches_location(job: dict[str, Any], location: str) -> bool:
    requested = location.casefold().strip()
    job_location = job.get("location")
    job_location = job_location.casefold() if isinstance(job_location, str) else ""
    remote = job.get("remote") is True
    if requested in {"remote", "work from home", "wfh"}:
        return remote or "remote" in job_location
    return not requested or requested in job_location


def _normalize_public_job(job: dict[str, Any]) -> dict[str, Any]:
    title = job.get("title")
    company = job.get("company_name")
    location = job.get("location")
    url = job.get("url")
    if not all(isinstance(value, str) for value in (title, company, url)):
        return {}
    return {
        "id": job.get("slug", url),
        "title": title,
        "company": {"display_name": company},
        "location": {"display_name": location if isinstance(location, str) else ""},
        "redirect_url": url,
        "salary_min": None,
        "salary_max": None,
        "salary_period": None,
        "created": job.get("created_at"),
        "description": job.get("description", ""),
        "tags": job.get("tags", []),
        "remote": job.get("remote") is True,
        "source": "Arbeitnow",
    }


def _matches_workplace(posting: dict[str, Any], workplace: str) -> bool:
    if workplace == "any":
        return True
    text = " ".join(
        str(posting.get(key, ""))
        for key in ("title", "description", "tags")
    ).casefold()
    remote = posting.get("remote") is True or "remote" in text
    hybrid = "hybrid" in text
    if workplace == "remote":
        return remote
    if workplace == "hybrid":
        return hybrid
    if workplace == "onsite":
        return not remote and not hybrid
    return True


def search_jobs_data(
    role: str,
    location: str,
    country: str = "us",
    page: int = 1,
    results_per_page: int = 50,
    posted_within_days: int | None = 60,
    workplace: str = "any",
) -> list[dict[str, Any]]:
    if ADZUNA_APP_ID and ADZUNA_APP_KEY:
        postings = _search_adzuna(
            role, location, country, page, results_per_page, posted_within_days
        )
    else:
        feed_country = "gb" if country == "gb" else "de"
        terms = [term for term in role.casefold().split() if term]
        postings = [
            normalized
            for job in _load_public_feed(feed_country)
            if _matches_role(job, terms) and _matches_location(job, location)
            if (normalized := _normalize_public_job(job))
        ]
    if posted_within_days is None:
        recent_postings = postings
    else:
        cutoff = datetime.now(timezone.utc).timestamp() - posted_within_days * 86400
        recent_postings = [
            posting
            for posting in postings
            if not isinstance(posting.get("created"), str)
            or _timestamp(posting["created"]) is None
            or _timestamp(posting["created"]) >= cutoff
        ]
    return [
        posting
        for posting in recent_postings
        if _matches_workplace(posting, workplace)
    ]


def _timestamp(value: str) -> float | None:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.timestamp()
    except ValueError:
        return None


def deduplicate_postings(
    postings: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    unique: list[dict[str, Any]] = []
    seen: set[str] = set()
    for posting in postings:
        job_id = posting.get("id")
        url = posting.get("redirect_url")
        company = posting.get("company")
        company_name = company.get("display_name", "") if isinstance(company, dict) else ""
        key = str(job_id or url or "|".join(
            (
                str(posting.get("title", "")).casefold(),
                str(company_name).casefold(),
                str(posting.get("location", {})),
            )
        ))
        if key in seen:
            continue
        seen.add(key)
        unique.append(posting)
    return unique
