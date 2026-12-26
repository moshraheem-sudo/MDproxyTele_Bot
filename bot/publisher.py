"""Main runner for fetching, smart-checking, and publishing MTProto proxies to Telegram."""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
import time
from pathlib import Path
from typing import List

from bot.checker import check_proxies
from bot.config import load_app_config
from bot.fetcher import create_http_session, fetch_url
from bot.parser import ProxyItem, extract_proxies_from_text
from bot.storage import RunStateStorage
from bot.telegram_client import TelegramClient, format_proxy_post

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("mdproxy_bot")


def run_cycle(
    config_path: Path,
    storage_path: Path,
    *,
    dry_run: bool = False,
    token_override: str | None = None,
    chat_id_override: str | None = None,
    max_posts_override: int | None = None,
    source_url_override: str | None = None,
) -> int:
    config = load_app_config(
        config_path,
        token_override=token_override,
        chat_id_override=chat_id_override,
        max_posts_override=max_posts_override,
        source_url_override=source_url_override,
    )
    storage = RunStateStorage(storage_path)
    telegram = TelegramClient(config.telegram_bot_token, config.telegram_chat_id)

    if not dry_run:
        if not telegram.is_configured():
            logger.error(
                "TELEGRAM_BOT_TOKEN and/or TELEGRAM_CHAT_ID are missing! "
                "Configure them in GitHub Actions Secrets or environment variables."
            )
            return 1
        if not telegram.verify_chat():
            logger.error("Failed to verify Telegram channel access. Aborting run.")
            return 1

    if not config.sources:
        logger.error("No proxy sources configured.")
        return 1

    session = create_http_session(config.user_agent)
    candidates: List[ProxyItem] = []
    seen_keys = set()

    try:
        for source in config.sources:
            logger.info("Fetching source: %s (%s)", source.name, source.url)
            text = fetch_url(session, source.url, timeout=config.request_timeout)
            if not text:
                logger.warning("No content returned from %s", source.name)
                continue

            extracted = extract_proxies_from_text(text, source_name=source.name)
            added = 0
            for item in extracted:
                if item.key not in seen_keys:
                    seen_keys.add(item.key)
                    candidates.append(item)
                    added += 1
            logger.info("Source '%s': %d parsed (%d unique added).", source.name, len(extracted), added)
    finally:
        session.close()

    logger.info("Total unique candidate proxies to check: %d", len(candidates))
    if not candidates:
        logger.warning("No candidate proxies found.")
        storage.save_run(
            candidates_found=0,
            active_count=0,
            unstable_count=0,
            dead_count=0,
            published_items=[],
            active_items=[],
        )
        return 0

    active, unstable, dead = asyncio.run(
        check_proxies(
            candidates,
            timeout=config.check_timeout,
            attempts=config.check_attempts,
            concurrency=config.check_concurrency,
        )
    )

    selected = list(active)
    if config.allow_unstable:
        selected.extend(unstable)

    if not selected:
        logger.warning("No active proxies passed the real MTProto verification this cycle.")
        storage.save_run(
            candidates_found=len(candidates),
            active_count=len(active),
            unstable_count=len(unstable),
            dead_count=len(dead),
            published_items=[],
            active_items=[],
        )
        return 0

    if not config.allow_repeats:
        last_published = storage.load_last_published_keys()
        fresh = [p for p in selected if (p.server.lower(), p.port) not in last_published]
        if fresh:
            logger.info(
                "Skipping %d proxies published in the previous run (%d fresh remaining).",
                len(selected) - len(fresh),
                len(fresh),
            )
            selected = fresh
            if len(selected) < config.max_posts_per_run:
                # Top up from remaining active proxies only if needed to reach max_posts_per_run
                fallback = [p for p in active if (p.server.lower(), p.port) in last_published]
                selected.extend(fallback[: config.max_posts_per_run - len(selected)])

    to_publish = selected[: config.max_posts_per_run]
    logger.info(
        "Publishing %d %s proxies (allow_repeats=%s)...",
        len(to_publish),
        "active/unstable" if config.allow_unstable else "active-only",
        config.allow_repeats,
    )

    published_items: List[ProxyItem] = []
    consecutive_failures = 0

    for idx, item in enumerate(to_publish, 1):
        logger.info(
            "[%d/%d] %s:%d (status=%s, %d/%d, latency=%sms)",
            idx,
            len(to_publish),
            item.server,
            item.port,
            item.status,
            item.successes,
            item.attempts,
            item.latency_ms,
        )
        if dry_run:
            logger.info("[DRY RUN] Preview:\n%s\nButton: %s -> %s", format_proxy_post(item, config), config.button_text, item.web_url)
            published_items.append(item)
            continue

        if telegram.send_proxy(item, config):
            published_items.append(item)
            consecutive_failures = 0
        else:
            consecutive_failures += 1
            if consecutive_failures >= 4:
                logger.warning("Stopping cycle after %d consecutive send failures.", consecutive_failures)
                break

        if idx < len(to_publish) and config.delay_between_posts > 0:
            time.sleep(config.delay_between_posts)

    storage.save_run(
        candidates_found=len(candidates),
        active_count=len(active),
        unstable_count=len(unstable),
        dead_count=len(dead),
        published_items=published_items,
        active_items=active,
    )
    logger.info("Cycle complete. Published %d proxies.", len(published_items))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="MD Proxy Telegram Bot Publisher")
    parser.add_argument("--config", type=Path, default=Path("config/sources.json"))
    parser.add_argument("--storage", type=Path, default=Path("data/last_run.json"))
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--token", type=str, default=None)
    parser.add_argument("--chat-id", type=str, default=None)
    parser.add_argument("--max-posts", type=int, default=None)
    parser.add_argument("--source-url", type=str, default=None)
    args = parser.parse_args()

    return run_cycle(
        config_path=args.config,
        storage_path=args.storage,
        dry_run=args.dry_run,
        token_override=args.token,
        chat_id_override=args.chat_id,
        max_posts_override=args.max_posts,
        source_url_override=args.source_url,
    )


if __name__ == "__main__":
    sys.exit(main())
