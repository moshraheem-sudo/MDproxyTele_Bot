"""Run-state persistence: writes last_run.json and prunes active_proxies.txt to active-only."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from bot.parser import ProxyItem

logger = logging.getLogger(__name__)


class RunStateStorage:
    def __init__(self, path: Path, active_list_path: Optional[Path] = None):
        self.path = path
        self.active_list_path = active_list_path or path.parent / "active_proxies.txt"

    def load_last_published_keys(self) -> set[tuple[str, int]]:
        """Return (server, port) pairs published in the previous run."""
        if not self.path.exists():
            return set()
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return set()
        keys: set[tuple[str, int]] = set()
        for entry in data.get("published_proxies", []):
            server = str(entry.get("server", "")).strip().lower()
            try:
                port = int(entry.get("port", 0))
            except (TypeError, ValueError):
                continue
            if server and port > 0:
                keys.add((server, port))
        return keys

    def save_run(
        self,
        *,
        candidates_found: int,
        active_count: int,
        unstable_count: int,
        dead_count: int,
        published_items: List[ProxyItem],
        active_items: Optional[List[ProxyItem]] = None,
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

        if active_items is not None:
            lines = [item.tg_url for item in active_items]
            content = ("\n".join(lines) + "\n") if lines else ""
            self.active_list_path.write_text(content, encoding="utf-8")
            logger.info(
                "Updated %s with %d verified active proxies (all dead/unstable pruned).",
                self.active_list_path,
                len(lines),
            )
