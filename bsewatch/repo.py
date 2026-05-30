"""Data-access layer. Every SQL statement in the app lives here.

All functions open their own short-lived connection (see db.get_conn), which is
what makes them safe to call from either the event loop or a worker thread.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from . import db
from .models import Announcement


@dataclass
class PendingNotification:
    notif_id: int
    chat_id: int
    announcement: Announcement


class Repo:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    # ---- users -----------------------------------------------------------
    def ensure_user(self, chat_id: int, username: str | None) -> None:
        with db.get_conn(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO users (chat_id, username) VALUES (?, ?)
                ON CONFLICT(chat_id) DO UPDATE SET username = excluded.username
                """,
                (chat_id, username),
            )

    # ---- watchlist -------------------------------------------------------
    def add_watch(self, chat_id: int, scrip_code: str, symbol: str) -> bool:
        """Return True if a new watch was created, False if it already existed."""
        with db.get_conn(self.db_path) as conn:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO watches (chat_id, scrip_code, symbol)
                VALUES (?, ?, ?)
                """,
                (chat_id, str(scrip_code), symbol.upper()),
            )
            return cur.rowcount == 1

    def remove_watch(self, chat_id: int, symbol_or_code: str) -> bool:
        token = symbol_or_code.strip()
        with db.get_conn(self.db_path) as conn:
            cur = conn.execute(
                """
                DELETE FROM watches
                WHERE chat_id = ?
                  AND (scrip_code = ? OR upper(symbol) = upper(?))
                """,
                (chat_id, token, token),
            )
            return cur.rowcount > 0

    def list_watches(self, chat_id: int) -> list[sqlite3.Row]:
        with db.get_conn(self.db_path) as conn:
            return list(
                conn.execute(
                    "SELECT scrip_code, symbol, created_at FROM watches "
                    "WHERE chat_id = ? ORDER BY symbol",
                    (chat_id,),
                )
            )

    def distinct_watched_scrips(self) -> list[str]:
        with db.get_conn(self.db_path) as conn:
            return [
                row["scrip_code"]
                for row in conn.execute("SELECT DISTINCT scrip_code FROM watches")
            ]

    def subscribers_of(self, scrip_code: str) -> list[int]:
        with db.get_conn(self.db_path) as conn:
            return [
                row["chat_id"]
                for row in conn.execute(
                    "SELECT chat_id FROM watches WHERE scrip_code = ?", (str(scrip_code),)
                )
            ]

    # ---- announcements ---------------------------------------------------
    def upsert_announcement(self, ann: Announcement) -> bool:
        """Insert a disclosure. Return True if it was new (first time seen)."""
        with db.get_conn(self.db_path) as conn:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO announcements
                    (news_id, scrip_code, company, headline, subject, category,
                     subcategory, detail, pdf_url, news_dt, raw_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ann.news_id, ann.scrip_code, ann.company, ann.headline,
                    ann.subject, ann.category, ann.subcategory, ann.detail,
                    ann.pdf_url, ann.news_dt, ann.raw_json,
                ),
            )
            return cur.rowcount == 1

    def enqueue_notification(self, chat_id: int, news_id: str) -> None:
        with db.get_conn(self.db_path) as conn:
            conn.execute(
                "INSERT OR IGNORE INTO notifications (chat_id, news_id) VALUES (?, ?)",
                (chat_id, news_id),
            )

    def recent_for_scrip(self, scrip_code: str, limit: int = 5) -> list[Announcement]:
        with db.get_conn(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM announcements WHERE scrip_code = ? "
                "ORDER BY first_seen_at DESC LIMIT ?",
                (str(scrip_code), limit),
            )
            return [self._row_to_announcement(r) for r in rows]

    def recent_for_user(self, chat_id: int, limit: int = 10) -> list[Announcement]:
        with db.get_conn(self.db_path) as conn:
            rows = conn.execute(
                """
                SELECT a.* FROM announcements a
                JOIN watches w ON w.scrip_code = a.scrip_code
                WHERE w.chat_id = ?
                ORDER BY a.first_seen_at DESC
                LIMIT ?
                """,
                (chat_id, limit),
            )
            return [self._row_to_announcement(r) for r in rows]

    # ---- notification queue ---------------------------------------------
    def get_pending_notifications(self, limit: int = 50) -> list[PendingNotification]:
        with db.get_conn(self.db_path) as conn:
            rows = conn.execute(
                """
                SELECT n.id AS notif_id, n.chat_id AS chat_id, a.*
                FROM notifications n
                JOIN announcements a ON a.news_id = n.news_id
                WHERE n.status IN ('pending', 'failed')
                  AND n.attempts < 5
                ORDER BY n.id
                LIMIT ?
                """,
                (limit,),
            )
            out = []
            for r in rows:
                out.append(
                    PendingNotification(
                        notif_id=r["notif_id"],
                        chat_id=r["chat_id"],
                        announcement=self._row_to_announcement(r),
                    )
                )
            return out

    def mark_sent(self, notif_id: int) -> None:
        with db.get_conn(self.db_path) as conn:
            conn.execute(
                "UPDATE notifications SET status='sent', sent_at=datetime('now'), "
                "attempts = attempts + 1 WHERE id = ?",
                (notif_id,),
            )

    def mark_failed(self, notif_id: int) -> None:
        with db.get_conn(self.db_path) as conn:
            conn.execute(
                "UPDATE notifications SET status='failed', attempts = attempts + 1 "
                "WHERE id = ?",
                (notif_id,),
            )

    # ---- helpers ---------------------------------------------------------
    @staticmethod
    def _row_to_announcement(r: sqlite3.Row) -> Announcement:
        return Announcement(
            news_id=r["news_id"],
            scrip_code=r["scrip_code"],
            company=r["company"] or "",
            headline=r["headline"] or "",
            subject=r["subject"] or "",
            category=r["category"] or "",
            subcategory=r["subcategory"] or "",
            detail=r["detail"] or "",
            pdf_url=r["pdf_url"] or "",
            news_dt=r["news_dt"] or "",
        )
