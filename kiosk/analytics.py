"""Lightweight anonymous tap and session analytics for the gallery kiosk."""

from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Any

DEFAULT_ANALYTICS_PATH = (
    Path(__file__).resolve().parent.parent / "cache" / "analytics.json"
)

ALLOWED_EVENT_TYPES = frozenset(
    {
        "collection_opened",
        "exhibit_viewed",
        "touch_zoom",
        "surprise_tap",
        "large_text_toggle",
        "idle_reset",
    }
)


class AnalyticsTracker:
    """Thread-safe JSON counter storing anonymous visitor interaction metrics."""

    def __init__(self, path: str | Path = DEFAULT_ANALYTICS_PATH) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()
        self._data = self._load()

    def _empty_state(self) -> dict[str, Any]:
        return {
            "totals": {event: 0 for event in sorted(ALLOWED_EVENT_TYPES)},
            "collections": {},
            "exhibits": {},
        }

    def _load(self) -> dict[str, Any]:
        if not self.path.is_file():
            return self._empty_state()
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            state = self._empty_state()
            if isinstance(raw, dict):
                for event in ALLOWED_EVENT_TYPES:
                    val = raw.get("totals", {}).get(event, 0)
                    if isinstance(val, int) and val >= 0:
                        state["totals"][event] = val
                for bucket in ("collections", "exhibits"):
                    src = raw.get(bucket, {})
                    if isinstance(src, dict):
                        state[bucket] = {
                            str(k): int(v)
                            for k, v in src.items()
                            if isinstance(v, int) and v >= 0
                        }
            return state
        except (OSError, ValueError, TypeError):
            return self._empty_state()

    def record_event(self, event_type: str, key: str | None = None) -> dict[str, Any]:
        """Increment a valid event counter and persist to disk."""
        if event_type not in ALLOWED_EVENT_TYPES:
            raise ValueError(f"Unsupported analytics event: {event_type!r}")

        with self._lock:
            self._data["totals"][event_type] += 1
            if key:
                clean_key = key.strip()
                if clean_key:
                    if event_type == "collection_opened":
                        cols = self._data["collections"]
                        cols[clean_key] = cols.get(clean_key, 0) + 1
                    elif event_type in {"exhibit_viewed", "touch_zoom"}:
                        exs = self._data["exhibits"]
                        exs[clean_key] = exs.get(clean_key, 0) + 1
            self._save()
            return self._snapshot_unlocked()

    def snapshot(self) -> dict[str, Any]:
        """Return a deep copy of current analytics counts."""
        with self._lock:
            return self._snapshot_unlocked()

    def _snapshot_unlocked(self) -> dict[str, Any]:
        return {
            "totals": dict(self._data["totals"]),
            "collections": dict(self._data["collections"]),
            "exhibits": dict(self._data["exhibits"]),
        }

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            dir=self.path.parent, prefix=".analytics_", suffix=".tmp"
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(self._data, handle, indent=2, sort_keys=True)
            os.replace(tmp_name, self.path)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise
