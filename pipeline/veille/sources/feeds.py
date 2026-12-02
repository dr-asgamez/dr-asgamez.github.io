"""Flux RSS/Atom des institutions et sociétés savantes."""
from __future__ import annotations

import calendar
from datetime import date, datetime, timezone
from typing import Any

import feedparser

from ..http import HttpClient
from ..textutil import strip_tags


class FeedError(Exception):
    pass


def _entry_date(entry: Any) -> str | None:
    for key in ("published_parsed", "updated_parsed"):
        st = entry.get(key)
        if st:
            return datetime.fromtimestamp(calendar.timegm(st), tz=timezone.utc).date().isoformat()
    return None


def parse_feed(content: bytes) -> list[dict[str, Any]]:
    parsed = feedparser.parse(content)
    if parsed.bozo and not parsed.entries:
        raise FeedError(f"Flux illisible : {parsed.get('bozo_exception')}")
    out = []
    for e in parsed.entries:
        link = e.get("link")
        title = strip_tags(e.get("title"))
        if not link or not title:
            continue
        out.append({
            "title": title,
            "url": link.strip(),
            "pub_date": _entry_date(e),
            "summary_text": strip_tags(e.get("summary") or e.get("description") or "")[:2000] or None,
        })
    return out


def fetch_feed(http: HttpClient, url: str, since: date) -> list[dict[str, Any]]:
    resp = http.get(url)
    if resp.status_code != 200:
        raise FeedError(f"HTTP {resp.status_code}")
    entries = parse_feed(resp.content)
    # Items sans date : conservés (la date de publication sera affichée « non précisée »).
    return [e for e in entries if not e["pub_date"] or e["pub_date"] >= since.isoformat()]
