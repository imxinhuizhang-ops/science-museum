"""Science Museum Group interactive kiosk package."""

from __future__ import annotations

from importlib import import_module
from typing import Any

_EXPORTS: dict[str, tuple[str, str]] = {
    "AnalyticsTracker": ("kiosk.analytics", "AnalyticsTracker"),
    "CollectionIndex": ("kiosk.index", "CollectionIndex"),
    "CollectionSummary": ("kiosk.index", "CollectionSummary"),
    "DEFAULT_ANALYTICS_PATH": ("kiosk.analytics", "DEFAULT_ANALYTICS_PATH"),
    "DEFAULT_CACHE_DIR": ("kiosk.images", "DEFAULT_CACHE_DIR"),
    "DEFAULT_CSV_PATH": ("kiosk.loader", "DEFAULT_CSV_PATH"),
    "DEFAULT_PLACEHOLDER_PATH": ("kiosk.images", "DEFAULT_PLACEHOLDER_PATH"),
    "Exhibit": ("kiosk.models", "Exhibit"),
    "ImageCache": ("kiosk.images", "ImageCache"),
    "ImageResult": ("kiosk.images", "ImageResult"),
    "KioskAppState": ("kiosk.server", "KioskAppState"),
    "KioskHTTPServer": ("kiosk.server", "KioskHTTPServer"),
    "PrefetchSummary": ("kiosk.images", "PrefetchSummary"),
    "PreflightReport": ("kiosk.images", "PreflightReport"),
    "UrlCheckResult": ("kiosk.images", "UrlCheckResult"),
    "classify_era": ("kiosk.index", "classify_era"),
    "create_app_state": ("kiosk.server", "create_app_state"),
    "exhibit_maker_groups": ("kiosk.index", "exhibit_maker_groups"),
    "extract_primary_year": ("kiosk.index", "extract_primary_year"),
    "format_collection_name": ("kiosk.loader", "format_collection_name"),
    "has_complete_image_rights": ("kiosk.index", "has_complete_image_rights"),
    "load_exhibits": ("kiosk.loader", "load_exhibits"),
    "normalise_maker_group": ("kiosk.index", "normalise_maker_group"),
    "preflight_urls": ("kiosk.images", "preflight_urls"),
    "run_server": ("kiosk.server", "run_server"),
}

__all__ = sorted(_EXPORTS)


def __getattr__(name: str) -> Any:
    if name in _EXPORTS:
        module_name, attr_name = _EXPORTS[name]
        module = import_module(module_name)
        value = getattr(module, attr_name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
