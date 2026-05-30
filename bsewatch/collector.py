"""The collector: turn raw exchange data into deduplicated stored disclosures
and queued notifications.

Two entry points, both synchronous (call from a worker thread):

* ``seed_scrip``  — run once when a stock is first added to anyone's watchlist.
  It records the *current* disclosures as the baseline WITHOUT queuing any
  notifications, so adding a stock never floods you with its back-history.

* ``poll_once``   — the scheduled job. For every watched scrip it fetches recent
  disclosures; anything genuinely new (not already in the announcements table)
  gets stored once and queued for every subscriber of that scrip.

Because "new" is decided by whether the row was inserted (news_id is the primary
key), duplicate notifications are impossible and the system recovers cleanly
after a restart: already-seen disclosures are already in the table.
"""
from __future__ import annotations

import logging
import random
import time

from .bse_client import DisclosureSource
from .repo import Repo

logger = logging.getLogger(__name__)


class Collector:
    def __init__(
        self,
        source: DisclosureSource,
        repo: Repo,
        lookback_days: int,
        jitter_seconds: float = 0,
    ) -> None:
        self.source = source
        self.repo = repo
        self.lookback_days = lookback_days
        self._jitter = jitter_seconds

    def seed_scrip(self, scrip_code: str) -> int:
        """Record current disclosures as baseline; queue nothing. Returns count."""
        try:
            announcements = self.source.fetch_recent(scrip_code, self.lookback_days)
        except Exception:
            logger.exception("Seed fetch failed for scrip %s", scrip_code)
            return 0
        count = 0
        for ann in announcements:
            if self.repo.upsert_announcement(ann):
                count += 1
        logger.info("Seeded scrip %s (%d disclosures baselined)", scrip_code, count)
        return count

    def poll_once(self) -> int:
        """Poll every watched scrip. Returns number of new disclosures queued."""
        scrips = self.repo.distinct_watched_scrips()
        if not scrips:
            return 0

        new_total = 0
        for i, scrip in enumerate(scrips):
            if i > 0 and self._jitter > 0:
                time.sleep(random.uniform(0, self._jitter))
            try:
                announcements = self.source.fetch_recent(scrip, self.lookback_days)
            except Exception:
                # One scrip failing (timeout, rate-limit, garbage) must never
                # stop the rest. Log and move on; next tick retries.
                logger.exception("Fetch failed for scrip %s — skipping this tick", scrip)
                continue

            for ann in announcements:
                was_new = self.repo.upsert_announcement(ann)
                if not was_new:
                    continue
                new_total += 1
                for chat_id in self.repo.subscribers_of(scrip):
                    self.repo.enqueue_notification(chat_id, ann.news_id)

        if new_total:
            logger.info("Poll complete: %d new disclosure(s) queued.", new_total)
        return new_total
