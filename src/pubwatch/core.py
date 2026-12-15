"""Configuration, work records, version merging and the watch state."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
from dataclasses import asdict, dataclass, field
from typing import Dict, Iterable, List, Optional, Tuple

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib

from .openalex import Client

_ORCID = re.compile(r"(\d{4}-\d{4}-\d{4}-\d{3}[\dX])$")
_OPENALEX_AUTHOR = re.compile(r"(?:^|/)(A\d+)$")
_PREPRINT_SOURCES = ("arxiv", "biorxiv", "medrxiv", "ssrn", "research square", "preprints.org", "chemrxiv", "techrxiv")


@dataclass
class Person:
    name: str
    openalex: List[str] = field(default_factory=list)
    orcid: Optional[str] = None

    def filter(self) -> str:
        if self.openalex:
            return "author.id:" + "|".join(self.openalex)
        if self.orcid:
            return f"author.orcid:{self.orcid}"
        raise ValueError(f"{self.name}: give an OpenAlex author id or an ORCID")


@dataclass
class Config:
    people: List[Person]
    lookback_days: int = 120
    api_key: Optional[str] = None
    mailto: Optional[str] = None
    title: str = "New publications"
    link: str = "https://openalex.org"


def _ids(value) -> List[str]:
    values = value if isinstance(value, list) else [value]
    out = []
    for v in values:
        match = _OPENALEX_AUTHOR.search(str(v).strip())
        if not match:
            raise ValueError(f"not an OpenAlex author id: {v!r} (expected something like A5086198262)")
        out.append(match.group(1))
    return out


def load_config(path: str) -> Config:
    with open(path, "rb") as f:
        data = tomllib.load(f)
    settings = data.get("settings", {})
    people = []
    for entry in data.get("person", []):
        if "name" not in entry:
            raise ValueError("every [[person]] needs a name")
        orcid = entry.get("orcid")
        if orcid:
            match = _ORCID.search(str(orcid).strip())
            if not match:
                raise ValueError(f"{entry['name']}: not an ORCID: {orcid!r}")
            orcid = match.group(1)
        person = Person(entry["name"], _ids(entry["openalex"]) if "openalex" in entry else [], orcid)
        person.filter()
        people.append(person)
    if not people:
        raise ValueError("the config lists no [[person]]")
    return Config(
        people=people,
        lookback_days=int(settings.get("lookback_days", 120)),
        api_key=settings.get("api_key"),
        mailto=settings.get("mailto"),
        title=settings.get("title", "New publications"),
        link=settings.get("link", "https://openalex.org"),
    )


@dataclass
class Work:
    id: str
    title: str
    date: str
    type: str
    venue: Optional[str]
    doi: Optional[str]
    pdf: Optional[str]
    open_access: Optional[str]  # free-to-read page when no direct PDF is known
    landing: Optional[str]
    authors: List[str]
    people: List[str]
    is_preprint: bool
    versions: List[str] = field(default_factory=list)  # other OpenAlex ids merged into this one
    # RSS guid: the earliest version's id, so a feed entry keeps its identity when a later version absorbs it
    feed_id: str = ""

    @property
    def link(self) -> str:
        return self.doi or self.landing or self.id


def parse_work(raw: dict, person: str) -> Work:
    primary = raw.get("primary_location") or {}
    source = primary.get("source") or {}
    venue = source.get("display_name")
    best = raw.get("best_oa_location") or {}
    oa = raw.get("open_access") or {}
    venue_low = (venue or "").lower()
    is_preprint = raw.get("type") == "preprint" or any(p in venue_low for p in _PREPRINT_SOURCES)
    return Work(
        id=raw["id"].rsplit("/", 1)[-1],
        title=" ".join((raw.get("display_name") or "(untitled)").split()),
        date=raw.get("publication_date") or "",
        type=raw.get("type") or "",
        venue=venue,
        doi=raw.get("doi"),
        pdf=best.get("pdf_url"),
        open_access=best.get("landing_page_url") or oa.get("oa_url"),
        landing=primary.get("landing_page_url"),
        authors=[
            (a.get("author") or {}).get("display_name", "")
            for a in raw.get("authorships", [])
            if (a.get("author") or {}).get("display_name")
        ],
        people=[person],
        is_preprint=is_preprint,
        feed_id=raw["id"].rsplit("/", 1)[-1],
    )


def title_key(title: str) -> str:
    return re.sub(r"[\W_]+", "", title.lower())[:120]


#: Titles shorter than this ("Editorial", "Correction") are too generic to identify a paper.
MIN_TITLE_KEY = 20


def same_paper(a: Work, b: Work) -> bool:
    """Same OpenAlex record, same DOI, or a preprint and another version under the same title."""
    if a.id == b.id:
        return True
    if a.doi and b.doi and a.doi.lower() == b.doi.lower():
        return True
    key = title_key(a.title)
    return len(key) >= MIN_TITLE_KEY and key == title_key(b.title) and (a.is_preprint or b.is_preprint)


def merge_versions(works: Iterable[Work]) -> List[Work]:
    """One record per paper: a published version absorbs its preprint and duplicates from other authors."""
    merged: List[Work] = []
    origins: List[Tuple[str, str]] = []  # (date, id) of the earliest version in each record
    for work in works:
        origin = (work.date or "9999", work.feed_id or work.id)
        index = next((i for i, kept in enumerate(merged) if same_paper(kept, work)), None)
        if index is None:
            merged.append(work)
            origins.append(origin)
            continue
        origins[index] = min(origins[index], origin)
        kept = merged[index]
        winner, loser = (work, kept) if kept.is_preprint and not work.is_preprint else (kept, work)
        winner.people = sorted(set(winner.people) | set(loser.people))
        if loser.id != winner.id:
            winner.versions = sorted(set(winner.versions) | {loser.id} | set(loser.versions))
        winner.pdf = winner.pdf or loser.pdf
        winner.open_access = winner.open_access or loser.open_access
        merged[index] = winner
    for work, (_, first) in zip(merged, origins):
        work.feed_id = first
    return sorted(merged, key=lambda w: (w.date, w.title), reverse=True)


def collect(config: Config, client: Optional[Client] = None, today: Optional[dt.date] = None) -> List[Work]:
    client = client or Client(api_key=config.api_key, mailto=config.mailto)
    since = ((today or dt.date.today()) - dt.timedelta(days=config.lookback_days)).isoformat()
    works = []
    for person in config.people:
        for raw in client.works(person.filter(), since):
            works.append(parse_work(raw, person.name))
    return merge_versions(works)


class State:
    """Remembers which works were already reported, so each run lists only what is new.

    Besides OpenAlex ids it keeps the normalised titles of reported papers, so the journal version
    of a preprint reported long ago (outside today's look-back window) is not shown again.
    """

    def __init__(self, path: Optional[str]):
        self.path = path
        self.seen: Dict[str, str] = {}
        self.titles: Dict[str, str] = {}
        if path and os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            self.seen = data.get("seen", {})
            self.titles = data.get("titles", {})

    def is_new(self, work: Work) -> bool:
        if any(i in self.seen for i in [work.id, *work.versions]):
            return False
        key = title_key(work.title)
        return not (len(key) >= MIN_TITLE_KEY and key in self.titles)

    def mark(self, works: Iterable[Work], today: Optional[dt.date] = None) -> None:
        stamp = (today or dt.date.today()).isoformat()
        for work in works:
            for i in [work.id, *work.versions]:
                self.seen.setdefault(i, stamp)
            key = title_key(work.title)
            if len(key) >= MIN_TITLE_KEY:
                self.titles.setdefault(key, stamp)

    def save(self) -> None:
        if not self.path:
            return
        tmp = f"{self.path}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(
                {"seen": dict(sorted(self.seen.items())), "titles": dict(sorted(self.titles.items()))}, f, indent=1
            )
        os.replace(tmp, self.path)


def to_dict(work: Work) -> dict:
    data = asdict(work)
    data["link"] = work.link
    return data
