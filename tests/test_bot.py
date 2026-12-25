"""Unit tests for MD Proxy Telegram Bot Publisher."""

from __future__ import annotations

import unittest
from pathlib import Path

from bot.checker import _build_fake_tls_client_hello, _build_obfuscated2_streams, parse_secret
from bot.config import AppConfig, load_app_config
from bot.parser import ProxyItem, extract_proxies_from_text, parse_proxy_url
from bot.telegram_client import build_reply_markup, format_proxy_post


class TestProxyParser(unittest.TestCase):
    def test_parse_tg_url(self) -> None:
        url = "tg://proxy?server=46.225.162.191&port=8443&secret=dd104462821249bd7ac519130220c25d09"
        self.assertEqual(
            parse_proxy_url(url),
            ("46.225.162.191", 8443, "dd104462821249bd7ac519130220c25d09"),
        )

    def test_parse_https_url_and_html_amp(self) -> None:
        url = "https://t.me/proxy?server=3fjs5.masi.ir.he6fhd.ru.&amp;port=8443&amp;secret=dd104462821249bd7ac519130220c25d09"
        self.assertEqual(
            parse_proxy_url(url),
            ("3fjs5.masi.ir.he6fhd.ru", 8443, "dd104462821249bd7ac519130220c25d09"),
        )

    def test_extract_deduplicates_mixed_formats(self) -> None:
        text = """
        tg://proxy?server=46.225.162.191&port=8443&secret=dd104462821249bd7ac519130220c25d09
        https://t.me/proxy?server=46.225.162.191&port=8443&secret=dd104462821249bd7ac519130220c25d09
        Server: 3fjs5.masi.ir.he6fhd.ru
        Port: 8443
        Secret: dd104462821249bd7ac519130220c25d09
        """
        items = extract_proxies_from_text(text, source_name="test")
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].server, "46.225.162.191")
        self.assertEqual(items[1].server, "3fjs5.masi.ir.he6fhd.ru")

    def test_rejects_all_zero_placeholder_secret(self) -> None:
        self.assertIsNone(
            parse_proxy_url("tg://proxy?server=104.21.21.77&port=443&secret=dd00000000000000000000000000000000")
        )
        self.assertIsNone(
            parse_proxy_url("tg://proxy?server=62.60.190.6&port=2020&secret=00000000000000000000000000000000")
        )

    def test_extract_json_array(self) -> None:
        payload = '[{"server": "1.2.3.4", "port": 443, "secret": "dd104462821249bd7ac519130220c25d09"}]'
        items = extract_proxies_from_text(payload, source_name="json")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].port, 443)


class TestRealMTProtoChecker(unittest.TestCase):
    def test_parse_secret_modes(self) -> None:
        mode_plain, key_plain, dom_plain = parse_secret("104462821249bd7ac519130220c25d09")
        self.assertEqual(mode_plain, "plain")
        self.assertEqual(len(key_plain), 16)
        self.assertEqual(dom_plain, "")

        mode_dd, key_dd, _ = parse_secret("dd104462821249bd7ac519130220c25d09")
        self.assertEqual(mode_dd, "dd")
        self.assertEqual(len(key_dd), 16)

        mode_ee, key_ee, dom_ee = parse_secret("ee5d7ca45e8a114f2ab9a5322eb65027e87777772e74616f7374616e642e636f6d")
        self.assertEqual(mode_ee, "ee")
        self.assertEqual(len(key_ee), 16)
        self.assertEqual(dom_ee, "www.taostand.com")

    def test_obfuscated2_header_and_streams(self) -> None:
        _, key, _ = parse_secret("dd104462821249bd7ac519130220c25d09")
        init_hdr, enc, dec = _build_obfuscated2_streams(key, padded=True)
        self.assertEqual(len(init_hdr), 64)
        self.assertIsNotNone(enc)
        self.assertIsNotNone(dec)

    def test_fake_tls_client_hello_builds(self) -> None:
        _, key, domain = parse_secret("ee5d7ca45e8a114f2ab9a5322eb65027e87777772e74616f7374616e642e636f6d")
        record, client_random = _build_fake_tls_client_hello(key, domain)
        self.assertTrue(record.startswith(b"\x16\x03\x01"))
        self.assertEqual(len(client_random), 32)


class TestTelegramFormatting(unittest.TestCase):
    def test_exact_message_template(self) -> None:
        config = AppConfig(telegram_bot_token="tok", telegram_chat_id="@MDproxyTele")
        item = ProxyItem(
            server="46.225.162.191",
            port=8443,
            secret="dd104462821249bd7ac519130220c25d09",
        )
        expected = "\n".join(
            [
                '<a href="https://t.me/MDproxyTele">MD Proxy</a>',
                "Proxy MTProto",
                "Server: 46.225.162.191",
                "Port: 8443",
                "Secret: dd104462821249bd7ac519130220c25d09",
                "@MDproxyTele",
                "قناة نبض العراق والعالم الإخباري 📢",
                "@WorldNewsIRQ",
            ]
        )
        self.assertEqual(format_proxy_post(item, config), expected)

    def test_connect_button_markup(self) -> None:
        config = AppConfig(telegram_bot_token="tok", telegram_chat_id="@MDproxyTele")
        item = ProxyItem(
            server="46.225.162.191",
            port=8443,
            secret="dd104462821249bd7ac519130220c25d09",
        )
        markup = build_reply_markup(item, config)
        self.assertEqual(markup["inline_keyboard"][0][0]["text"], "Connect")
        self.assertEqual(
            markup["inline_keyboard"][0][0]["url"],
            "https://t.me/proxy?server=46.225.162.191&port=8443&secret=dd104462821249bd7ac519130220c25d09",
        )


class TestConfig(unittest.TestCase):
    def test_load_default_sources_json(self) -> None:
        cfg = load_app_config(Path("config/sources.json"))
        self.assertEqual(cfg.channel_username, "@MDproxyTele")
        self.assertEqual(cfg.max_posts_per_run, 15)
        self.assertTrue(cfg.allow_repeats)
        self.assertFalse(cfg.allow_unstable)
        self.assertGreaterEqual(len(cfg.sources), 10)


if __name__ == "__main__":
    unittest.main()
