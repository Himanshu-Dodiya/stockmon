"""Update-type labelling and summary generation for disclosures.

Kept in its own module so the *summary strategy* is explicit, testable, and
swappable. Today the summary is **extractive / pass-through**: it is assembled
from the text fields BSE already returns in the announcements JSON
(NEWSSUB / HEADLINE / MORE). It is NOT AI-generated and NOT a financial
breakdown — that level of detail lives inside the PDF attachment, not the API
metadata. See ``build_summary`` for where a richer summarizer would plug in.
"""
from __future__ import annotations

from datetime import datetime

from .models import Announcement

# Subcategories that carry no information beyond the category itself.
_NOISE_SUBCATS = {"", "general", "-"}

_DT_FORMATS = (
    "%Y-%m-%dT%H:%M:%S.%f",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M:%S.%f",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M",
    "%Y-%m-%d",
)


def derive_update_type(ann: Announcement) -> str:
    """Human-readable disclosure type from BSE's category / subcategory.

    Prefers the more specific subcategory, prefixed by the category, e.g.
    ``Board Meeting › Outcome of Board Meeting``. Falls back gracefully.
    """
    cat = (ann.category or "").strip()
    sub = (ann.subcategory or "").strip()
    if sub and sub.lower() not in _NOISE_SUBCATS and sub.lower() != cat.lower():
        return f"{cat} › {sub}" if cat else sub
    return cat or sub or "Disclosure"


def build_summary(ann: Announcement, max_len: int = 700) -> str:
    """Best-available summary, assembled from the disclosure's text fields.

    Strategy (extractive, deterministic, zero-cost):
      1. Collect subject (NEWSSUB), headline (HEADLINE) and detail (MORE).
      2. Drop blanks and any field that is a substring/duplicate of another.
      3. Join the survivors; truncate to ``max_len``.

    NOTE: To produce a rich financial summary like
    "Revenue 52.6 Cr vs 84.9 Cr, down 38%…", a future implementation would
    download the PDF (``ann.pdf_url``), extract its text, and run an
    extractive or LLM summarizer here. That is intentionally NOT done yet —
    it adds cost, latency and a failure mode. This function is the single
    seam where that upgrade would land.
    """
    parts: list[str] = []
    for text in (ann.subject, ann.headline, ann.detail):
        t = (text or "").strip()
        if not t:
            continue
        low = t.lower()
        # Skip if already represented (exact dup or substring of an existing part).
        if any(low == p.lower() or low in p.lower() for p in parts):
            continue
        # Drop earlier parts that are now substrings of this longer one.
        parts = [p for p in parts if p.lower() not in low]
        parts.append(t)

    if not parts:
        return "No summary text was provided in the disclosure metadata."

    summary = " — ".join(parts)
    if len(summary) > max_len:
        summary = summary[:max_len].rstrip() + "…"
    return summary


def format_published(news_dt: str) -> str:
    """Normalise BSE's timestamp to ``YYYY-MM-DD HH:MM``; pass through if unparseable."""
    raw = (news_dt or "").strip()
    if not raw:
        return ""
    for fmt in _DT_FORMATS:
        try:
            return datetime.strptime(raw, fmt).strftime("%Y-%m-%d %H:%M")
        except ValueError:
            continue
    return raw
