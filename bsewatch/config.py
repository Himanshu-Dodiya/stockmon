"""Application configuration.

All settings come from environment variables (optionally loaded from a local
.env file). We deliberately avoid a heavy settings framework — a dataclass plus
os.getenv keeps the whole thing transparent and easy to debug.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

try:
    # Optional: load a .env file if python-dotenv is installed.
    from dotenv import load_dotenv

    load_dotenv()
except Exception:  # pragma: no cover - dotenv is optional
    pass


def _get_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _get_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _get_chat_ids(name: str) -> frozenset[int]:
    raw = os.getenv(name, "")
    ids: set[int] = set()
    for part in raw.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            ids.add(int(part))
        except ValueError:
            continue
    return frozenset(ids)


@dataclass(frozen=True)
class Settings:
    bot_token: str
    data_dir: Path
    db_path: Path
    poll_interval_seconds: int
    poll_lookback_days: int
    allowed_chat_ids: frozenset[int]
    log_level: str
    request_jitter_seconds: int = field(default=3)

    @property
    def allowlist_enabled(self) -> bool:
        return len(self.allowed_chat_ids) > 0

    def is_allowed(self, chat_id: int) -> bool:
        if not self.allowlist_enabled:
            return True
        return chat_id in self.allowed_chat_ids


def load_settings() -> Settings:
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError(
            "BOT_TOKEN is not set. Create a bot with @BotFather and put the "
            "token in your environment or .env file."
        )

    data_dir = Path(os.getenv("DATA_DIR", "./data")).expanduser().resolve()
    data_dir.mkdir(parents=True, exist_ok=True)

    db_path = Path(os.getenv("DB_PATH", str(data_dir / "bsewatch.db"))).expanduser().resolve()

    return Settings(
        bot_token=token,
        data_dir=data_dir,
        db_path=db_path,
        poll_interval_seconds=_get_int("POLL_INTERVAL_SECONDS", 300),
        poll_lookback_days=_get_int("POLL_LOOKBACK_DAYS", 3),
        allowed_chat_ids=_get_chat_ids("ALLOWED_CHAT_IDS"),
        log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
        request_jitter_seconds=_get_int("REQUEST_JITTER_SECONDS", 3),
    )
