"""Tests for the Collector using an in-memory fake source and DB."""
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from bsewatch.collector import Collector
from bsewatch.db import migrate
from bsewatch.models import Announcement
from bsewatch.repo import Repo


def make_ann(news_id: str, scrip: str = "506109") -> Announcement:
    return Announcement(
        news_id=news_id,
        scrip_code=scrip,
        company="Test Co",
        headline="Test headline",
        subject="Test subject",
        category="Company Update",
        news_dt="2026-01-01T00:00:00",
    )


@pytest.fixture()
def db_path(tmp_path: Path) -> Path:
    p = tmp_path / "test.db"
    migrate(p)
    return p


@pytest.fixture()
def repo(db_path: Path) -> Repo:
    r = Repo(db_path)
    r.ensure_user(1, "alice")
    r.add_watch(1, "506109", "GENESYS")
    return r


def test_seed_stores_baseline_without_notifications(repo: Repo, db_path: Path):
    source = MagicMock()
    source.fetch_recent.return_value = [make_ann("news1"), make_ann("news2")]

    collector = Collector(source, repo, lookback_days=3)
    count = collector.seed_scrip("506109")

    assert count == 2
    # Nothing should be in the notification queue — seed is silent.
    pending = repo.get_pending_notifications()
    assert pending == []


def test_poll_queues_new_disclosures(repo: Repo):
    source = MagicMock()
    source.fetch_recent.return_value = [make_ann("news1"), make_ann("news2")]

    collector = Collector(source, repo, lookback_days=3)
    new_count = collector.poll_once()

    assert new_count == 2
    pending = repo.get_pending_notifications()
    assert len(pending) == 2
    assert {p.announcement.news_id for p in pending} == {"news1", "news2"}


def test_poll_does_not_duplicate_seen_announcements(repo: Repo):
    source = MagicMock()
    source.fetch_recent.return_value = [make_ann("news1")]

    collector = Collector(source, repo, lookback_days=3)
    collector.poll_once()
    new_on_second = collector.poll_once()

    assert new_on_second == 0
    # Still only one notification enqueued.
    assert len(repo.get_pending_notifications()) == 1


def test_seed_then_poll_does_not_notify_seeded_items(repo: Repo):
    source = MagicMock()
    announcements = [make_ann("news1"), make_ann("news2")]
    source.fetch_recent.return_value = announcements

    collector = Collector(source, repo, lookback_days=3)
    collector.seed_scrip("506109")
    new_count = collector.poll_once()

    assert new_count == 0
    assert repo.get_pending_notifications() == []


def test_poll_skips_failing_scrip_and_continues(repo: Repo):
    repo.add_watch(1, "999999", "OTHER")

    source = MagicMock()

    def fetch_side_effect(scrip, _days):
        if scrip == "999999":
            raise RuntimeError("BSE outage")
        return [make_ann("news1", scrip)]

    source.fetch_recent.side_effect = fetch_side_effect

    collector = Collector(source, repo, lookback_days=3)
    new_count = collector.poll_once()

    # 506109 succeeded (1 new), 999999 failed but was skipped gracefully.
    assert new_count == 1


def test_second_subscriber_gets_notified(db_path: Path, repo: Repo):
    repo.ensure_user(2, "bob")
    repo.add_watch(2, "506109", "GENESYS")

    source = MagicMock()
    source.fetch_recent.return_value = [make_ann("news1")]

    collector = Collector(source, repo, lookback_days=3)
    collector.poll_once()

    pending = repo.get_pending_notifications()
    chat_ids = {p.chat_id for p in pending}
    assert chat_ids == {1, 2}
