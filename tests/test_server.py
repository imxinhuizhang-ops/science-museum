"""Unit and integration tests for presenter, analytics, and kiosk HTTP server."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from kiosk.analytics import AnalyticsTracker
from kiosk.index import CollectionIndex
from kiosk.loader import DEFAULT_CSV_PATH, load_exhibits
from kiosk.presenter import format_exhibit_detail, format_exhibit_summary
from kiosk.server import KioskHTTPServer, create_app_state

_FAKE_JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"


class TestPresenter(unittest.TestCase):
    """Tests for presenter formatting across real dataset edge cases."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.exhibits = load_exhibits(DEFAULT_CSV_PATH)
        cls.index = CollectionIndex(cls.exhibits)

    def test_complete_exhibit_and_missing_optional_fields(self) -> None:
        cdc = self.index.get_by_uid("co62625")
        assert cdc is not None
        summary = format_exhibit_summary(cdc, self.index)
        self.assertEqual(summary["caption_line_1"], "1989-530 · Super Computer")
        self.assertIn("CC BY-NC-SA 4.0", summary["caption_line_2"])

        # co62963 has empty date, place, material
        creed = self.index.get_by_uid("co62963")
        assert creed is not None
        creed_detail = format_exhibit_detail(creed, self.index)
        self.assertIsNone(creed_detail["date"])
        self.assertEqual(creed_detail["places"], [])
        self.assertEqual(creed_detail["materials"], [])
        self.assertEqual(creed_detail["makers"], ["Creed and Company Limited"])

    def test_missing_rights_and_unknown_placeholders(self) -> None:
        ipod = self.index.get_by_uid("co8190563")
        assert ipod is not None
        detail = format_exhibit_detail(ipod, self.index)
        self.assertFalse(detail["has_complete_rights"])
        self.assertEqual(
            detail["caption_line_2"], "Rights details in Science Museum Group records"
        )

        calc = self.index.get_by_uid("co8405007")
        assert calc is not None
        calc_detail = format_exhibit_detail(calc, self.index)
        self.assertEqual(calc_detail["places"], [])
        self.assertEqual(calc_detail["makers"], [])

    def test_long_description_truncated_for_slide_view(self) -> None:
        long_item = max(self.exhibits, key=lambda e: len(e.description))
        summary = format_exhibit_summary(long_item, self.index)
        self.assertTrue(summary["has_long_description"])
        self.assertTrue(summary["short_description"].endswith("..."))
        detail = format_exhibit_detail(long_item, self.index)
        self.assertEqual(detail["description"], long_item.description)


class TestAnalyticsTracker(unittest.TestCase):
    """Tests for thread-safe JSON analytics persistence."""

    def test_records_persists_and_rejects_invalid_events(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "analytics.json"
            tracker = AnalyticsTracker(path)
            tracker.record_event("collection_opened", "theme:pioneers")
            tracker.record_event("exhibit_viewed", "co62625")
            tracker.record_event("idle_reset")

            reloaded = AnalyticsTracker(path)
            snap = reloaded.snapshot()
            self.assertEqual(snap["totals"]["collection_opened"], 1)
            self.assertEqual(snap["totals"]["exhibit_viewed"], 1)
            self.assertEqual(snap["totals"]["idle_reset"], 1)
            self.assertEqual(snap["collections"]["theme:pioneers"], 1)
            self.assertEqual(snap["exhibits"]["co62625"], 1)

            with self.assertRaises(ValueError):
                tracker.record_event("not_a_valid_event")


class TestKioskHTTPServer(unittest.TestCase):
    """End-to-end HTTP integration tests against an ephemeral localhost server."""

    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        tmp_path = Path(self.tmpdir.name)
        self.fail_images = False

        def fake_opener(url: str, timeout: float) -> bytes:
            if self.fail_images:
                raise urllib.error.URLError("offline")
            return _FAKE_JPEG

        self.state = create_app_state(
            csv_path=DEFAULT_CSV_PATH,
            cache_dir=tmp_path / "images",
            analytics_path=tmp_path / "analytics.json",
            idle_timeout_seconds=60,
            image_opener=fake_opener,
        )
        self.server = KioskHTTPServer(("127.0.0.1", 0), self.state)
        port = self.server.server_address[1]
        self.base_url = f"http://127.0.0.1:{port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.state.image_cache.close()
        self.tmpdir.cleanup()

    def _get(self, path: str) -> tuple[int, dict[str, str], bytes]:
        with urllib.request.urlopen(f"{self.base_url}{path}") as resp:
            return resp.status, dict(resp.headers), resp.read()

    def _get_json(self, path: str) -> dict:
        _, _, body = self._get(path)
        return json.loads(body.decode("utf-8"))

    def test_serves_html_and_static_assets_and_blocks_traversal(self) -> None:
        status, headers, html = self._get("/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["Content-Type"])
        text = html.decode("utf-8")
        self.assertIn("Choose topic", text)
        self.assertIn("Large text", text)
        self.assertIn("Touch", text)

        css_status, _, _ = self._get("/static/styles.css")
        js_status, _, _ = self._get("/static/app.js")
        self.assertEqual(css_status, 200)
        self.assertEqual(js_status, 200)

        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._get("/static/../loader.py")
        self.assertEqual(ctx.exception.code, 404)
        ctx.exception.close()

    def test_config_and_collections_endpoints(self) -> None:
        cfg = self._get_json("/api/config")
        self.assertEqual(cfg["total_exhibits"], 1089)
        self.assertEqual(cfg["idle_timeout_seconds"], 60)
        self.assertGreaterEqual(len(cfg["attract_slides"]), 4)

        cols = self._get_json("/api/collections")
        self.assertEqual(len(cols["themes"]), 6)
        self.assertGreater(len(cols["object_types"]), 10)
        self.assertEqual(len(cols["eras"]), 6)
        self.assertGreater(len(cols["makers"]), 5)

    def test_collection_query_highlights_all_and_empty_results(self) -> None:
        highlights = self._get_json("/api/collection?kind=theme&key=pioneers&mode=highlights")
        self.assertEqual(len(highlights["exhibits"]), 8)
        self.assertEqual(highlights["collection"]["total_in_collection"], 230)

        all_pioneers = self._get_json("/api/collection?kind=theme&key=pioneers&mode=all")
        self.assertEqual(len(all_pioneers["exhibits"]), 230)

        empty = self._get_json("/api/collection?kind=theme&key=unknown-topic")
        self.assertEqual(empty["exhibits"], [])

    def test_exhibit_detail_surprise_and_404(self) -> None:
        detail = self._get_json("/api/exhibit/co62625")
        self.assertEqual(detail["identifier"], "1989-530")
        self.assertIn("Control Data Limited", detail["makers"])

        surprise = self._get_json("/api/surprise")
        self.assertTrue(surprise["uid"])

        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._get("/api/exhibit/does-not-exist")
        self.assertEqual(ctx.exception.code, 404)
        ctx.exception.close()

    def test_image_endpoint_serves_cached_jpeg_and_placeholder_fallback(self) -> None:
        status, headers, body = self._get("/api/image/co62625")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "image/jpeg")
        self.assertEqual(headers["X-Image-Placeholder"], "false")
        self.assertEqual(body, _FAKE_JPEG)

        # Offline fallback on an uncached exhibit serves placeholder.svg cleanly
        self.fail_images = True
        status2, headers2, body2 = self._get("/api/image/co62963")
        self.assertEqual(status2, 200)
        self.assertEqual(headers2["Content-Type"], "image/svg+xml")
        self.assertEqual(headers2["X-Image-Placeholder"], "true")
        self.assertIn(b"Image currently unavailable", body2)

    def test_analytics_post_and_validation(self) -> None:
        req = urllib.request.Request(
            f"{self.base_url}/api/analytics",
            data=json.dumps({"event": "touch_zoom", "key": "co62625"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req) as resp:
            self.assertEqual(resp.status, 200)
            snap = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(snap["totals"]["touch_zoom"], 1)
        self.assertEqual(snap["exhibits"]["co62625"], 1)

        bad_req = urllib.request.Request(
            f"{self.base_url}/api/analytics",
            data=json.dumps({"event": "invalid"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(bad_req)
        self.assertEqual(ctx.exception.code, 400)
        ctx.exception.close()


if __name__ == "__main__":
    unittest.main()
