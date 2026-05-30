"""BSE data source.

This wraps the maintained ``bse`` PyPI package (an unofficial client for
api.bseindia.com) behind our own small interface. Two reasons:

1. BSE's endpoints, headers and cookie handling are the single most fragile part
   of this whole system. Leaning on a maintained library means we are not
   re-implementing brittle anti-bot handling ourselves.
2. Our application code depends only on ``DisclosureSource`` below, not on the
   library. When we add NSE later (or if ``bse`` ever breaks and we hand-roll
   the HTTP calls), we implement the same two methods and swap it in — nothing
   else in the codebase changes.

The library is synchronous (it uses requests). Callers must invoke this from a
worker thread (asyncio.to_thread), never directly on the event loop.
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Protocol

from .models import Announcement, parse_announcement

logger = logging.getLogger(__name__)

# Safety cap: a single scrip over a few days will never span many pages, but we
# never want an unexpected response to loop forever.
_MAX_PAGES = 10


class ResolutionError(Exception):
    """Raised when a symbol cannot be resolved to a BSE scrip code."""


class DisclosureSource(Protocol):
    """The contract every exchange collector (BSE now, NSE later) must satisfy."""

    name: str

    def resolve_scrip_code(self, symbol: str) -> str: ...

    def fetch_recent(self, scrip_code: str, lookback_days: int) -> list[Announcement]: ...


class BseClient:
    name = "BSE"

    def __init__(self, download_folder: Path) -> None:
        self._download_folder = str(download_folder)
        self._lock = threading.Lock()
        self._bse = None  # lazy; the bse package is only imported when needed

    def _client(self):
        # Imported lazily so the rest of the app (and tests) load without the
        # optional dependency present.
        if self._bse is None:
            from bse import BSE  # type: ignore

            self._bse = BSE(download_folder=self._download_folder)
            logger.info("Initialised BSE client (scrip master cached in %s)", self._download_folder)
        return self._bse

    def resolve_scrip_code(self, symbol: str) -> str:
        symbol = symbol.strip()
        if not symbol:
            raise ResolutionError("Empty symbol")
        # Allow passing a numeric BSE scrip code directly.
        if symbol.isdigit():
            return symbol
        with self._lock:
            try:
                code = self._client().getScripCode(symbol)
            except Exception as exc:  # library raises various errors
                raise ResolutionError(
                    f"Could not resolve '{symbol}'. Try the numeric BSE scrip code."
                ) from exc
        if not code:
            raise ResolutionError(
                f"No BSE scrip found for '{symbol}'. Try the numeric BSE scrip code."
            )
        return str(code)

    def fetch_recent(self, scrip_code: str, lookback_days: int) -> list[Announcement]:
        to_date = datetime.now()
        from_date = to_date - timedelta(days=max(1, lookback_days))
        rows: list[dict] = []
        with self._lock:
            client = self._client()
            page = 1
            while page <= _MAX_PAGES:
                data = client.announcements(
                    page_no=page,
                    from_date=from_date,
                    to_date=to_date,
                    scripcode=str(scrip_code),
                )
                table = (data or {}).get("Table") or []
                if not table:
                    break
                rows.extend(table)
                # ROWCNT in Table1 tells us the total; stop once we have them all.
                meta = (data or {}).get("Table1") or []
                total = 0
                if meta and isinstance(meta, list):
                    try:
                        total = int(meta[0].get("ROWCNT", 0))
                    except (ValueError, AttributeError, TypeError):
                        total = 0
                if total and len(rows) >= total:
                    break
                page += 1

        announcements = []
        for row in rows:
            try:
                announcements.append(parse_announcement(row, fallback_scrip=str(scrip_code)))
            except Exception:
                logger.exception("Skipping a malformed BSE row for scrip %s", scrip_code)
        return announcements
