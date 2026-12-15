"""Markdown, RSS and JSON output."""

from __future__ import annotations

import datetime as dt
import json
import re
from email.utils import format_datetime
from typing import Dict, List
from xml.sax.saxutils import escape

from .core import Work, to_dict

_NOT_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def _xml(text: str) -> str:
    """Escape for XML text and drop characters XML 1.0 does not allow at all."""
    return escape(_NOT_XML.sub("", text))


def _authors(work: Work, limit: int = 6) -> str:
    names = work.authors[:limit]
    return ", ".join(names) + (f" and {len(work.authors) - limit} more" if len(work.authors) > limit else "")


def _line(work: Work) -> str:
    parts = [f"[{work.title}]({work.link})"]
    meta = [work.date]
    if work.venue:
        meta.append(work.venue)
    if work.is_preprint:
        meta.append("preprint")
    parts.append(" · ".join(meta))
    if work.authors:
        parts.append(_authors(work))
    if work.pdf:
        parts.append(f"[PDF]({work.pdf})")
    elif work.open_access and work.open_access != work.link:
        parts.append(f"[free to read]({work.open_access})")
    return "- " + " — ".join(parts)


def markdown(works: List[Work], title: str) -> str:
    if not works:
        return f"# {title}\n\nNothing new.\n"
    grouped: Dict[str, List[Work]] = {}
    for work in works:
        grouped.setdefault(" & ".join(work.people), []).append(work)
    out = [f"# {title}", "", f"{len(works)} new work(s).", ""]
    for people in sorted(grouped):
        out += [f"## {people}", ""]
        out += [_line(w) for w in grouped[people]]
        out.append("")
    return "\n".join(out)


def rss(works: List[Work], title: str, link: str, now: dt.datetime) -> str:
    items = []
    for work in works:
        date = dt.datetime.combine(dt.date.fromisoformat(work.date), dt.time(), dt.timezone.utc) if work.date else now
        description = " · ".join(
            x for x in [", ".join(work.people), work.venue, _authors(work), f"PDF: {work.pdf}" if work.pdf else ""] if x
        )
        items.append(
            "    <item>\n"
            f"      <title>{_xml(work.title)}</title>\n"
            f"      <link>{_xml(work.link)}</link>\n"
            f'      <guid isPermaLink="false">{_xml(work.feed_id or work.id)}</guid>\n'
            f"      <pubDate>{format_datetime(date)}</pubDate>\n"
            f"      <description>{_xml(description)}</description>\n"
            "    </item>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0">\n  <channel>\n'
        f"    <title>{_xml(title)}</title>\n"
        f"    <link>{_xml(link)}</link>\n"
        f"    <description>{_xml(title)}</description>\n"
        f"    <lastBuildDate>{format_datetime(now)}</lastBuildDate>\n"
        + "\n".join(items)
        + ("\n" if items else "")
        + "  </channel>\n</rss>\n"
    )


def as_json(works: List[Work]) -> str:
    return json.dumps([to_dict(w) for w in works], ensure_ascii=False, indent=2) + "\n"
