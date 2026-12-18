"""Stdlib HTTP server and JSON/image API for the Science Museum kiosk."""

from __future__ import annotations

import argparse
import json
import mimetypes
import urllib.parse
import webbrowser
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from kiosk.analytics import AnalyticsTracker, DEFAULT_ANALYTICS_PATH
from kiosk.images import DEFAULT_CACHE_DIR, ImageCache
from kiosk.index import (
    ERA_DEFINITIONS,
    CollectionIndex,
    exhibit_maker_groups,
    has_complete_image_rights,
)
from kiosk.loader import DEFAULT_CSV_PATH, load_exhibits
from kiosk.presenter import (
    format_collection_summary,
    format_exhibit_detail,
    format_exhibit_summary,
)

WEB_DIR = Path(__file__).resolve().parent / "web"


@dataclass
class KioskAppState:
    """Shared read-mostly application state attached to the HTTP server."""

    index: CollectionIndex
    image_cache: ImageCache
    analytics: AnalyticsTracker
    idle_timeout_seconds: int = 75
    web_dir: Path = WEB_DIR

    def attract_slides(self, limit: int = 6) -> list[dict[str, Any]]:
        """Select a visually varied set of exhibits for the idle Attract Loop."""
        chosen: list[dict[str, Any]] = []
        seen_uids: set[str] = set()
        for theme_key in (
            "pioneers",
            "pocket-power",
            "home-computing",
            "surprising-computing",
            "made-in-britain",
        ):
            for exhibit in self.index.curated_highlights(
                "theme", theme_key, limit=2, require_complete_rights=True
            ):
                if exhibit.uid in seen_uids:
                    continue
                seen_uids.add(exhibit.uid)
                chosen.append(format_exhibit_summary(exhibit, self.index))
                if len(chosen) >= limit:
                    return chosen
        return chosen


def create_app_state(
    *,
    csv_path: str | Path = DEFAULT_CSV_PATH,
    cache_dir: str | Path = DEFAULT_CACHE_DIR,
    analytics_path: str | Path = DEFAULT_ANALYTICS_PATH,
    idle_timeout_seconds: int = 75,
    image_opener: Any = None,
) -> KioskAppState:
    """Build KioskAppState from CSV, disk cache, and analytics tracker."""
    exhibits = load_exhibits(csv_path)
    index = CollectionIndex(exhibits, min_object_type_count=10)
    image_cache = ImageCache(cache_dir, opener=image_opener)
    analytics = AnalyticsTracker(analytics_path)
    return KioskAppState(
        index=index,
        image_cache=image_cache,
        analytics=analytics,
        idle_timeout_seconds=idle_timeout_seconds,
    )


class KioskHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer carrying shared KioskAppState."""

    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        state: KioskAppState,
    ) -> None:
        self.state = state
        super().__init__(server_address, KioskRequestHandler)


class KioskRequestHandler(BaseHTTPRequestHandler):
    """HTTP request handler serving static kiosk assets and JSON/image APIs."""

    server: KioskHTTPServer

    def log_message(self, format: str, *args: object) -> None:
        # Suppress noisy per-request stderr logs during tests and kiosk operation.
        return

    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/" or path == "/index.html":
            self._serve_web_file("index.html")
            return
        if path.startswith("/static/"):
            rel = path.removeprefix("/static/")
            self._serve_web_file(rel)
            return
        if path == "/api/config":
            self._handle_config()
            return
        if path == "/api/collections":
            self._handle_collections()
            return
        if path == "/api/collection":
            query = urllib.parse.parse_qs(parsed.query)
            self._handle_collection_query(query)
            return
        if path == "/api/surprise":
            self._handle_surprise()
            return
        if path == "/api/analytics":
            self._send_json(HTTPStatus.OK, self.server.state.analytics.snapshot())
            return
        if path.startswith("/api/exhibit/"):
            uid = urllib.parse.unquote(path.removeprefix("/api/exhibit/")).strip("/")
            self._handle_exhibit_detail(uid)
            return
        if path.startswith("/api/image/"):
            uid = urllib.parse.unquote(path.removeprefix("/api/image/")).strip("/")
            self._handle_exhibit_image(uid)
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Not found: {path}"})

    def do_POST(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path != "/api/analytics":
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            return

        length_raw = self.headers.get("Content-Length", "0")
        try:
            length = int(length_raw)
        except ValueError:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid Content-Length"})
            return
        if length <= 0 or length > 16_384:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid payload size"})
            return

        body = self.rfile.read(length)
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Malformed JSON"})
            return
        if not isinstance(payload, dict):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Expected JSON object"})
            return

        event = payload.get("event")
        key = payload.get("key")
        if not isinstance(event, str):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Missing 'event' string"})
            return
        if key is not None and not isinstance(key, str):
            key = str(key)

        try:
            snapshot = self.server.state.analytics.record_event(event, key)
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return
        self._send_json(HTTPStatus.OK, snapshot)

    def _serve_web_file(self, rel_path: str) -> None:
        web_root = self.server.state.web_dir.resolve()
        candidate = (web_root / rel_path).resolve()
        try:
            candidate.relative_to(web_root)
        except ValueError:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Invalid asset path"})
            return

        if not candidate.is_file():
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Asset not found"})
            return

        content_type, _ = mimetypes.guess_type(str(candidate))
        data = candidate.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header(
            "Content-Type",
            f"{content_type or 'application/octet-stream'}; charset=utf-8"
            if (content_type or "").startswith("text/") or content_type == "application/javascript"
            else (content_type or "application/octet-stream"),
        )
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _handle_config(self) -> None:
        state = self.server.state
        self._send_json(
            HTTPStatus.OK,
            {
                "gallery_title": "Information Age · Computing & Data Processing",
                "total_exhibits": state.index.total_count,
                "idle_timeout_seconds": state.idle_timeout_seconds,
                "attract_slides": state.attract_slides(),
            },
        )

    def _handle_collections(self) -> None:
        state = self.server.state
        idx = state.index
        self._send_json(
            HTTPStatus.OK,
            {
                "themes": [format_collection_summary(s, idx) for s in idx.curated_themes()],
                "object_types": [
                    format_collection_summary(s, idx)
                    for s in idx.object_type_collections(include_other=True)
                ],
                "eras": [format_collection_summary(s, idx) for s in idx.era_collections()],
                "makers": [
                    format_collection_summary(s, idx)
                    for s in idx.maker_collections(min_count=10)
                ],
            },
        )

    def _find_collection_meta(self, kind: str, key: str) -> dict[str, Any]:
        idx = self.server.state.index
        pools = {
            "theme": idx.curated_themes(),
            "all": idx.curated_themes(),
            "object_type": idx.object_type_collections(include_other=True),
            "era": idx.era_collections(),
            "maker": idx.maker_collections(min_count=1),
        }
        for summary in pools.get(kind, ()):
            if summary.key == key or (kind == "all" and summary.key == "all"):
                return {
                    "kind": summary.kind,
                    "key": summary.key,
                    "label": summary.label,
                    "subtitle": summary.subtitle,
                }
        return {
            "kind": kind,
            "key": key,
            "label": key.replace("-", " ").title() if key else "Collection",
            "subtitle": "",
        }

    def _handle_collection_query(self, query: dict[str, list[str]]) -> None:
        state = self.server.state
        idx = state.index
        kind = (query.get("kind") or ["theme"])[0].strip().lower()
        key = (query.get("key") or ["all"])[0].strip()
        mode = (query.get("mode") or ["all"])[0].strip().lower()
        era_filter = (query.get("era") or [""])[0].strip() or None
        maker_filter = (query.get("maker") or [""])[0].strip() or None
        exclude_unlicensed = (query.get("exclude_unlicensed") or ["0"])[0] == "1"

        base_items = idx.get_exhibits(kind, key)
        if exclude_unlicensed:
            base_items = [e for e in base_items if has_complete_image_rights(e)]

        if mode == "highlights" and not era_filter and not maker_filter:
            selected = idx.curated_highlights(
                kind,
                key,
                limit=8,
                require_complete_rights=exclude_unlicensed,
            )
        else:
            selected = idx.filter_exhibits(
                base_items,
                era_key=era_filter,
                maker_group=maker_filter,
                require_complete_rights=exclude_unlicensed,
            )

        # Build available tap-only facet counts from the unfiltered collection.
        era_counts: dict[str, int] = {}
        maker_counts: dict[str, int] = {}
        for exhibit in base_items:
            era_k = idx.era_for(exhibit)
            era_counts[era_k] = era_counts.get(era_k, 0) + 1
            for group in exhibit_maker_groups(exhibit):
                maker_counts[group] = maker_counts.get(group, 0) + 1

        available_eras = [
            {"key": ek, "label": elabel, "count": era_counts[ek]}
            for ek, elabel, _, _, _ in ERA_DEFINITIONS
            if ek in era_counts
        ]
        available_makers = [
            {"key": mk, "label": mk, "count": cnt}
            for mk, cnt in sorted(
                maker_counts.items(), key=lambda item: (-item[1], item[0].lower())
            )[:12]
        ]

        meta = self._find_collection_meta(kind, key)
        meta["total_in_collection"] = len(base_items)

        self._send_json(
            HTTPStatus.OK,
            {
                "collection": meta,
                "mode": mode,
                "exhibits": [format_exhibit_summary(e, idx) for e in selected],
                "available_eras": available_eras,
                "available_makers": available_makers,
            },
        )

    def _handle_exhibit_detail(self, uid: str) -> None:
        state = self.server.state
        exhibit = state.index.get_by_uid(uid)
        if exhibit is None:
            self._send_json(
                HTTPStatus.NOT_FOUND, {"error": f"Unknown exhibit uid: {uid}"}
            )
            return
        self._send_json(
            HTTPStatus.OK, format_exhibit_detail(exhibit, state.index)
        )

    def _handle_surprise(self) -> None:
        state = self.server.state
        exhibit = state.index.surprise_exhibit(require_complete_rights=True)
        if exhibit is None:
            self._send_json(
                HTTPStatus.NOT_FOUND, {"error": "No exhibits available"}
            )
            return
        state.analytics.record_event("surprise_tap", exhibit.uid)
        self._send_json(
            HTTPStatus.OK, format_exhibit_detail(exhibit, state.index)
        )

    def _handle_exhibit_image(self, uid: str) -> None:
        state = self.server.state
        exhibit = state.index.get_by_uid(uid)
        if exhibit is None:
            self._send_json(
                HTTPStatus.NOT_FOUND, {"error": f"Unknown exhibit uid: {uid}"}
            )
            return

        result = state.image_cache.get_image(exhibit, fetch_if_missing=True)
        data = result.path.read_bytes()
        content_type = (
            "image/svg+xml"
            if result.path.suffix.lower() == ".svg"
            else "image/jpeg"
        )
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header(
            "X-Image-Placeholder", "true" if result.is_placeholder else "false"
        )
        self.send_header("X-Image-Source", result.source)
        self.send_header("Cache-Control", "public, max-age=86400")
        self.end_headers()
        self.wfile.write(data)

    def _send_json(self, status: HTTPStatus, payload: dict[str, Any]) -> None:
        encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)


def run_server(
    *,
    host: str = "127.0.0.1",
    port: int = 8000,
    idle_timeout_seconds: int = 75,
    open_browser: bool = False,
) -> None:
    """Start the kiosk HTTP server until interrupted."""
    state = create_app_state(idle_timeout_seconds=idle_timeout_seconds)
    server = KioskHTTPServer((host, port), state)
    url = f"http://{host}:{server.server_address[1]}/"
    print(f"Science Museum Kiosk running at {url} ({state.index.total_count} exhibits)")
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        state.image_cache.close()


def _main() -> int:
    parser = argparse.ArgumentParser(
        description="Run the Science Museum Group interactive kiosk web server."
    )
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="Port (default: 8000)")
    parser.add_argument(
        "--idle-timeout",
        type=int,
        default=75,
        help="Idle reset timeout in seconds (default: 75)",
    )
    parser.add_argument(
        "--open",
        action="store_true",
        help="Open the kiosk URL in the default browser on startup.",
    )
    args = parser.parse_args()
    run_server(
        host=args.host,
        port=args.port,
        idle_timeout_seconds=args.idle_timeout,
        open_browser=args.open,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
