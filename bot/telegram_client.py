"""Telegram Bot API client for publishing MTProto proxy cards."""

from __future__ import annotations

import html
import logging
import time
from typing import Dict, Optional

import requests

from bot.config import AppConfig
from bot.parser import ProxyItem

logger = logging.getLogger(__name__)


def escape_html(text: str) -> str:
    return html.escape(text, quote=False)


def format_proxy_post(item: ProxyItem, config: AppConfig) -> str:
    """Format a ProxyItem to match the exact MD Proxy channel template."""
    header = f'<a href="{escape_html(config.channel_url)}">{escape_html(config.channel_title)}</a>'
    lines = [
        header,
        "Proxy MTProto",
        f"Server: {escape_html(item.server)}",
        f"Port: {item.port}",
        f"Secret: {escape_html(item.secret)}",
        escape_html(config.channel_username),
    ]
    if config.footer_title:
        lines.append(escape_html(config.footer_title))
    if config.footer_username:
        lines.append(escape_html(config.footer_username))
    return "\n".join(lines)


def build_reply_markup(item: ProxyItem, config: AppConfig) -> Dict[str, object]:
    """Build inline keyboard with the Connect button."""
    return {
        "inline_keyboard": [
            [
                {
                    "text": config.button_text,
                    "url": item.web_url,
                }
            ]
        ]
    }


class TelegramClient:
    def __init__(self, bot_token: str, chat_id: str):
        self.bot_token = bot_token.strip()
        self.chat_id = str(chat_id).strip()
        self.api_url = f"https://api.telegram.org/bot{self.bot_token}"
        self._init_session()

    def _init_session(self) -> None:
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": "Mozilla/5.0 (compatible; MDProxyBot/1.0)",
                "Connection": "close",
            }
        )

    def is_configured(self) -> bool:
        return bool(self.bot_token and self.chat_id)

    def verify_chat(self) -> bool:
        """Verify that the bot token is valid and can access the target channel."""
        if not self.is_configured():
            logger.error("Cannot verify chat: TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID is missing.")
            return False

        endpoint = f"{self.api_url}/getChat"
        try:
            resp = self.session.post(endpoint, json={"chat_id": self.chat_id}, timeout=30)
            data = resp.json()
            if data.get("ok"):
                res = data.get("result", {})
                logger.info(
                    "Chat verified! Title='%s', Type='%s', ID=%s",
                    res.get("title", "N/A"),
                    res.get("type", "N/A"),
                    res.get("id"),
                )
                return True
            logger.error(
                "getChat failed for chat_id='%s' (%s): %s",
                self.chat_id,
                data.get("error_code"),
                data.get("description"),
            )
            return False
        except requests.RequestException as exc:
            logger.error("Exception during chat verification: %s", exc)
            return False

    def send_proxy(self, item: ProxyItem, config: AppConfig) -> bool:
        """Send a formatted proxy post with the Connect button."""
        if not self.is_configured():
            logger.error("Telegram bot token or chat ID is missing!")
            return False

        endpoint = f"{self.api_url}/sendMessage"
        payload = {
            "chat_id": self.chat_id,
            "text": format_proxy_post(item, config),
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
            "reply_markup": build_reply_markup(item, config),
        }

        success = self._post_with_retry(endpoint, payload)
        if not success and self.chat_id.isdigit() and not self.chat_id.startswith("-100"):
            alt_chat_id = f"-100{self.chat_id}"
            logger.info("Retrying with channel prefix ID: %s", alt_chat_id)
            payload["chat_id"] = alt_chat_id
            if self._post_with_retry(endpoint, payload):
                self.chat_id = alt_chat_id
                return True
        return success

    def _post_with_retry(self, endpoint: str, payload: dict, retries: int = 1, timeout: int = 35) -> bool:
        for attempt in range(retries + 1):
            try:
                resp = self.session.post(endpoint, json=payload, timeout=timeout)
                data = resp.json()
                if data.get("ok"):
                    return True

                error_code = data.get("error_code")
                description = data.get("description", "Unknown error")
                if error_code == 429:
                    retry_after = int(data.get("parameters", {}).get("retry_after", 10))
                    logger.warning("Telegram rate limit (429). Sleeping %ds...", retry_after + 1)
                    self._init_session()
                    time.sleep(min(retry_after + 1, 35))
                    continue

                logger.error(
                    "Telegram API error: code=%s, desc='%s', chat_id='%s'",
                    error_code,
                    description,
                    payload.get("chat_id"),
                )
                return False
            except requests.RequestException as exc:
                logger.warning("Network error on attempt %d: %s", attempt + 1, exc)
                self._init_session()
                time.sleep(2)
        return False
