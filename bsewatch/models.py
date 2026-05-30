"""Domain model for a disclosure, plus a defensive parser for BSE rows.

The BSE announcements endpoint returns a list of dicts (the "Table" array).
Field names are ALL CAPS and occasionally vary, so the parser uses .get() with
fallbacks everywhere and never assumes a key exists. A malformed row yields a
best-effort Announcement rather than crashing the collector.
"""
from __future__ import annotations

import hashlib
import html
import json
import re
from dataclasses import dataclass, field
from typing import Any

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")

# Recent attachments live here; historical ones move to AttachHis. We link to
# AttachLive because for fresh disclosures (the only kind we alert on) it is
# correct, and an occasional stale link on old history is harmless.
_ATTACH_BASE = "https://www.bseindia.com/xml-data/corpfiling/AttachLive/"


def _clean(value: Any) -> str:
    if value is None:
        return ""
    text = _TAG_RE.sub(" ", str(value))
    text = html.unescape(text)
    return _WS_RE.sub(" ", text).strip()


def _first(raw: dict, *keys: str) -> str:
    for key in keys:
        if key in raw and raw[key] not in (None, ""):
            return str(raw[key])
    return ""


@dataclass
class Announcement:
    news_id: str
    scrip_code: str
    company: str = ""
    headline: str = ""
    subject: str = ""
    category: str = ""
    subcategory: str = ""
    detail: str = ""
    pdf_url: str = ""
    news_dt: str = ""
    raw: dict = field(default_factory=dict)

    @property
    def raw_json(self) -> str:
        try:
            return json.dumps(self.raw, ensure_ascii=False, default=str)
        except Exception:
            return "{}"


def parse_announcement(raw: dict, fallback_scrip: str = "") -> Announcement:
    scrip = _first(raw, "SCRIP_CD", "Scrip_Cd", "scrip_cd") or fallback_scrip
    headline = _clean(_first(raw, "HEADLINE", "NEWSSUB", "News_subject"))
    subject = _clean(_first(raw, "NEWSSUB", "HEADLINE"))
    news_dt = _first(raw, "NEWS_DT", "DT_TM", "News_submission_dt", "DissemDT")
    attachment = _first(raw, "ATTACHMENTNAME", "ATTACHMENT")

    news_id = _first(raw, "NEWSID", "NewsID", "News_Id")
    if not news_id:
        # Stable synthetic id so dedup still works if BSE omits NEWSID.
        basis = f"{scrip}|{headline}|{news_dt}".encode("utf-8", "ignore")
        news_id = "syn_" + hashlib.sha1(basis).hexdigest()[:20]

    return Announcement(
        news_id=str(news_id),
        scrip_code=str(scrip),
        company=_clean(_first(raw, "SLONGNAME", "Sname", "Company")),
        headline=headline,
        subject=subject,
        category=_clean(_first(raw, "CATEGORYNAME", "Category")),
        subcategory=_clean(_first(raw, "SUBCATNAME", "SubCategory")),
        detail=_clean(_first(raw, "MORE", "NEWSBODY")),
        pdf_url=(_ATTACH_BASE + attachment) if attachment else "",
        news_dt=news_dt,
        raw=raw,
    )
