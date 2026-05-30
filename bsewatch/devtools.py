"""Developer/testing utilities for exercising the pipeline without a market event.

Run as a module from the project root (same env as the app, so it reads the same
.env / DB):

    # 1. Inject a fully synthetic disclosure for a watched scrip and deliver it now:
    python -m bsewatch.devtools inject --scrip 506109 \
        --type "Board Meeting" --subcat "Outcome of Board Meeting" \
        --summary "Q4 FY26 results: revenue up 12%, PAT up 30%." --send

    # 2. Replay a REAL historical BSE announcement (re-id'd so it counts as new):
    python -m bsewatch.devtools replay --scrip 506109 --send

    # 3. Inject but DON'T send — let the running app's next poll tick deliver it:
    python -m bsewatch.devtools inject --scrip 506109 --type "Dividend"

What each path validates:
    parser   -> replay runs real BSE rows through parse_announcement
    collector-> inject/replay use the same upsert + enqueue path as poll_once
    storage  -> the announcement is written to the announcements table
    dedup    -> re-running the same news_id does NOT re-enqueue (proven below)
    delivery -> --send builds a real Bot from BOT_TOKEN and runs flush_pending
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import uuid
from datetime import datetime

from .bse_client import BseClient
from .config import load_settings
from .db import migrate
from .models import Announcement, parse_announcement
from .notifier import flush_pending
from .repo import Repo

logger = logging.getLogger(__name__)


def _enqueue_for_subscribers(repo: Repo, ann: Announcement) -> tuple[bool, list[int]]:
    """Store the announcement and enqueue it for every subscriber of its scrip.

    Returns (was_new, chat_ids_enqueued). Mirrors Collector.poll_once exactly,
    so it exercises the real storage + dedup + enqueue path.
    """
    was_new = repo.upsert_announcement(ann)
    subs = repo.subscribers_of(ann.scrip_code)
    if was_new:
        for chat_id in subs:
            repo.enqueue_notification(chat_id, ann.news_id)
    return was_new, subs


def _make_synthetic(args) -> Announcement:
    news_id = args.news_id or f"test_{uuid.uuid4().hex[:16]}"
    return Announcement(
        news_id=news_id,
        scrip_code=str(args.scrip),
        company=args.company or f"Test Co (scrip {args.scrip})",
        headline=args.headline or "",
        subject=args.summary or args.type or "Test disclosure",
        category=args.type or "Company Update",
        subcategory=args.subcat or "",
        detail=args.summary or "",
        news_dt=args.dt or datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        pdf_url=args.pdf or "",
    )


def _fetch_real_row(settings, scrip: str, lookback: int) -> Announcement:
    """Pull the most recent real BSE disclosure for a scrip and re-id it."""
    client = BseClient(settings.data_dir)
    anns = client.fetch_recent(scrip, lookback)
    if not anns:
        raise SystemExit(f"No recent BSE disclosures found for scrip {scrip} "
                         f"in the last {lookback} days — try a more active scrip.")
    real = anns[0]
    # Re-id so the pipeline treats this real row as a brand-new discovery.
    return Announcement(
        news_id=f"replay_{uuid.uuid4().hex[:16]}",
        scrip_code=real.scrip_code,
        company=real.company,
        headline=real.headline,
        subject=real.subject,
        category=real.category,
        subcategory=real.subcategory,
        detail=real.detail,
        news_dt=real.news_dt,
        pdf_url=real.pdf_url,
    )


async def _deliver(settings, repo: Repo) -> int:
    from telegram import Bot

    bot = Bot(settings.bot_token)
    async with bot:
        return await flush_pending(bot, repo)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="bsewatch.devtools")
    sub = parser.add_subparsers(dest="cmd", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--scrip", required=True, help="BSE scrip code (e.g. 506109)")
    common.add_argument("--send", action="store_true",
                        help="Deliver immediately via Telegram (needs BOT_TOKEN)")

    p_inject = sub.add_parser("inject", parents=[common],
                              help="Inject a synthetic disclosure")
    p_inject.add_argument("--type", help="Category / update type", default="Company Update")
    p_inject.add_argument("--subcat", help="Subcategory", default="")
    p_inject.add_argument("--summary", help="Summary text", default="")
    p_inject.add_argument("--headline", help="Headline text", default="")
    p_inject.add_argument("--company", help="Company name", default="")
    p_inject.add_argument("--pdf", help="PDF url", default="")
    p_inject.add_argument("--dt", help="Published datetime (ISO)", default="")
    p_inject.add_argument("--news-id", dest="news_id",
                          help="Force a specific news_id (to test dedup)", default="")

    p_replay = sub.add_parser("replay", parents=[common],
                              help="Replay a real recent BSE disclosure, re-id'd as new")
    p_replay.add_argument("--lookback", type=int, default=7,
                          help="Days back to search for a real row")

    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s | %(message)s")
    settings = load_settings()
    migrate(settings.db_path)
    repo = Repo(settings.db_path)

    if args.cmd == "replay":
        ann = _fetch_real_row(settings, str(args.scrip), args.lookback)
    else:
        ann = _make_synthetic(args)

    subs = repo.subscribers_of(str(args.scrip))
    if not subs:
        logger.warning(
            "No users are watching scrip %s — nothing will be delivered. "
            "Add it first in Telegram with /add, or this just stores the row.",
            args.scrip,
        )

    was_new, enqueued = _enqueue_for_subscribers(repo, ann)
    logger.info("Injected news_id=%s | new=%s | enqueued for %d subscriber(s): %s",
                ann.news_id, was_new, len(enqueued) if was_new else 0, enqueued)

    # Prove dedup: a second identical insert must NOT re-enqueue.
    was_new_again, _ = _enqueue_for_subscribers(repo, ann)
    logger.info("Dedup check: re-inserting same news_id reported new=%s (expected False)",
                was_new_again)

    if args.send:
        sent = asyncio.run(_deliver(settings, repo))
        logger.info("Delivery complete: %d notification(s) sent via Telegram.", sent)
    else:
        logger.info("Not sent. The running app's next poll tick will deliver it, "
                    "or re-run with --send.")


if __name__ == "__main__":
    main()
