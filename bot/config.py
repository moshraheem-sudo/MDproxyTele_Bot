"""Configuration loader for MD Proxy Telegram Bot Publisher."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional


@dataclass(frozen=True)
class ProxySource:
    name: str
    url: str
    priority: int = 10


@dataclass
class AppConfig:
    telegram_bot_token: str
    telegram_chat_id: str
    channel_title: str = "MD Proxy"
    channel_username: str = "@MDproxyTele"
    channel_url: str = "https://t.me/MDproxyTele"
    footer_title: str = "قناة نبض العراق والعالم الإخباري 📢"
    footer_username: str = "@WorldNewsIRQ"
    button_text: str = "Connect"
    user_agent: str = "Mozilla/5.0 (compatible; MDProxyBot/1.0)"
    request_timeout: int = 20
    delay_between_posts: float = 1.5
    max_posts_per_run: int = 10
    check_timeout: float = 2.0
    check_attempts: int = 3
    check_concurrency: int = 150
    allow_unstable: bool = False
    allow_repeats: bool = True
    sources: List[ProxySource] = field(default_factory=list)


def _parse_bool(value: str | None, default: bool) -> bool:
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def _parse_int(value: str | None, default: int, minimum: int = 1) -> int:
    if value is None or value.strip() == "":
        return default
    try:
        parsed = int(value.strip())
        return max(parsed, minimum)
    except ValueError:
        return default


def _parse_float(value: str | None, default: float, minimum: float = 0.0) -> float:
    if value is None or value.strip() == "":
        return default
    try:
        parsed = float(value.strip())
        return max(parsed, minimum)
    except ValueError:
        return default


def load_app_config(
    config_path: Path,
    *,
    token_override: Optional[str] = None,
    chat_id_override: Optional[str] = None,
    max_posts_override: Optional[int] = None,
    source_url_override: Optional[str] = None,
) -> AppConfig:
    """Load application configuration from JSON and environment variables."""
    raw = {}
    if config_path.exists():
        raw = json.loads(config_path.read_text(encoding="utf-8"))

    token = (
        token_override
        if token_override is not None
        else os.environ.get("TELEGRAM_BOT_TOKEN", "")
    ).strip()

    chat_id = (
        chat_id_override
        if chat_id_override is not None
        else os.environ.get("TELEGRAM_CHAT_ID", raw.get("channel_username", "@MDproxyTele"))
    ).strip()

    sources: List[ProxySource] = []
    env_source_url = (
        source_url_override
        if source_url_override is not None
        else os.environ.get("PROXY_SOURCE_URL", "")
    ).strip()
    if env_source_url:
        sources.append(ProxySource(name="custom PROXY_SOURCE_URL", url=env_source_url, priority=0))

    for entry in raw.get("sources", []):
        url = str(entry.get("url", "")).strip()
        if not url:
            continue
        sources.append(
            ProxySource(
                name=str(entry.get("name", url)).strip(),
                url=url,
                priority=int(entry.get("priority", 10)),
            )
        )
    sources.sort(key=lambda s: s.priority)

    max_posts = (
        max(1, max_posts_override)
        if max_posts_override is not None
        else _parse_int(os.environ.get("MAX_POSTS_PER_RUN"), int(raw.get("max_posts_per_run", 10)))
    )

    return AppConfig(
        telegram_bot_token=token,
        telegram_chat_id=chat_id,
        channel_title=str(raw.get("channel_title", "MD Proxy")).strip(),
        channel_username=str(raw.get("channel_username", "@MDproxyTele")).strip(),
        channel_url=str(raw.get("channel_url", "https://t.me/MDproxyTele")).strip(),
        footer_title=str(raw.get("footer_title", "قناة نبض العراق والعالم الإخباري 📢")).strip(),
        footer_username=str(raw.get("footer_username", "@WorldNewsIRQ")).strip(),
        button_text=str(raw.get("button_text", "Connect")).strip(),
        user_agent=str(raw.get("user_agent", "Mozilla/5.0 (compatible; MDProxyBot/1.0)")).strip(),
        request_timeout=_parse_int(os.environ.get("REQUEST_TIMEOUT"), int(raw.get("request_timeout", 20))),
        delay_between_posts=_parse_float(
            os.environ.get("DELAY_BETWEEN_POSTS"),
            float(raw.get("delay_between_posts", 1.5)),
        ),
        max_posts_per_run=max_posts,
        check_timeout=_parse_float(os.environ.get("CHECK_TIMEOUT"), float(raw.get("check_timeout", 2.0)), minimum=0.5),
        check_attempts=_parse_int(os.environ.get("CHECK_ATTEMPTS"), int(raw.get("check_attempts", 3))),
        check_concurrency=_parse_int(os.environ.get("CHECK_CONCURRENCY"), int(raw.get("check_concurrency", 150))),
        allow_unstable=_parse_bool(os.environ.get("ALLOW_UNSTABLE"), bool(raw.get("allow_unstable", False))),
        allow_repeats=_parse_bool(os.environ.get("ALLOW_REPEATS"), bool(raw.get("allow_repeats", True))),
        sources=sources,
    )
