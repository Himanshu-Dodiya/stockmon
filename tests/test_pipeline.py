"""End-to-end pipeline test: collector -> storage -> dedup -> delivery.

Uses a fake disclosure source and a fake Telegram bot so the whole production
path is exercised with no network, no token and no market event. This is the
automated mirror of `python -m bsewatch.devtools`.
"""
import asyncio
from pathlib import Path

import pytest

from bsewatch.collector import Collector
from bsewatch.db import migrate
from bsewatch.models import Announcement
from bsewatch.notifier import flush_pending
from bsewatch.repo import Repo


class FakeSource:
    """Stand-in DisclosureSource whose output the test controls."""

    name = "FAKE"

    def __init__(self):
        self.rows: list[Announcement] = []

    def resolve_scrip_code(self, symbol: str) -> str:
        return symbol

    def fetch_recent(self, scrip_code: str, lookback_days: int) -> list[Announcement]:
        return [a for a in self.rows if a.scrip_code == scrip_code]


class FakeBot:
    """Records every send_message call instead of hitting Telegram."""

    def __init__(self):
        self.sent: list[dict] = []

    async def send_message(self, chat_id, text, **kwargs):
        self.sent.append({"chat_id": chat_id, "text": text})


def make_ann(news_id: str, scrip: str = "506109", **kw) -> Announcement:
    base = dict(
        news_id=news_id, scrip_code=scrip, company="Genesys Intl",
        subject="Outcome of Board Meeting", headline="Audited results FY26",
        category="Board Meeting", subcategory="Outcome of Board Meeting",
        news_dt="2026-05-30T18:42:00",
    )
    base.update(kw)
    return Announcement(**base)


@pytest.fixture()
def repo(tmp_path: Path) -> Repo:
    db = tmp_path / "test.db"
    migrate(db)
    r = Repo(db)
    r.ensure_user(1, "alice")
    r.add_watch(1, "506109", "GENESYS")
    return r


def test_full_pipeline_delivers_new_disclosure(repo):
    source = FakeSource()
    source.rows = [make_ann("news1")]
    collector = Collector(source, repo, lookback_days=3)
    bot = FakeBot()

    # collector + storage + enqueue
    new = collector.poll_once()
    assert new == 1

    # delivery (notifier) — exercises the real format_announcement
    sent = asyncio.run(flush_pending(bot, repo))
    assert sent == 1
    assert bot.sent[0]["chat_id"] == 1
    assert "<b>Update Type:</b> Board Meeting › Outcome of Board Meeting" in bot.sent[0]["text"]
    assert "<b>Source:</b> BSE" in bot.sent[0]["text"]


def test_pipeline_does_not_redeliver_after_send(repo):
    source = FakeSource()
    source.rows = [make_ann("news1")]
    collector = Collector(source, repo, lookback_days=3)
    bot = FakeBot()

    collector.poll_once()
    asyncio.run(flush_pending(bot, repo))
    # Poll again (same row) + flush again: nothing new should be sent.
    collector.poll_once()
    sent_second = asyncio.run(flush_pending(bot, repo))
    assert sent_second == 0
    assert len(bot.sent) == 1


def test_pipeline_seed_then_poll_sends_nothing(repo):
    source = FakeSource()
    source.rows = [make_ann("news1"), make_ann("news2")]
    collector = Collector(source, repo, lookback_days=3)
    bot = FakeBot()

    collector.seed_scrip("506109")     # baseline silently
    collector.poll_once()              # all already known
    sent = asyncio.run(flush_pending(bot, repo))
    assert sent == 0
    assert bot.sent == []
