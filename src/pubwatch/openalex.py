"""A small OpenAlex client: polite rate limiting, retries, cursor paging. Standard library only."""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable, Dict, Iterator, List, Optional

API = "https://api.openalex.org"
WORK_FIELDS = (
    "id,doi,display_name,publication_date,type,primary_location,best_oa_location,"
    "open_access,authorships,ids,cited_by_count"
)

Fetch = Callable[[str], dict]


class OpenAlexError(RuntimeError):
    pass


class Client:
    """Requests are spaced at least ``interval`` seconds apart (OpenAlex allows 10 per second)."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        mailto: Optional[str] = None,
        interval: float = 0.12,
        retries: int = 4,
        fetch: Optional[Fetch] = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.api_key = api_key or os.environ.get("OPENALEX_API_KEY")
        self.mailto = mailto
        self.interval = interval
        self.retries = retries
        self._fetch = fetch or self._http
        self._sleep = sleep
        self._last = 0.0

    def _http(self, url: str) -> dict:
        request = urllib.request.Request(url, headers={"User-Agent": "pubwatch (+https://github.com/2004lryan/pubwatch)"})
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)

    def get(self, path: str, params: Dict[str, str]) -> dict:
        params = dict(params)
        if self.api_key:
            params["api_key"] = self.api_key
        if self.mailto:
            params["mailto"] = self.mailto
        url = f"{API}{path}?{urllib.parse.urlencode(params)}"
        delay = 1.0
        for attempt in range(self.retries + 1):
            wait = self.interval - (time.monotonic() - self._last)
            if wait > 0:
                self._sleep(wait)
            self._last = time.monotonic()
            try:
                return self._fetch(url)
            except urllib.error.HTTPError as exc:
                if exc.code in (429, 500, 502, 503, 504) and attempt < self.retries:
                    retry_after = exc.headers.get("Retry-After") if exc.headers else None
                    self._sleep(float(retry_after) if retry_after and retry_after.isdigit() else delay)
                    delay *= 2
                    continue
                raise OpenAlexError(f"OpenAlex returned HTTP {exc.code} for {path}") from exc
            except (urllib.error.URLError, TimeoutError) as exc:
                if attempt < self.retries:
                    self._sleep(delay)
                    delay *= 2
                    continue
                raise OpenAlexError(f"cannot reach OpenAlex: {exc}") from exc
        raise OpenAlexError("unreachable")  # pragma: no cover

    def works(self, author_filter: str, since: str, limit: int = 200) -> Iterator[dict]:
        """Works matching ``author_filter`` (e.g. ``author.id:A1|A2``) published on or after ``since``."""
        cursor = "*"
        seen = 0
        while cursor and seen < limit:
            page = self.get(
                "/works",
                {
                    "filter": f"{author_filter},from_publication_date:{since}",
                    "sort": "publication_date:desc",
                    "per_page": "100",
                    "cursor": cursor,
                    "select": WORK_FIELDS,
                },
            )
            results: List[dict] = page.get("results", [])
            for work in results:
                yield work
                seen += 1
                if seen >= limit:
                    return
            cursor = (page.get("meta") or {}).get("next_cursor") if results else None

    def search_authors(self, name: str, limit: int = 8) -> List[dict]:
        page = self.get(
            "/authors",
            {
                "search": name,
                "per_page": str(limit),
                "select": "id,display_name,orcid,works_count,cited_by_count,last_known_institutions,topics",
            },
        )
        return page.get("results", [])
