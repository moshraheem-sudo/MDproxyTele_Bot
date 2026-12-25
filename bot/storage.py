"""Lightweight run-state persistence for observability (does not block repeats)."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import List

from bot.parser import ProxyItem

logger = logging.getLogger(__name__)


class RunStateStorage:
    def __init__(self, path: Path):
        self.path = path

    def save_run(
        self,
        *,
        candidates_found: int,
        active_count: int,
        unstable_count: int,
        dead_count: int,
        published_items: List[ProxyItem],
    ) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "last_run_at": datetime.now(timezone.utc).isoformat(),
            "candidates_found": candidates_found,
            "active_count": active_count,
            "unstable_count": unstable_count,
            "dead_count": dead_count,
            "published_count": len(published_items),
            "published_proxies": [
                {
                    "server": item.server,
                    "port": item.port,
                    "status": item.status,
                    "successes": item.successes,
                    "attempts": item.attempts,
                    "latency_ms": item.latency_ms,
                    "source": item.source_name,
                }
                for item in published_items
            ],
        }
        self.path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        logger.info("Saved run state to %s", self.path)
