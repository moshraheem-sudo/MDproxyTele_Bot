"""Smart MTProto proxy health checker using real obfuscated handshake probes."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import logging
import os
import time
from typing import Iterable, List, Optional, Tuple

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from bot.parser import ProxyItem

logger = logging.getLogger(__name__)


def _secret_bytes(secret: str) -> bytes:
    """Decode an MTProto hex or base64 secret into its 16-byte key."""
    value = secret.strip().lower()
    if value.startswith(("ee", "dd")):
        value = value[2:]
    try:
        decoded = bytes.fromhex(value)
    except ValueError:
        padded = secret.strip()
        if padded.lower().startswith(("ee", "dd")):
            padded = padded[2:]
        padded += "=" * (-len(padded) % 4)
        decoded = base64.b64decode(padded)
    if len(decoded) < 16:
        raise ValueError("MTProxy secret is shorter than 16 bytes")
    return decoded[:16]


def build_mtproxy_header(secret: str, dc_id: int = 2) -> bytes:
    """Build a 64-byte MTProxy obfuscated handshake header."""
    secret_bytes = _secret_bytes(secret)
    tag = b"\xdd\xdd\xdd\xdd" if secret.strip().lower().startswith("dd") else b"\xef" * 4
    keywords = (b"PVrG", b"GET ", b"POST", b"\xee\xee\xee\xee")

    while True:
        nonce = bytearray(os.urandom(64))
        if (
            nonce[0] != 0xEF
            and bytes(nonce[:4]) not in keywords
            and bytes(nonce[4:8]) != b"\x00\x00\x00\x00"
        ):
            break

    nonce[56:60] = tag
    nonce[60:62] = dc_id.to_bytes(2, "little", signed=True)
    encrypt_key = hashlib.sha256(bytes(nonce[8:40]) + secret_bytes).digest()
    encrypt_iv = bytes(nonce[40:56])
    encryptor = Cipher(algorithms.AES(encrypt_key), modes.CTR(encrypt_iv)).encryptor()
    nonce[56:64] = encryptor.update(bytes(nonce))[56:64]
    return bytes(nonce)


async def probe_proxy(item: ProxyItem, timeout: float = 2.0) -> Optional[float]:
    """Return handshake latency in ms, or None when the proxy is dead/unreachable."""
    started = time.perf_counter()
    writer = None
    try:
        header = build_mtproxy_header(item.secret)
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(item.server, item.port),
            timeout=timeout,
        )
        writer.write(header)
        await writer.drain()
        try:
            response = await asyncio.wait_for(reader.read(64), timeout=0.5)
        except asyncio.TimeoutError:
            response = b"\x00"
        if response == b"":
            return None
        return (time.perf_counter() - started) * 1000.0
    except (OSError, OverflowError, ValueError, asyncio.TimeoutError):
        return None
    finally:
        if writer is not None:
            writer.transport.abort()


async def check_proxies(
    items: Iterable[ProxyItem],
    *,
    timeout: float = 2.0,
    attempts: int = 3,
    concurrency: int = 150,
) -> Tuple[List[ProxyItem], List[ProxyItem], List[ProxyItem]]:
    """Probe proxies with repeated MTProto handshakes and classify active/unstable/dead."""
    if attempts < 1:
        raise ValueError("attempts must be at least 1")

    unique: List[ProxyItem] = []
    seen = set()
    for item in items:
        if item.key not in seen:
            seen.add(item.key)
            unique.append(item)

    if not unique:
        return [], [], []

    semaphore = asyncio.Semaphore(max(1, concurrency))
    active_threshold = (attempts // 2) + 1

    async def check_one(item: ProxyItem) -> ProxyItem:
        async with semaphore:
            results = await asyncio.gather(
                *(probe_proxy(item, timeout=timeout) for _ in range(attempts))
            )
        latencies = [lat for lat in results if lat is not None]
        item.attempts = attempts
        item.successes = len(latencies)
        item.latency_ms = round(sum(latencies) / len(latencies), 1) if latencies else None

        if item.successes >= active_threshold:
            item.status = "active"
        elif item.successes > 0:
            item.status = "unstable"
        else:
            item.status = "dead"
        return item

    checked = await asyncio.gather(*(check_one(item) for item in unique))

    active = [p for p in checked if p.status == "active"]
    unstable = [p for p in checked if p.status == "unstable"]
    dead = [p for p in checked if p.status == "dead"]

    active.sort(key=lambda p: (-p.successes, p.latency_ms if p.latency_ms is not None else 1e9))
    unstable.sort(key=lambda p: (-p.successes, p.latency_ms if p.latency_ms is not None else 1e9))

    logger.info(
        "Smart MTProto check complete: %d active, %d unstable, %d dead (total=%d).",
        len(active),
        len(unstable),
        len(dead),
        len(unique),
    )
    return active, unstable, dead
