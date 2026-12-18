"""Data models for the Science Museum Group interactive kiosk."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Exhibit:
    """Normalised museum exhibit record loaded from the collection CSV."""

    uid: str
    identifier: str
    title: str
    description: str
    category: str
    object_names: tuple[str, ...]
    materials: tuple[str, ...]
    date: str | None
    places: tuple[str, ...]
    makers: tuple[str, ...]
    image: str
    image_url: str
    image_licence: str | None
    image_licence_url: str | None
    image_copyright: str | None
    image_credit: str | None
