"""View-model formatting helpers for kiosk API responses and UI templates."""

from __future__ import annotations

from typing import Any

from kiosk.index import (
    CollectionIndex,
    CollectionSummary,
    exhibit_maker_groups,
    has_complete_image_rights,
)
from kiosk.loader import format_collection_name
from kiosk.models import Exhibit

_SHORT_DESC_LIMIT = 180


def truncate_description(text: str, limit: int = _SHORT_DESC_LIMIT) -> tuple[str, bool]:
    """Return a word-boundary excerpt and whether the text was truncated."""
    cleaned = " ".join(text.split())
    if len(cleaned) <= limit:
        return cleaned, False
    cut = cleaned[:limit].rsplit(" ", 1)[0].rstrip(" ,;:")
    if not cut:
        cut = cleaned[:limit]
    return f"{cut}...", True


def format_caption_lines(exhibit: Exhibit) -> tuple[str, str]:
    """Build the two-line gallery caption displayed below an exhibit picture."""
    if exhibit.object_names:
        primary_type = format_collection_name(exhibit.object_names[0])
        line_1 = f"{exhibit.identifier} · {primary_type}"
    else:
        line_1 = exhibit.identifier

    credit_parts: list[str] = []
    if exhibit.image_credit:
        credit_parts.append(exhibit.image_credit)
    if exhibit.image_licence:
        credit_parts.append(exhibit.image_licence)
    line_2 = (
        " · ".join(credit_parts)
        if credit_parts
        else "Rights details in Science Museum Group records"
    )
    return line_1, line_2


def format_exhibit_summary(
    exhibit: Exhibit,
    index: CollectionIndex,
) -> dict[str, Any]:
    """Serialise an exhibit for grid cards and two-column slide views."""
    short_desc, is_truncated = truncate_description(exhibit.description)
    caption_1, caption_2 = format_caption_lines(exhibit)
    return {
        "uid": exhibit.uid,
        "identifier": exhibit.identifier,
        "title": exhibit.title,
        "short_description": short_desc,
        "has_long_description": is_truncated,
        "date": exhibit.date,
        "era_key": index.era_for(exhibit),
        "era_label": index.era_label_for(exhibit),
        "makers": list(exhibit.makers),
        "maker_groups": list(exhibit_maker_groups(exhibit)),
        "places": list(exhibit.places),
        "object_names": [format_collection_name(name) for name in exhibit.object_names],
        "image_endpoint": f"/api/image/{exhibit.uid}",
        "caption_line_1": caption_1,
        "caption_line_2": caption_2,
        "has_complete_rights": has_complete_image_rights(exhibit),
    }


def format_exhibit_detail(
    exhibit: Exhibit,
    index: CollectionIndex,
) -> dict[str, Any]:
    """Serialise full exhibit metadata for the Touch lightbox and story drawer."""
    payload = format_exhibit_summary(exhibit, index)
    payload.update(
        {
            "description": exhibit.description,
            "category": exhibit.category,
            "materials": [format_collection_name(m) if m.islower() and len(m) <= 4 else m.capitalize() for m in exhibit.materials],
            "image_copyright": exhibit.image_copyright,
            "image_credit": exhibit.image_credit,
            "image_licence": exhibit.image_licence,
            "image_licence_url": exhibit.image_licence_url,
        }
    )
    return payload


def format_collection_summary(
    summary: CollectionSummary,
    index: CollectionIndex,
) -> dict[str, Any]:
    """Serialise a collection summary with a local cached preview image endpoint."""
    items = index.get_exhibits(summary.kind, summary.key)
    preview_uid: str | None = None
    if items:
        for item in items:
            if has_complete_image_rights(item):
                preview_uid = item.uid
                break
        if preview_uid is None:
            preview_uid = items[0].uid

    return {
        "key": summary.key,
        "label": summary.label,
        "kind": summary.kind,
        "count": summary.count,
        "subtitle": summary.subtitle,
        "preview_uid": preview_uid,
        "preview_endpoint": f"/api/image/{preview_uid}" if preview_uid else None,
    }
