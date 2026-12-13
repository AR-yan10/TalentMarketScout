from threading import Lock
from time import monotonic
from typing import Any

import httpx

_FEED_URLS = {
    "de": "https://www.arbeitnow.com/api/job-board-api",
    "gb": "https://www.arbeitnow.co.uk/api/job-board-api",
}
_FEED_CACHE_TTL_SECONDS = 3600
_feed_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}
_feed_cache_lock = Lock()


def _load_feed(country: str) -> list[dict[str, Any]]:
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
    if not requested:
        return True

    job_location = job.get("location")
    job_location = job_location.casefold() if isinstance(job_location, str) else ""
    remote = job.get("remote") is True
    if requested in {"remote", "work from home", "wfh"}:
        return remote or "remote" in job_location
    return requested in job_location


def search_public_jobs(
    role: str,
    location: str,
    country: str,
) -> list[dict[str, Any]]:
    terms = [term for term in role.casefold().split() if term]
    feed = _load_feed(country)
    matching_jobs: list[dict[str, Any]] = []

    for job in feed:
        if not _matches_role(job, terms) or not _matches_location(job, location):
            continue

        title = job.get("title")
        company = job.get("company_name")
        job_location = job.get("location")
        url = job.get("url")
        if not all(isinstance(value, str) for value in (title, company, url)):
            continue

        matching_jobs.append(
            {
                "title": title,
                "company": {"display_name": company},
                "location": {
                    "display_name": job_location if isinstance(job_location, str) else ""
                },
                "redirect_url": url,
                "salary_min": None,
                "salary_max": None,
                "source": "Arbeitnow",
                "remote": job.get("remote") is True,
            }
        )
    return matching_jobs
