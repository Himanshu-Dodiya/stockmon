"""Application assembly and the scheduled poll job.

The bot's own JobQueue (APScheduler under the hood) runs the poll loop, so the
entire system is a single process with a single event loop — no separate cron,
no external scheduler, nothing else to keep alive.
"""
from __future__ import annotations

import asyncio
import logging

from telegram.ext import Application, ContextTypes

from . import bot as bot_module
from .bse_client import BseClient
from .collector import Collector
from .config import Settings, load_settings
from .db import migrate
from .logging_conf import configure_logging
from .notifier import flush_pending
from .repo import Repo

logger = logging.getLogger(__name__)


async def poll_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Scheduled tick: collect new disclosures, then drain the send queue."""
    repo: Repo = context.application.bot_data["repo"]
    collector: Collector = context.application.bot_data["collector"]
    try:
        # Blocking BSE + DB work runs off the event loop.
        await asyncio.to_thread(collector.poll_once)
    except Exception:
        logger.exception("poll_once failed")
    try:
        await flush_pending(context.bot, repo)
    except Exception:
        logger.exception("flush_pending failed")


def build_application(settings: Settings) -> Application:
    migrate(settings.db_path)

    repo = Repo(settings.db_path)
    bse = BseClient(settings.data_dir)
    collector = Collector(bse, repo, settings.poll_lookback_days, settings.request_jitter_seconds)

    application = Application.builder().token(settings.bot_token).build()
    application.bot_data.update(
        {"settings": settings, "repo": repo, "collector": collector, "bse": bse}
    )

    bot_module.register_handlers(application)

    application.job_queue.run_repeating(
        poll_job,
        interval=settings.poll_interval_seconds,
        first=10,  # let startup settle before the first poll
        name="bse_poll",
    )
    return application


def main() -> None:
    settings = load_settings()
    configure_logging(settings.log_level)
    logger.info(
        "Starting bsewatch | db=%s | poll every %ss | lookback %sd | allowlist=%s",
        settings.db_path,
        settings.poll_interval_seconds,
        settings.poll_lookback_days,
        "on" if settings.allowlist_enabled else "off (open)",
    )
    application = build_application(settings)
    # run_polling manages the event loop, startup and graceful shutdown for us.
    application.run_polling(allowed_updates=["message"])


if __name__ == "__main__":
    main()
