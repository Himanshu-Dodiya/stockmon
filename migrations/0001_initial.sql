-- 0001_initial.sql
-- Core schema for bsewatch. Applied once by the migration runner in db.py.

CREATE TABLE IF NOT EXISTS users (
    chat_id    INTEGER PRIMARY KEY,
    username   TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS watches (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id    INTEGER NOT NULL REFERENCES users(chat_id) ON DELETE CASCADE,
    scrip_code TEXT    NOT NULL,
    symbol     TEXT,
    created_at TEXT    NOT NULL DEFAULT (datetime('now')),
    UNIQUE (chat_id, scrip_code)
);
CREATE INDEX IF NOT EXISTS idx_watches_scrip ON watches (scrip_code);

-- Global, deduplicated store of every disclosure we have ever seen.
-- news_id is the BSE-provided unique id, which makes duplicate prevention
-- a hard database guarantee rather than application logic.
CREATE TABLE IF NOT EXISTS announcements (
    news_id       TEXT PRIMARY KEY,
    scrip_code    TEXT NOT NULL,
    company       TEXT,
    headline      TEXT,
    subject       TEXT,
    category      TEXT,
    subcategory   TEXT,
    detail        TEXT,
    pdf_url       TEXT,
    news_dt       TEXT,
    raw_json      TEXT,
    first_seen_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_ann_scrip ON announcements (scrip_code);
CREATE INDEX IF NOT EXISTS idx_ann_seen  ON announcements (first_seen_at);

-- Durable per-user notification queue. The UNIQUE(chat_id, news_id) constraint
-- means a user can never be notified about the same disclosure twice, even if
-- the process crashes and restarts mid-send.
CREATE TABLE IF NOT EXISTS notifications (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id    INTEGER NOT NULL,
    news_id    TEXT    NOT NULL REFERENCES announcements(news_id) ON DELETE CASCADE,
    status     TEXT    NOT NULL DEFAULT 'pending',  -- pending | sent | failed
    attempts   INTEGER NOT NULL DEFAULT 0,
    created_at TEXT    NOT NULL DEFAULT (datetime('now')),
    sent_at    TEXT,
    UNIQUE (chat_id, news_id)
);
CREATE INDEX IF NOT EXISTS idx_notif_status ON notifications (status);
