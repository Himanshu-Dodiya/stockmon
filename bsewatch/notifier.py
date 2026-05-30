"""Notifier: drain the pending-notification queue to Telegram.

Message formatting uses Telegram HTML parse mode, so all dynamic text is escaped.
Sending is async (Telegram's API is async); reading/marking the queue is sync and
hops to a worker thread.
"""
from __future__ import annotations

import asyncio
import html
import logging

from telegram import Bot
from telegram.constants import ParseMode
from telegram.error import Forbidden, RetryAfter, TelegramError

from .models import Announcement
from .repo import Repo
from .summary import build_summary, derive_update_type, format_published

logger = logging.getLogger(__name__)

_MAX_SUMMARY = 700  # keep well under Telegram's 4096-char message limit


def format_announcement(ann: Announcement) -> str:
    """Render a disclosure as a structured Telegram (HTML) alert.

    Layout (labelled fields):
        🔔 <Company>  <scrip>
        Update Type: <category › subcategory>
        Summary:
        <best-available text>
        Source: BSE
        Link: <pdf>
        Published: <timestamp>
    """
    e = html.escape
    company = ann.company or f"Scrip {ann.scrip_code}"
    lines = [f"🔔 <b>{e(company)}</b>  <code>{e(ann.scrip_code)}</code>", ""]

    lines.append(f"<b>Update Type:</b> {e(derive_update_type(ann))}")

    lines.append("")
    lines.append("<b>Summary:</b>")
    lines.append(e(build_summary(ann, _MAX_SUMMARY)))

    lines.append("")
    lines.append("<b>Source:</b> BSE")
    if ann.pdf_url:
        lines.append(f'<b>Announcement:</b> <a href="{e(ann.pdf_url)}">View filing (PDF)</a>')
    published = format_published(ann.news_dt)
    if published:
        lines.append(f"<b>Published:</b> {e(published)}")

    return "\n".join(lines)


async def flush_pending(bot: Bot, repo: Repo, batch: int = 50) -> int:
    """Send queued notifications. Returns how many were sent this call."""
    pending = await asyncio.to_thread(repo.get_pending_notifications, batch)
    sent = 0
    for item in pending:
        text = format_announcement(item.announcement)
        try:
            await bot.send_message(
                chat_id=item.chat_id,
                text=text,
                parse_mode=ParseMode.HTML,
                disable_web_page_preview=True,
            )
            await asyncio.to_thread(repo.mark_sent, item.notif_id)
            sent += 1
        except RetryAfter as exc:
            # Hit Telegram's flood limit — back off and let the next tick resume.
            logger.warning("Rate limited by Telegram; backing off %ss", exc.retry_after)
            await asyncio.sleep(min(exc.retry_after, 30))
            break
        except Forbidden:
            # User blocked the bot; mark failed so we stop retrying forever.
            logger.warning("Chat %s blocked the bot; marking notification failed", item.chat_id)
            await asyncio.to_thread(repo.mark_failed, item.notif_id)
        except TelegramError:
            logger.exception("Failed to send notification %s", item.notif_id)
            await asyncio.to_thread(repo.mark_failed, item.notif_id)

    if sent:
        logger.info("Sent %d notification(s).", sent)
    return sent
