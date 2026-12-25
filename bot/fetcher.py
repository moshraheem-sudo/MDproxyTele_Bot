"""HTTP fetching helpers for pulling proxy feeds from GitHub raw URLs."""

from __future__ import annotations

import logging
from typing import Optional

import requests

logger = logging.getLogger(__name__)


def create_http_session(user_agent: str) -> requests.Session:
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": user_agent,
            "Accept": "text/plain,application/json,text/html;q=0.9,*/*;q=0.8",
            "Connection": "close",
        }
    )
    return session


def fetch_url(session: requests.Session, url: str, timeout: int = 20) -> Optional[str]:
    try:
        resp = session.get(url, timeout=timeout)
        if resp.status_code == 200 and resp.text:
            return resp.text
        logger.warning("Unexpected HTTP %s when fetching %s", resp.status_code, url)
    except requests.RequestException as exc:
        logger.warning("Failed to fetch %s: %s", url, exc)
    return None
