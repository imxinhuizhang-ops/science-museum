"""Image fetching, deduplicated local disk caching, and URL preflight checks."""

from __future__ import annotations

import argparse
import hashlib
import os
import tempfile
import threading
import urllib.error
import urllib.request
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

from kiosk.loader import load_exhibits
from kiosk.models import Exhibit

DEFAULT_CACHE_DIR = Path(__file__).resolve().parent.parent / "cache" / "images"
DEFAULT_PLACEHOLDER_PATH = (
    Path(__file__).resolve().parent / "assets" / "placeholder.svg"
)
_USER_AGENT = "ScienceMuseumKiosk/1.0 (+https://www.sciencemuseumgroup.org.uk)"


@dataclass(frozen=True, slots=True)
class ImageResult:
    """Result of resolving an exhibit photograph via cache or network."""

    path: Path
    is_placeholder: bool
    source: str  # "cache", "network", or "placeholder"
    error: str | None = None


@dataclass(frozen=True, slots=True)
class PrefetchSummary:
    """Summary returned after pre-downloading exhibit thumbnails."""

    total_exhibits: int
    unique_urls: int
    already_cached: int
    downloaded: int
    failed: int
    failures: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class UrlCheckResult:
    """Status of a single remote image URL check."""

    url: str
    ok: bool
    status_code: int | None = None
    content_type: str | None = None
    content_length: int | None = None
    error: str | None = None


@dataclass(frozen=True, slots=True)
class PreflightReport:
    """Aggregate report from checking remote image URLs."""

    checked: int
    ok_count: int
    failed_count: int
    failures: tuple[UrlCheckResult, ...]


def _looks_like_image_bytes(data: bytes) -> bool:
    """Validate common raster image magic headers to avoid caching HTML error pages."""
    return (
        data.startswith(b"\xff\xd8\xff")  # JPEG
        or data.startswith(b"\x89PNG\r\n\x1a\n")  # PNG
        or data.startswith(b"GIF87a")
        or data.startswith(b"GIF89a")
        or (data.startswith(b"RIFF") and data[8:12] == b"WEBP")
    )


def _default_opener(url: str, timeout: float) -> bytes:
    """Fetch raw bytes for an image URL with a kiosk User-Agent header."""
    request = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def _default_head_or_get(url: str, timeout: float) -> UrlCheckResult:
    """Check whether a remote URL serves an image without saving it to disk."""
    for method in ("HEAD", "GET"):
        request = urllib.request.Request(
            url,
            method=method,
            headers={"User-Agent": _USER_AGENT},
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                status = getattr(response, "status", 200)
                ctype = response.headers.get("Content-Type")
                clen_raw = response.headers.get("Content-Length")
                clen = int(clen_raw) if clen_raw and clen_raw.isdigit() else None
                is_image_type = ctype is None or ctype.lower().startswith("image/")
                if method == "GET":
                    sample = response.read(16)
                    if not is_image_type or (sample and not _looks_like_image_bytes(sample)):
                        return UrlCheckResult(
                            url=url,
                            ok=False,
                            status_code=status,
                            content_type=ctype,
                            content_length=clen,
                            error="Response is not a valid image",
                        )
                elif not is_image_type:
                    return UrlCheckResult(
                        url=url,
                        ok=False,
                        status_code=status,
                        content_type=ctype,
                        content_length=clen,
                        error=f"Unexpected Content-Type: {ctype}",
                    )
                return UrlCheckResult(
                    url=url,
                    ok=200 <= status < 400,
                    status_code=status,
                    content_type=ctype,
                    content_length=clen,
                )
        except urllib.error.HTTPError as exc:
            if method == "HEAD" and exc.code == 405:
                continue
            return UrlCheckResult(
                url=url,
                ok=False,
                status_code=exc.code,
                error=f"HTTP {exc.code}: {exc.reason}",
            )
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            return UrlCheckResult(url=url, ok=False, error=str(exc))
    return UrlCheckResult(url=url, ok=False, error="Unable to check URL")


class ImageCache:
    """Thread-safe, deduplicated local disk cache for exhibit thumbnails."""

    def __init__(
        self,
        cache_dir: str | Path = DEFAULT_CACHE_DIR,
        *,
        timeout: float = 5.0,
        opener: Callable[[str, float], bytes] | None = None,
        placeholder_path: str | Path = DEFAULT_PLACEHOLDER_PATH,
    ) -> None:
        self.cache_dir = Path(cache_dir).resolve()
        self.timeout = timeout
        self._opener = opener if opener is not None else _default_opener
        self.placeholder_path = Path(placeholder_path)
        self._lock_guard = threading.Lock()
        self._path_locks: dict[Path, threading.Lock] = {}
        self._executor: ThreadPoolExecutor | None = None

    def _lock_for(self, path: Path) -> threading.Lock:
        with self._lock_guard:
            lock = self._path_locks.get(path)
            if lock is None:
                lock = threading.Lock()
                self._path_locks[path] = lock
            return lock

    def cache_path_for(self, exhibit: Exhibit) -> Path:
        """Return a safe, deduplicated local path keyed by the exhibit image path."""
        rel = exhibit.image.strip().lstrip("/\\")
        if rel:
            candidate = (self.cache_dir / rel).resolve()
            try:
                candidate.relative_to(self.cache_dir)
                return candidate
            except ValueError:
                pass
        digest = hashlib.sha256(exhibit.image_url.encode("utf-8")).hexdigest()[:24]
        return self.cache_dir / f"{digest}.jpg"

    def is_cached(self, exhibit: Exhibit) -> bool:
        """Return True if a non-empty cached image file already exists on disk."""
        path = self.cache_path_for(exhibit)
        return path.is_file() and path.stat().st_size > 0

    def get_image(
        self,
        exhibit: Exhibit,
        *,
        fetch_if_missing: bool = True,
    ) -> ImageResult:
        """Return cached image path, download it if missing, or fall back to placeholder."""
        target = self.cache_path_for(exhibit)
        if target.is_file() and target.stat().st_size > 0:
            return ImageResult(path=target, is_placeholder=False, source="cache")

        if not fetch_if_missing:
            return ImageResult(
                path=self.placeholder_path,
                is_placeholder=True,
                source="placeholder",
                error="Image not cached locally",
            )

        if not exhibit.image_url:
            return ImageResult(
                path=self.placeholder_path,
                is_placeholder=True,
                source="placeholder",
                error="Missing image URL",
            )

        with self._lock_for(target):
            # Re-check inside lock so concurrent requests for shared URLs download once.
            if target.is_file() and target.stat().st_size > 0:
                return ImageResult(path=target, is_placeholder=False, source="cache")

            try:
                data = self._opener(exhibit.image_url, self.timeout)
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                return ImageResult(
                    path=self.placeholder_path,
                    is_placeholder=True,
                    source="placeholder",
                    error=str(exc),
                )

            if not data or not _looks_like_image_bytes(data):
                return ImageResult(
                    path=self.placeholder_path,
                    is_placeholder=True,
                    source="placeholder",
                    error="Downloaded payload was empty or not a valid image",
                )

            self._write_atomic(target, data)
            return ImageResult(path=target, is_placeholder=False, source="network")

    def get_image_async(
        self,
        exhibit: Exhibit,
        callback: Callable[[ImageResult], None] | None = None,
        *,
        fetch_if_missing: bool = True,
        executor: ThreadPoolExecutor | None = None,
    ) -> Future[ImageResult]:
        """Resolve an exhibit image in a background thread without blocking UI."""
        pool = executor if executor is not None else self._get_executor()
        future = pool.submit(
            self.get_image, exhibit, fetch_if_missing=fetch_if_missing
        )
        if callback is not None:
            future.add_done_callback(lambda fut: callback(fut.result()))
        return future

    def prefetch(
        self,
        exhibits: Sequence[Exhibit],
        *,
        max_workers: int = 8,
        limit: int | None = None,
    ) -> PrefetchSummary:
        """Download all unique missing thumbnails concurrently into cache_dir."""
        unique_exhibits: list[Exhibit] = []
        seen_paths: set[Path] = set()
        for exhibit in exhibits:
            target = self.cache_path_for(exhibit)
            if target in seen_paths:
                continue
            seen_paths.add(target)
            unique_exhibits.append(exhibit)
            if limit is not None and len(unique_exhibits) >= limit:
                break

        already_cached = 0
        downloaded = 0
        failures: list[tuple[str, str]] = []

        with ThreadPoolExecutor(max_workers=max(1, max_workers)) as pool:
            futures = {
                pool.submit(self.get_image, exhibit, fetch_if_missing=True): exhibit
                for exhibit in unique_exhibits
            }
            for future, exhibit in futures.items():
                result = future.result()
                if result.source == "cache":
                    already_cached += 1
                elif result.source == "network":
                    downloaded += 1
                else:
                    failures.append(
                        (exhibit.image_url, result.error or "Unknown error")
                    )

        return PrefetchSummary(
            total_exhibits=len(exhibits),
            unique_urls=len(unique_exhibits),
            already_cached=already_cached,
            downloaded=downloaded,
            failed=len(failures),
            failures=tuple(failures),
        )

    def close(self) -> None:
        """Shut down the internal background executor if created."""
        if self._executor is not None:
            self._executor.shutdown(wait=True)
            self._executor = None

    def _get_executor(self) -> ThreadPoolExecutor:
        with self._lock_guard:
            if self._executor is None:
                self._executor = ThreadPoolExecutor(max_workers=4)
            return self._executor

    @staticmethod
    def _write_atomic(target: Path, data: bytes) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            dir=target.parent, prefix=f".{target.stem}_", suffix=".tmp"
        )
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
            os.replace(tmp_name, target)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise


def preflight_urls(
    exhibits: Sequence[Exhibit],
    *,
    sample_size: int | None = None,
    max_workers: int = 8,
    timeout: float = 5.0,
    checker: Callable[[str, float], UrlCheckResult] | None = None,
) -> PreflightReport:
    """Verify remote image URL availability across deduplicated exhibit URLs."""
    unique_urls: list[str] = []
    seen: set[str] = set()
    for exhibit in exhibits:
        if not exhibit.image_url or exhibit.image_url in seen:
            continue
        seen.add(exhibit.image_url)
        unique_urls.append(exhibit.image_url)
        if sample_size is not None and len(unique_urls) >= sample_size:
            break

    check_fn = checker if checker is not None else _default_head_or_get
    results: list[UrlCheckResult] = []
    with ThreadPoolExecutor(max_workers=max(1, max_workers)) as pool:
        futures = [pool.submit(check_fn, url, timeout) for url in unique_urls]
        for future in futures:
            results.append(future.result())

    failures = tuple(r for r in results if not r.ok)
    return PreflightReport(
        checked=len(results),
        ok_count=len(results) - len(failures),
        failed_count=len(failures),
        failures=failures,
    )


def _main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Preflight-check or pre-cache Science Museum exhibit images."
    )
    parser.add_argument(
        "--preflight",
        action="store_true",
        help="Check remote image URLs without downloading them to the cache.",
    )
    parser.add_argument(
        "--prefetch",
        action="store_true",
        help="Download missing unique thumbnails into the local cache.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Optional max number of unique URLs to check or prefetch.",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=8,
        help="Number of concurrent worker threads (default: 8).",
    )
    args = parser.parse_args(argv)

    exhibits = load_exhibits()
    if args.preflight:
        report = preflight_urls(
            exhibits, sample_size=args.limit, max_workers=args.workers
        )
        print(
            f"Preflight checked={report.checked} ok={report.ok_count} failed={report.failed_count}"
        )
        for failure in report.failures[:10]:
            print(f"  FAIL {failure.url} -> {failure.error}")
        return 0 if report.failed_count == 0 else 1

    if args.prefetch:
        cache = ImageCache()
        try:
            summary = cache.prefetch(
                exhibits, max_workers=args.workers, limit=args.limit
            )
            print(
                f"Prefetch unique={summary.unique_urls} cached={summary.already_cached} "
                f"downloaded={summary.downloaded} failed={summary.failed}"
            )
            for url, err in summary.failures[:10]:
                print(f"  FAIL {url} -> {err}")
            return 0 if summary.failed == 0 else 1
        finally:
            cache.close()

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
