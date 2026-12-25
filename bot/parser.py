"""Parsing and normalization for Telegram MTProto proxies."""

from __future__ import annotations

import json
import re
import urllib.parse
from dataclasses import dataclass
from typing import List, Optional, Tuple

PROXY_LINK_REGEX = re.compile(
    r'(?:tg://proxy\?[^\s"\'<>]+|https?://t\.me/proxy\?[^\s"\'<>]+)',
    re.IGNORECASE,
)

STRUCTURED_TEXT_REGEX = re.compile(
    r'(?:Server|سرور):\s*([a-zA-Z0-9\.\-_]+)[\s\S]*?(?:Port|پورت):\s*(\d+)[\s\S]*?(?:Secret|سیکرت):\s*([a-zA-Z0-9_\-+=/]+)',
    re.IGNORECASE,
)


@dataclass
class ProxyItem:
    server: str
    port: int
    secret: str
    source_name: str = ""
    latency_ms: Optional[float] = None
    successes: int = 0
    attempts: int = 0
    status: str = "unchecked"

    @property
    def key(self) -> Tuple[str, int, str]:
        return (self.server.lower(), self.port, self.secret)

    @property
    def tg_url(self) -> str:
        params = urllib.parse.urlencode(
            {"server": self.server, "port": self.port, "secret": self.secret}
        )
        return f"tg://proxy?{params}"

    @property
    def web_url(self) -> str:
        params = urllib.parse.urlencode(
            {"server": self.server, "port": self.port, "secret": self.secret}
        )
        return f"https://t.me/proxy?{params}"


def clean_host(host: str) -> str:
    """Clean domain or IP host string."""
    s = host.strip().rstrip(".")
    if s.startswith("http://") or s.startswith("https://"):
        s = urllib.parse.urlparse(s).netloc
    if ":" in s and not s.startswith("["):
        s = s.split(":")[0]
    return s.strip().rstrip(".").lower()


def is_plausible_secret(secret: str) -> bool:
    """Reject empty or obvious placeholder secrets such as all-zero strings."""
    cleaned = secret.strip().lower()
    if len(cleaned) < 16:
        return False
    core = cleaned[2:] if cleaned.startswith(("dd", "ee")) else cleaned
    if len(set(core[:32])) <= 1:
        return False
    return True


def parse_proxy_url(url: str) -> Optional[Tuple[str, int, str]]:
    """Parse server, port, and secret from a tg://proxy or https://t.me/proxy URL."""
    try:
        cleaned = url.replace("&amp;", "&").strip()
        parsed = urllib.parse.urlparse(cleaned)
        qs = urllib.parse.parse_qs(parsed.query)
        server = clean_host(qs.get("server", [""])[0])
        port_str = qs.get("port", [""])[0].strip()
        secret = qs.get("secret", [""])[0].strip()
        port = int(port_str)
        if server and is_plausible_secret(secret) and 1 <= port <= 65535:
            return (server, port, secret)
    except Exception:
        pass
    return None


def _extract_from_json(text: str, source_name: str) -> List[ProxyItem]:
    items: List[ProxyItem] = []
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return items

    entries = data if isinstance(data, list) else data.get("proxies", [])
    if not isinstance(entries, list):
        return items

    for entry in entries:
        if isinstance(entry, str):
            parsed = parse_proxy_url(entry)
            if parsed:
                items.append(ProxyItem(*parsed, source_name=source_name))
        elif isinstance(entry, dict):
            raw_link = entry.get("link") or entry.get("url")
            if isinstance(raw_link, str):
                parsed = parse_proxy_url(raw_link)
                if parsed:
                    items.append(ProxyItem(*parsed, source_name=source_name))
                    continue
            server = clean_host(str(entry.get("server") or entry.get("host") or ""))
            secret = str(entry.get("secret") or "").strip()
            try:
                port = int(entry.get("port", 0))
            except (TypeError, ValueError):
                port = 0
            if server and is_plausible_secret(secret) and 1 <= port <= 65535:
                items.append(ProxyItem(server, port, secret, source_name=source_name))
    return items


def extract_proxies_from_text(text: str, source_name: str = "") -> List[ProxyItem]:
    """Extract unique ProxyItem objects from raw text, structured blocks, or JSON."""
    if not text:
        return []

    found: List[ProxyItem] = []
    seen = set()

    stripped = text.strip()
    if stripped.startswith("{") or stripped.startswith("["):
        for item in _extract_from_json(stripped, source_name):
            if item.key not in seen:
                seen.add(item.key)
                found.append(item)

    for match in PROXY_LINK_REGEX.findall(text):
        parsed = parse_proxy_url(match)
        if parsed:
            item = ProxyItem(*parsed, source_name=source_name)
            if item.key not in seen:
                seen.add(item.key)
                found.append(item)

    for srv, port_str, sec in STRUCTURED_TEXT_REGEX.findall(text):
        server = clean_host(srv)
        try:
            port = int(port_str)
        except ValueError:
            continue
        secret = sec.strip()
        if server and is_plausible_secret(secret) and 1 <= port <= 65535:
            item = ProxyItem(server, port, secret, source_name=source_name)
            if item.key not in seen:
                seen.add(item.key)
                found.append(item)

    return found
