# BSE Watch

A personal Telegram bot that monitors **BSE corporate disclosures** for the
stocks on your watchlist and pushes you an instant alert whenever a new filing
appears. Built to be run by 1–5 people on a single small VPS, with near-zero
operating cost and almost nothing to maintain.

> **Scope:** BSE only for now. Because dual-listed companies must file the same
> disclosures with both exchanges under SEBI's LODR rules, BSE alone covers the
> large majority of stocks. NSE is a planned second collector — the code is
> structured so it drops in behind the same interface without a rewrite.

---

## What it does

- Add stocks by BSE symbol or numeric scrip code: `/add GENESYS TCS 500325`
- Polls BSE for new disclosures on every watched stock (default: every 5 min)
- Stores all disclosures so nothing is lost and history is searchable
- **Never** notifies you twice about the same filing (enforced in the database)
- **Never** floods you with back-history when you add a stock
- Survives restarts, BSE outages and malformed data without losing state

### Bot commands

| Command | Description |
|---|---|
| `/start` | Register and show your chat id |
| `/add SYMBOL [SYMBOL…]` | Track one or more stocks |
| `/remove SYMBOL` | Stop tracking a stock |
| `/list` | Show your watchlist |
| `/recent` | Latest disclosures across your watchlist |
| `/history SYMBOL [n]` | Recent disclosures for one stock |
| `/help` | Usage |

---

## Quick start (local)

1. **Create a bot:** message [@BotFather](https://t.me/BotFather) on Telegram,
   run `/newbot`, and copy the token.
2. **Configure:**
   ```bash
   cp .env.example .env
   # edit .env and paste your BOT_TOKEN
   ```
3. **Install and run:**
   ```bash
   python -m venv .venv && source .venv/bin/activate
   pip install -r requirements.txt
   python -m bsewatch
   ```
4. In Telegram, send `/start` to your bot. It replies with your chat id — put
   that id in `ALLOWED_CHAT_IDS` in `.env` and restart so only you can use it.
5. `/add GENESYS` and you're monitoring.

---

## Deploy on a VPS

### Option A — systemd (simplest to debug)

```bash
sudo useradd -r -m -d /opt/bse-watch bsewatch
sudo cp -r . /opt/bse-watch && cd /opt/bse-watch
sudo -u bsewatch python3 -m venv .venv
sudo -u bsewatch .venv/bin/pip install -r requirements.txt
sudo -u bsewatch cp .env.example .env   # then edit .env
sudo cp deploy/bsewatch.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now bsewatch
journalctl -u bsewatch -f               # watch the logs
```

### Option B — Docker

```bash
cp .env.example .env   # edit it
docker compose up -d
docker compose logs -f
```

Either way the SQLite database lives in `./data` (or the `/data` volume), so
backing up = copying that one file.

---

## Configuration

All via environment variables (see `.env.example`):

| Variable | Default | Meaning |
|---|---|---|
| `BOT_TOKEN` | — (required) | Telegram bot token |
| `DATA_DIR` | `./data` | Where the DB and BSE scrip cache live |
| `POLL_INTERVAL_SECONDS` | `300` | How often to poll BSE |
| `POLL_LOOKBACK_DAYS` | `3` | How far back each poll looks |
| `ALLOWED_CHAT_IDS` | empty | Comma-separated chat ids allowed to use the bot |
| `LOG_LEVEL` | `INFO` | Logging verbosity |

---

## Architecture

One Python process. The Telegram bot's built-in JobQueue runs the poll loop, so
there is no separate scheduler or cron.

```
Telegram  ──commands──▶  bot handlers ──▶  SQLite (watchlist)
                                              ▲
JobQueue tick (every N s) ──▶ collector ──────┘
                                  │  fetch
                                  ▼
                          BSE announcements API   (via the `bse` library,
                                                   behind a swappable interface)
                                  │ dedup + store
                                  ▼
                          notifications queue (SQLite) ──▶ notifier ──▶ Telegram
```

Files:

- `config.py` — settings from env
- `db.py` — connection helper + file-based migration runner
- `migrations/` — plain `.sql` schema files
- `models.py` — `Announcement` + defensive parser for BSE rows
- `bse_client.py` — BSE source behind the `DisclosureSource` interface
- `repo.py` — every SQL query
- `collector.py` — seeding + the poll loop
- `notifier.py` — message formatting + queue draining
- `bot.py` — command handlers
- `app.py` — wiring + the scheduled job

### How the guarantees work

- **No duplicate notifications:** `announcements.news_id` is the primary key and
  `notifications(chat_id, news_id)` is unique. A disclosure is "new" only if its
  row was actually inserted, so it can be queued at most once per user — even
  across crashes.
- **No history flood:** adding a stock *seeds* its current disclosures into the
  store as a silent baseline; only filings discovered afterwards are alerted.
- **Restart recovery:** all state is in SQLite. Pending notifications survive a
  crash and are sent on the next tick.
- **Outage / bad data:** every per-stock fetch and every row parse is wrapped in
  try/except; one failure is logged and skipped, the loop keeps going.

---

## Testing the pipeline without waiting for a filing

`tests/` has 30 unit/integration tests (`pytest tests/ -v`). To exercise the
**full production path** — collector → parser → storage → dedup → Telegram
delivery — against the real running DB without a market event, use the dev tool:

```bash
# Replay a real recent BSE filing as if just discovered, and deliver it now:
python -m bsewatch.devtools replay --scrip 506109 --send

# Inject a fully synthetic disclosure with a custom summary:
python -m bsewatch.devtools inject --scrip 506109 --type "Board Meeting" \
    --subcat "Outcome of Board Meeting" \
    --summary "Q4 FY26: revenue 52.6 Cr (-38% YoY), PAT 4.8 Cr (+108%)." --send
```

Both paths print whether the row was new and prove deduplication (a second
identical insert does not re-enqueue). Omit `--send` to let the running app's
next poll tick deliver it instead. The scrip must be on someone's watchlist.

### Notification format

Each alert is a structured, labelled message:

```
🔔 Affordable Robotic & Automation Ltd  538047
Update Type: Board Meeting › Outcome of Board Meeting
Summary:
<best-available disclosure text>
Source: BSE
Announcement: View filing (PDF)
Published: 2026-05-30 18:42
```

The **Summary** is *extractive* — assembled from the headline/subject/detail
fields BSE returns in the announcements JSON. It is **not** AI-generated and not
a figures-level breakdown of the PDF. `bsewatch/summary.py` is the single place
where a future PDF-text + LLM summarizer would plug in.

---

## Roadmap

- **NSE collector** — implement `DisclosureSource` for NSE (needs session/cookie
  and anti-bot handling) and register it alongside BSE.
- **Category filters** — let users subscribe to only certain disclosure types.
- **Web dashboard** — read-only search/history UI over the same SQLite file.

---

## A note on data access

This tool reads BSE's public web endpoints, which is technically against the
exchange's terms of service. At personal, low-frequency volume this is widely
done, but it's your call. Keep the poll interval reasonable and don't hammer the
endpoints. This is not legal advice.
