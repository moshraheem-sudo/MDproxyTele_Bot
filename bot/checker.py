"""Real Telegram MTProto proxy verifier (obfuscated2 req_pq_multi/resPQ + Fake-TLS HMAC)."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import logging
import os
import struct
import time
from typing import Iterable, List, Optional, Tuple

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from bot.parser import ProxyItem

logger = logging.getLogger(__name__)

# MTProto TL constructors
REQ_PQ_MULTI_CONSTRUCTOR = 0xBE7E8EF1
RES_PQ_CONSTRUCTOR = 0x05162463
RES_PQ_BYTES = struct.pack("<I", RES_PQ_CONSTRUCTOR)

# Obfuscated2 forbidden prefixes
_FORBIDDEN_PREFIXES = (b"PVrG", b"GET ", b"POST", b"HEAD", b"OPTI", b"\xee\xee\xee\xee", b"\xdd\xdd\xdd\xdd")


def parse_secret(secret: str) -> Tuple[str, bytes, str]:
    """Parse MTProto secret into (mode, key_bytes_16, sni_domain).

    mode is one of: 'plain', 'dd', 'ee'.
    """
    raw = secret.strip()
    lower = raw.lower()
    if lower.startswith("ee"):
        mode = "ee"
        body = lower[2:]
    elif lower.startswith("dd"):
        mode = "dd"
        body = lower[2:]
    else:
        mode = "plain"
        body = lower

    domain = ""
    try:
        decoded = bytes.fromhex(body)
        key = decoded[:16]
        if mode == "ee" and len(decoded) > 16:
            domain = decoded[16:].decode("ascii", errors="ignore").strip()
    except ValueError:
        padded = raw[2:] if mode in ("dd", "ee") else raw
        padded += "=" * (-len(padded) % 4)
        decoded = base64.urlsafe_b64decode(padded)
        key = decoded[:16]
        if mode == "ee" and len(decoded) > 16:
            domain = decoded[16:].decode("ascii", errors="ignore").strip()

    if len(key) != 16:
        raise ValueError("MTProxy secret key must be at least 16 bytes")
    return mode, key, domain


def _build_obfuscated2_streams(
    secret_key: bytes,
    *,
    padded: bool,
    dc_id: int = 2,
) -> Tuple[bytes, object, object]:
    """Build 64-byte obfuscated2 init header and matching (encryptor, decryptor) streams."""
    proto_tag = b"\xdd\xdd\xdd\xdd" if padded else b"\xef\xef\xef\xef"

    while True:
        nonce = bytearray(os.urandom(64))
        if (
            nonce[0] != 0xEF
            and bytes(nonce[:4]) not in _FORBIDDEN_PREFIXES
            and bytes(nonce[4:8]) != b"\x00\x00\x00\x00"
        ):
            break

    nonce[56:60] = proto_tag
    nonce[60:62] = struct.pack("<h", dc_id)

    enc_key = hashlib.sha256(bytes(nonce[8:40]) + secret_key).digest()
    enc_iv = bytes(nonce[40:56])

    reversed_slice = bytes(reversed(nonce[8:56]))
    dec_key = hashlib.sha256(reversed_slice[:32] + secret_key).digest()
    dec_iv = reversed_slice[32:48]

    encryptor = Cipher(algorithms.AES(enc_key), modes.CTR(enc_iv)).encryptor()
    decryptor = Cipher(algorithms.AES(dec_key), modes.CTR(dec_iv)).decryptor()

    encrypted_all = encryptor.update(bytes(nonce))
    nonce[56:64] = encrypted_all[56:64]
    return bytes(nonce), encryptor, decryptor


def _build_req_pq_multi_packet(*, padded: bool) -> Tuple[bytes, bytes]:
    """Build an unencrypted MTProto req_pq_multi packet and return (frame, req_nonce)."""
    req_nonce = os.urandom(16)
    msg_id = int(time.time()) << 32
    body = struct.pack("<I", REQ_PQ_MULTI_CONSTRUCTOR) + req_nonce
    msg = struct.pack("<QqI", 0, msg_id, len(body)) + body

    if padded:
        pad_len = os.urandom(1)[0] % 4
        payload = msg + os.urandom(pad_len * 4)
        frame = struct.pack("<I", len(payload)) + payload
    else:
        frame = bytes([len(msg) // 4]) + msg
    return frame, req_nonce


def _build_fake_tls_client_hello(secret_key: bytes, sni_domain: str) -> Tuple[bytes, bytes]:
    """Build a Fake-TLS ClientHello TLS record authenticated with HMAC-SHA256."""
    sni_bytes = (sni_domain or "google.com").encode("ascii", errors="ignore") or b"google.com"
    session_id = os.urandom(32)

    # SNI extension (type 0x0000)
    sni_entry = b"\x00" + struct.pack(">H", len(sni_bytes)) + sni_bytes
    sni_list = struct.pack(">H", len(sni_entry)) + sni_entry
    ext_sni = struct.pack(">HH", 0x0000, len(sni_list)) + sni_list

    # Supported versions extension (TLS 1.3 + TLS 1.2)
    ext_versions = struct.pack(">HHBHH", 0x002B, 5, 4, 0x0304, 0x0303)

    # Supported groups extension (x25519, secp256r1)
    ext_groups = struct.pack(">HHHHH", 0x000A, 6, 4, 0x001D, 0x0017)

    # Signature algorithms extension
    sig_algs = struct.pack(">HHHHH", 0x0403, 0x0804, 0x0401, 0x0503, 0x0805)
    ext_sig = struct.pack(">HHH", 0x000D, len(sig_algs) + 2, len(sig_algs)) + sig_algs

    # Key share extension (random 32-byte x25519 public key)
    ks_entry = struct.pack(">HH", 0x001D, 32) + os.urandom(32)
    ext_key_share = struct.pack(">HHH", 0x0033, len(ks_entry) + 2, len(ks_entry)) + ks_entry

    # EC point formats
    ext_ec_fmt = struct.pack(">HHBB", 0x000B, 2, 1, 0)

    # Padding extension so ClientHello matches realistic size (>= 512 bytes)
    extensions_base = ext_sni + ext_versions + ext_groups + ext_sig + ext_key_share + ext_ec_fmt

    cipher_suites = struct.pack(
        ">H" + "H" * 6,
        12,
        0x1301,
        0x1302,
        0x1303,
        0xC02B,
        0xC02F,
        0xCCA9,
    )
    comp_methods = b"\x01\x00"

    def _assemble(random_bytes: bytes, extensions: bytes) -> bytes:
        hello_body = (
            b"\x03\x03"
            + random_bytes
            + bytes([len(session_id)])
            + session_id
            + cipher_suites
            + comp_methods
            + struct.pack(">H", len(extensions))
            + extensions
        )
        handshake = b"\x01" + len(hello_body).to_bytes(3, "big") + hello_body
        return b"\x16\x03\x01" + struct.pack(">H", len(handshake)) + handshake

    zero_record = _assemble(b"\x00" * 32, extensions_base)
    digest = bytearray(hmac.new(secret_key, zero_record, hashlib.sha256).digest())
    ts_bytes = struct.pack("<I", int(time.time()))
    for i in range(4):
        digest[28 + i] ^= ts_bytes[i]

    client_random = bytes(digest)
    return _assemble(client_random, extensions_base), client_random


async def _read_tls_record(reader: asyncio.StreamReader, timeout: float) -> Optional[Tuple[int, bytes]]:
    try:
        header = await asyncio.wait_for(reader.readexactly(5), timeout=timeout)
    except (asyncio.IncompleteReadError, asyncio.TimeoutError, OSError):
        return None
    content_type = header[0]
    length = struct.unpack(">H", header[3:5])[0]
    if length > 16640:
        return None
    try:
        payload = await asyncio.wait_for(reader.readexactly(length), timeout=timeout)
    except (asyncio.IncompleteReadError, asyncio.TimeoutError, OSError):
        return None
    return content_type, header + payload


def _verify_fake_tls_server_response(
    secret_key: bytes,
    client_random: bytes,
    server_records: bytes,
    server_random: bytes,
) -> bool:
    """Verify Fake-TLS server random HMAC matches our client_random + secret."""
    if len(server_random) != 32:
        return False
    zeroed = server_records.replace(server_random, b"\x00" * 32, 1)
    expected = hmac.new(secret_key, client_random + zeroed, hashlib.sha256).digest()
    return hmac.compare_digest(expected, server_random)


async def _probe_fake_tls(
    item: ProxyItem,
    secret_key: bytes,
    domain: str,
    timeout: float,
) -> Optional[float]:
    started = time.perf_counter()
    writer = None
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(item.server, item.port),
            timeout=timeout,
        )
        client_hello, client_random = _build_fake_tls_client_hello(secret_key, domain)
        writer.write(client_hello)
        await writer.drain()

        # Server must reply with TLS Handshake (0x16) ServerHello
        first = await _read_tls_record(reader, timeout=timeout)
        if first is None or first[0] != 0x16:
            return None

        first_type, first_record = first
        # Extract server_random from ServerHello (record_hdr=5, hs_hdr=4, version=2 => offset 11..43)
        if len(first_record) < 43 or first_record[5] != 0x02:
            return None
        server_random = first_record[11:43]
        combined = first_record

        # Check immediately (some servers send all in 1 record) or read remaining ChangeCipherSpec + AppData
        if _verify_fake_tls_server_response(secret_key, client_random, combined, server_random):
            return (time.perf_counter() - started) * 1000.0

        for _ in range(3):
            nxt = await _read_tls_record(reader, timeout=min(timeout, 2.0))
            if nxt is None:
                break
            combined += nxt[1]
            if _verify_fake_tls_server_response(secret_key, client_random, combined, server_random):
                return (time.perf_counter() - started) * 1000.0

        return None
    except (OSError, OverflowError, ValueError, asyncio.TimeoutError):
        return None
    finally:
        if writer is not None:
            try:
                writer.close()
            except Exception:
                pass


async def _probe_obfuscated_req_pq(
    item: ProxyItem,
    secret_key: bytes,
    *,
    padded: bool,
    timeout: float,
) -> Optional[float]:
    started = time.perf_counter()
    writer = None
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(item.server, item.port),
            timeout=timeout,
        )
        init_header, encryptor, decryptor = _build_obfuscated2_streams(
            secret_key,
            padded=padded,
            dc_id=2,
        )
        req_frame, req_nonce = _build_req_pq_multi_packet(padded=padded)
        writer.write(init_header + encryptor.update(req_frame))
        await writer.drain()

        # Require a REAL Telegram resPQ response echoing our exact 16-byte nonce!
        expected_marker = RES_PQ_BYTES + req_nonce
        decrypted = bytearray()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and len(decrypted) < 1024:
            remaining = max(0.1, deadline - time.monotonic())
            chunk = await asyncio.wait_for(reader.read(256), timeout=remaining)
            if not chunk:
                break
            decrypted.extend(decryptor.update(chunk))
            if expected_marker in decrypted:
                return (time.perf_counter() - started) * 1000.0
        return None
    except (OSError, OverflowError, ValueError, asyncio.TimeoutError):
        return None
    finally:
        if writer is not None:
            try:
                writer.close()
            except Exception:
                pass


async def probe_proxy(item: ProxyItem, timeout: float = 3.0) -> Optional[float]:
    """Verify proxy genuinely works with Telegram and return latency in ms, else None."""
    try:
        mode, secret_key, domain = parse_secret(item.secret)
    except Exception:
        return None

    if mode == "ee":
        return await _probe_fake_tls(item, secret_key, domain, timeout=timeout)
    return await _probe_obfuscated_req_pq(
        item,
        secret_key,
        padded=(mode == "dd"),
        timeout=timeout,
    )


async def check_proxies(
    items: Iterable[ProxyItem],
    *,
    timeout: float = 3.0,
    attempts: int = 2,
    concurrency: int = 120,
) -> Tuple[List[ProxyItem], List[ProxyItem], List[ProxyItem]]:
    """Probe proxies with real Telegram protocol verification.

    - active: passed all/majority of strict verification probes
    - unstable: passed at least 1 probe (not all)
    - dead: failed every probe (never returned valid Telegram resPQ / Fake-TLS HMAC)
    """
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
    active_threshold = (attempts // 2) + 1 if attempts >= 3 else attempts

    async def check_one(item: ProxyItem) -> ProxyItem:
        async with semaphore:
            results = []
            for _ in range(attempts):
                results.append(await probe_proxy(item, timeout=timeout))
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
        "Real MTProto verification complete: %d active, %d unstable, %d dead (total=%d).",
        len(active),
        len(unstable),
        len(dead),
        len(unique),
    )
    return active, unstable, dead
