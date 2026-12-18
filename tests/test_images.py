"""Unit tests for image caching, fallback placeholders, and URL preflight checks (Task 3)."""

from __future__ import annotations

import tempfile
import threading
import unittest
import urllib.error
from pathlib import Path

from kiosk.images import (
    DEFAULT_PLACEHOLDER_PATH,
    ImageCache,
    ImageResult,
    UrlCheckResult,
    preflight_urls,
)
from kiosk.loader import DEFAULT_CSV_PATH, load_exhibits
from kiosk.models import Exhibit

_FAKE_JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"


def _make_exhibit(
    uid: str = "co1",
    image: str = "51/341/thumb.jpg",
    image_url: str = "https://coimages.sciencemuseumgroup.org.uk/51/341/thumb.jpg",
) -> Exhibit:
    return Exhibit(
        uid=uid,
        identifier="1989-530",
        title="Sample Exhibit",
        description="Sample description.",
        category="Computing & Data Processing",
        object_names=("computer",),
        materials=("metal",),
        date="1968",
        places=("United Kingdom",),
        makers=("Ferranti Limited",),
        image=image,
        image_url=image_url,
        image_licence="CC BY-NC-SA 4.0",
        image_licence_url="https://creativecommons.org/licenses/by-nc-sa/4.0/",
        image_copyright="© Science Museum",
        image_credit="Science Museum Group",
    )


class TestImageCache(unittest.TestCase):
    """Offline tests for disk caching, deduplication, and error fallbacks."""

    def test_placeholder_asset_exists(self) -> None:
        self.assertTrue(DEFAULT_PLACEHOLDER_PATH.is_file())
        text = DEFAULT_PLACEHOLDER_PATH.read_text(encoding="utf-8")
        self.assertIn("Image currently unavailable", text)

    def test_downloads_caches_and_deduplicates_shared_image_urls(self) -> None:
        calls: list[str] = []

        def fake_opener(url: str, timeout: float) -> bytes:
            calls.append(url)
            return _FAKE_JPEG

        with tempfile.TemporaryDirectory() as tmpdir:
            cache = ImageCache(tmpdir, opener=fake_opener)
            try:
                exhibit_a = _make_exhibit(uid="co1")
                exhibit_b = _make_exhibit(uid="co2")

                first = cache.get_image(exhibit_a)
                self.assertEqual(first.source, "network")
                self.assertFalse(first.is_placeholder)
                self.assertTrue(first.path.is_file())
                self.assertEqual(first.path.read_bytes(), _FAKE_JPEG)

                # Second exhibit sharing the same image path hits disk cache with zero network call.
                second = cache.get_image(exhibit_b)
                self.assertEqual(second.source, "cache")
                self.assertFalse(second.is_placeholder)
                self.assertEqual(second.path, first.path)
                self.assertEqual(len(calls), 1)
            finally:
                cache.close()

    def test_path_traversal_stays_inside_cache_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            cache = ImageCache(tmpdir, opener=lambda url, t: _FAKE_JPEG)
            try:
                sneaky = _make_exhibit(image="../../etc/passwd")
                target = cache.cache_path_for(sneaky)
                self.assertEqual(target.parent, Path(tmpdir).resolve())
                self.assertTrue(target.name.endswith(".jpg"))
            finally:
                cache.close()

    def test_offline_and_http_errors_fall_back_to_placeholder(self) -> None:
        def failing_opener(url: str, timeout: float) -> bytes:
            raise urllib.error.URLError("offline")

        with tempfile.TemporaryDirectory() as tmpdir:
            cache = ImageCache(tmpdir, opener=failing_opener)
            try:
                exhibit = _make_exhibit()
                result = cache.get_image(exhibit)
                self.assertTrue(result.is_placeholder)
                self.assertEqual(result.source, "placeholder")
                self.assertEqual(result.path, DEFAULT_PLACEHOLDER_PATH)
                self.assertIn("offline", result.error or "")
                self.assertFalse(cache.is_cached(exhibit))
            finally:
                cache.close()

    def test_non_image_payload_not_cached(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            cache = ImageCache(
                tmpdir, opener=lambda url, t: b"<html>Not Found</html>"
            )
            try:
                exhibit = _make_exhibit()
                result = cache.get_image(exhibit)
                self.assertTrue(result.is_placeholder)
                self.assertEqual(result.source, "placeholder")
                self.assertFalse(cache.is_cached(exhibit))
            finally:
                cache.close()

    def test_fetch_if_missing_false_returns_placeholder(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            cache = ImageCache(tmpdir, opener=lambda url, t: _FAKE_JPEG)
            try:
                result = cache.get_image(_make_exhibit(), fetch_if_missing=False)
                self.assertTrue(result.is_placeholder)
                self.assertEqual(result.source, "placeholder")
            finally:
                cache.close()

    def test_async_fetch_invokes_callback(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            cache = ImageCache(tmpdir, opener=lambda url, t: _FAKE_JPEG)
            try:
                done_event = threading.Event()
                captured: list[ImageResult] = []

                def on_done(res: ImageResult) -> None:
                    captured.append(res)
                    done_event.set()

                future = cache.get_image_async(_make_exhibit(), callback=on_done)
                res = future.result(timeout=2)
                self.assertTrue(done_event.wait(timeout=2))
                self.assertEqual(res.source, "network")
                self.assertEqual(captured[0], res)
            finally:
                cache.close()

    def test_prefetch_counts_deduplicated_real_dataset_slice(self) -> None:
        exhibits = load_exhibits(DEFAULT_CSV_PATH)
        # Include records known to share URLs by testing full list with fake opener
        requested: list[str] = []
        lock = threading.Lock()

        def fake_opener(url: str, timeout: float) -> bytes:
            with lock:
                requested.append(url)
            if "1956_0152" in url:
                raise TimeoutError("simulated timeout")
            return _FAKE_JPEG

        with tempfile.TemporaryDirectory() as tmpdir:
            cache = ImageCache(tmpdir, opener=fake_opener)
            try:
                summary = cache.prefetch(exhibits, max_workers=4, limit=50)
                self.assertEqual(summary.total_exhibits, 1089)
                self.assertEqual(summary.unique_urls, 50)
                self.assertEqual(
                    summary.already_cached + summary.downloaded + summary.failed, 50
                )
                self.assertEqual(len(requested), 50)

                # Second pass hits disk cache for all downloaded items
                summary2 = cache.prefetch(exhibits, max_workers=4, limit=50)
                self.assertEqual(summary2.already_cached, summary.downloaded)
            finally:
                cache.close()


class TestPreflightUrls(unittest.TestCase):
    """Tests for preflight URL checking."""

    def test_preflight_deduplicates_and_reports_failures(self) -> None:
        exhibits = [
            _make_exhibit(uid="co1", image="a.jpg", image_url="https://example.org/a.jpg"),
            _make_exhibit(uid="co2", image="a.jpg", image_url="https://example.org/a.jpg"),
            _make_exhibit(uid="co3", image="b.jpg", image_url="https://example.org/b.jpg"),
        ]

        def fake_checker(url: str, timeout: float) -> UrlCheckResult:
            if url.endswith("b.jpg"):
                return UrlCheckResult(url=url, ok=False, status_code=404, error="HTTP 404")
            return UrlCheckResult(
                url=url, ok=True, status_code=200, content_type="image/jpeg"
            )

        report = preflight_urls(exhibits, checker=fake_checker)
        self.assertEqual(report.checked, 2)
        self.assertEqual(report.ok_count, 1)
        self.assertEqual(report.failed_count, 1)
        self.assertEqual(report.failures[0].url, "https://example.org/b.jpg")


if __name__ == "__main__":
    unittest.main()
