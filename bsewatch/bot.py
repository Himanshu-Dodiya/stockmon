"""Telegram command handlers.

Commands:
  /start            register and show your chat id
  /add SYM [SYM..]  add one or more stocks (BSE symbol or numeric scrip code)
  /remove SYM       remove a stock
  /list             show your watchlist
  /recent           latest disclosures across your watchlist
  /history SYM [n]  recent disclosures for one stock
  /help             usage

Handlers are thin: they validate input, hop blocking work (BSE calls, DB writes)
to a worker thread, and reply. Shared services live in application.bot_data.
"""
from __future__ import annotations

import asyncio
import functools
import logging

from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
)

from .bse_client import BseClient, ResolutionError
from .collector import Collector
from .config import Settings
from .notifier import format_announcement
from .repo import Repo

logger = logging.getLogger(__name__)

HELP_TEXT = (
    "<b>BSE Watch</b> — corporate disclosure alerts\n\n"
    "/add SYMBOL [SYMBOL…] — track stock(s) by BSE symbol or scrip code\n"
    "/remove SYMBOL — stop tracking\n"
    "/list — your watchlist\n"
    "/recent — latest disclosures across your watchlist\n"
    "/history SYMBOL [n] — recent disclosures for one stock\n"
    "/help — this message\n\n"
    "Example: <code>/add GENESYS TCS 500325</code>"
)


def _services(context: ContextTypes.DEFAULT_TYPE) -> tuple[Settings, Repo, Collector, BseClient]:
    bd = context.application.bot_data
    return bd["settings"], bd["repo"], bd["collector"], bd["bse"]


def guard(func):
    """Reject users not on the allowlist (when one is configured)."""

    @functools.wraps(func)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        settings: Settings = context.application.bot_data["settings"]
        chat = update.effective_chat
        if chat is None:
            return
        if not settings.is_allowed(chat.id):
            await context.bot.send_message(
                chat_id=chat.id,
                text=(
                    "You are not authorised to use this bot.\n"
                    f"Your chat id is <code>{chat.id}</code> — ask the admin to "
                    "add it to ALLOWED_CHAT_IDS."
                ),
                parse_mode=ParseMode.HTML,
            )
            return
        return await func(update, context)

    return wrapper


@guard
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    _, repo, _, _ = _services(context)
    chat = update.effective_chat
    user = update.effective_user
    await asyncio.to_thread(repo.ensure_user, chat.id, user.username if user else None)
    await update.message.reply_text(
        f"Welcome! You're registered. Your chat id is <code>{chat.id}</code>.\n\n" + HELP_TEXT,
        parse_mode=ParseMode.HTML,
    )


@guard
async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(HELP_TEXT, parse_mode=ParseMode.HTML)


@guard
async def cmd_add(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    settings, repo, collector, bse = _services(context)
    chat = update.effective_chat
    user = update.effective_user
    await asyncio.to_thread(repo.ensure_user, chat.id, user.username if user else None)

    symbols = [a.strip() for a in context.args if a.strip()]
    if not symbols:
        await update.message.reply_text("Usage: /add SYMBOL [SYMBOL…]")
        return

    results: list[str] = []
    for symbol in symbols:
        try:
            scrip = await asyncio.to_thread(bse.resolve_scrip_code, symbol)
        except ResolutionError as exc:
            results.append(f"⚠️ {symbol}: {exc}")
            continue

        added = await asyncio.to_thread(repo.add_watch, chat.id, scrip, symbol)
        if not added:
            results.append(f"• {symbol.upper()} (scrip {scrip}) — already tracked")
            continue

        # Baseline existing disclosures so we don't flood the user with history.
        await asyncio.to_thread(collector.seed_scrip, scrip)
        results.append(f"✅ {symbol.upper()} (scrip {scrip}) — now tracking")

    await update.message.reply_text("\n".join(results))


@guard
async def cmd_remove(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    _, repo, _, _ = _services(context)
    chat = update.effective_chat
    if not context.args:
        await update.message.reply_text("Usage: /remove SYMBOL")
        return
    token = context.args[0].strip()
    removed = await asyncio.to_thread(repo.remove_watch, chat.id, token)
    if removed:
        await update.message.reply_text(f"Removed {token.upper()} from your watchlist.")
    else:
        await update.message.reply_text(f"{token.upper()} was not on your watchlist.")


@guard
async def cmd_list(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    _, repo, _, _ = _services(context)
    chat = update.effective_chat
    watches = await asyncio.to_thread(repo.list_watches, chat.id)
    if not watches:
        await update.message.reply_text("Your watchlist is empty. Add one with /add SYMBOL")
        return
    lines = ["<b>Your watchlist:</b>"]
    for w in watches:
        label = w["symbol"] or w["scrip_code"]
        lines.append(f"• {label} (scrip {w['scrip_code']})")
    await update.message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)


@guard
async def cmd_recent(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    _, repo, _, _ = _services(context)
    chat = update.effective_chat
    anns = await asyncio.to_thread(repo.recent_for_user, chat.id, 10)
    if not anns:
        await update.message.reply_text("No disclosures recorded yet for your watchlist.")
        return
    for ann in anns:
        await update.message.reply_text(
            format_announcement(ann),
            parse_mode=ParseMode.HTML,
            disable_web_page_preview=True,
        )


@guard
async def cmd_history(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    _, repo, _, bse = _services(context)
    if not context.args:
        await update.message.reply_text("Usage: /history SYMBOL [count]")
        return
    symbol = context.args[0].strip()
    limit = 5
    if len(context.args) > 1 and context.args[1].isdigit():
        limit = max(1, min(int(context.args[1]), 15))
    try:
        scrip = await asyncio.to_thread(bse.resolve_scrip_code, symbol)
    except ResolutionError as exc:
        await update.message.reply_text(f"⚠️ {exc}")
        return
    anns = await asyncio.to_thread(repo.recent_for_scrip, scrip, limit)
    if not anns:
        await update.message.reply_text(
            f"No disclosures stored for {symbol.upper()} yet. "
            "They'll appear here once tracked and polled."
        )
        return
    for ann in anns:
        await update.message.reply_text(
            format_announcement(ann),
            parse_mode=ParseMode.HTML,
            disable_web_page_preview=True,
        )


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.exception("Unhandled error in handler", exc_info=context.error)


def register_handlers(application: Application) -> None:
    application.add_handler(CommandHandler("start", cmd_start))
    application.add_handler(CommandHandler("help", cmd_help))
    application.add_handler(CommandHandler("add", cmd_add))
    application.add_handler(CommandHandler("remove", cmd_remove))
    application.add_handler(CommandHandler("list", cmd_list))
    application.add_handler(CommandHandler("recent", cmd_recent))
    application.add_handler(CommandHandler("history", cmd_history))
    application.add_error_handler(on_error)
