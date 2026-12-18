"""Collection, era, maker, and curated-theme indexing for the kiosk."""

from __future__ import annotations

import random
import re
from collections import Counter
from dataclasses import dataclass
from typing import Callable, Sequence

from kiosk.loader import format_collection_name
from kiosk.models import Exhibit

_YEAR_RE = re.compile(r"\b(1[789]\d{2}|20[012]\d)s?\b")

ERA_DEFINITIONS: tuple[tuple[str, str, str, int | None, int | None], ...] = (
    ("mechanical", "1830s–1930s", "Mechanical & Early Tabulating", 1800, 1939),
    ("mainframes", "1940s–1960s", "Mainframes & Pioneers", 1940, 1969),
    ("micro-boom", "1970s–1980s", "Microcomputers & Calculators", 1970, 1989),
    ("personal-mobile", "1990s–2000s", "Personal & Mobile Computing", 1990, 2009),
    ("modern", "2010s–2020s", "3D Printing, Code & Contemporary", 2010, 2099),
    ("undated", "Undated", "Date not recorded", None, None),
)

_ERA_LABELS = {key: label for key, label, _, _, _ in ERA_DEFINITIONS}

# Ordered (canonical_group_name, matching_substrings) table for maker normalisation.
_MAKER_ALIAS_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Ferranti", ("ferranti",)),
    ("Sinclair", ("sinclair",)),
    ("IBM", ("international business machines", "ibm")),
    ("Apple", ("apple",)),
    ("Hewlett-Packard", ("hewlett-packard", "hewlett packard")),
    ("Casio", ("casio",)),
    ("Sharp", ("sharp",)),
    ("ICL", ("international computers", "icl ")),
    ("Elliott Brothers / Automation", ("elliott",)),
)

_UK_PLACE_MARKERS = (
    "united kingdom",
    "england",
    "scotland",
    "wales",
    "northern ireland",
    "u.k.",
    "britain",
)

_UK_MAKER_MARKERS = (
    "ferranti",
    "sinclair",
    "international computers",
    "icl ",
    "elliott",
    "national physical laboratory",
    "science museum workshops",
    "english electric",
    "acorn",
)


@dataclass(frozen=True, slots=True)
class CollectionSummary:
    """Metadata describing a selectable collection tile or filter group."""

    key: str
    label: str
    kind: str
    count: int
    subtitle: str = ""
    preview_image_url: str | None = None


def extract_primary_year(date_str: str | None) -> int | None:
    """Extract the earliest 4-digit year from a date string, or None if unavailable."""
    if not date_str:
        return None
    matches = _YEAR_RE.findall(date_str)
    if not matches:
        return None
    return min(int(year) for year in matches)


def classify_era(date_str: str | None) -> str:
    """Map an exhibit date string to an Era key."""
    year = extract_primary_year(date_str)
    if year is None:
        return "undated"
    for key, _, _, min_year, max_year in ERA_DEFINITIONS:
        if min_year is not None and max_year is not None and min_year <= year <= max_year:
            return key
    return "undated"


def normalise_maker_group(maker_name: str) -> str:
    """Map known corporate/brand name variants to a unified maker group."""
    cleaned = maker_name.strip()
    lower = cleaned.lower()
    for group_name, needles in _MAKER_ALIAS_RULES:
        if any(needle in lower for needle in needles):
            return group_name
    return cleaned


def exhibit_maker_groups(exhibit: Exhibit) -> tuple[str, ...]:
    """Return deduplicated normalised maker groups for an exhibit."""
    groups: list[str] = []
    seen: set[str] = set()
    for maker in exhibit.makers:
        group = normalise_maker_group(maker)
        key = group.lower()
        if key not in seen:
            seen.add(key)
            groups.append(group)
    return tuple(groups)


def has_complete_image_rights(exhibit: Exhibit) -> bool:
    """Return True when image licence, copyright, and credit are all populated."""
    return bool(
        exhibit.image_licence and exhibit.image_copyright and exhibit.image_credit
    )


def _searchable_text(exhibit: Exhibit) -> str:
    return f"{exhibit.title} {exhibit.description}".lower()


def _is_pioneer_or_supercomputer(exhibit: Exhibit) -> bool:
    text = _searchable_text(exhibit)
    pioneer_keywords = (
        "babbage",
        "difference engine",
        "analytical engine",
        "turing",
        "ace ",
        "(ace)",
        "deuce",
        "ernie",
        "cdc 6600",
        "supercomputer",
        "super computer",
        "mainframe",
        "eniac",
    )
    if any(kw in text for kw in pioneer_keywords):
        return True
    if any(name in {"mainframe", "difference engine", "super computer"} for name in exhibit.object_names):
        return True
    year = extract_primary_year(exhibit.date)
    return year is not None and year <= 1965


def _is_pocket_power(exhibit: Exhibit) -> bool:
    pocket_types = {
        "calculator",
        "electronic calculator",
        "electronic pocket calculator",
        "pocket calculator",
        "calculating machine",
        "comptometer",
        "pda",
        "electronic organiser",
    }
    if any(name in pocket_types for name in exhibit.object_names):
        return True
    text = _searchable_text(exhibit)
    return any(kw in text for kw in ("pocket calculator", "comptometer", "organiser", "psion", "palm pilot"))


def _is_home_computing(exhibit: Exhibit) -> bool:
    home_types = {
        "personal computer",
        "microcomputer",
        "laptop computer",
        "portable computer",
        "home computer",
    }
    if any(name in home_types for name in exhibit.object_names):
        return True
    text = _searchable_text(exhibit)
    return any(
        kw in text
        for kw in ("personal computer", "microcomputer", "sinclair", "bbc micro", "raspberry pi", "kano", "imac", "pcjr")
    )


def _is_made_in_britain(exhibit: Exhibit) -> bool:
    if any(marker in place.lower() for place in exhibit.places for marker in _UK_PLACE_MARKERS):
        return True
    return any(marker in maker.lower() for maker in exhibit.makers for marker in _UK_MAKER_MARKERS)


def _is_surprising_computing(exhibit: Exhibit) -> bool:
    surprising_types = {
        "surgical implant",
        "sculpture",
        "robotic arm",
        "prosthetic appliance",
        "deactivated firearm",
        "single shot pistol",
        "birdhouses",
        "jewellery",
        "gaming counter",
        "lottery machine",
    }
    if any(name in surprising_types for name in exhibit.object_names):
        return True
    text = _searchable_text(exhibit)
    return any(
        kw in text
        for kw in (
            "3d print",
            "electronic dice",
            "millennium bug",
            "year 2000",
            "banknote",
            "spectacles by snap",
            "robotic",
            "ernie",
        )
    )


_CURATED_THEME_SPECS: tuple[tuple[str, str, str, Callable[[Exhibit], bool]], ...] = (
    (
        "pioneers",
        "Pioneers & Supercomputers",
        "From Babbage's brass engines and Turing's ACE to 1960s mainframes",
        _is_pioneer_or_supercomputer,
    ),
    (
        "pocket-power",
        "Pocket Power",
        "Mechanical comptometers, pocket calculators, and early PDAs",
        _is_pocket_power,
    ),
    (
        "home-computing",
        "Home & Personal Computing",
        "Microcomputers, home PCs, and coding kits that brought computing indoors",
        _is_home_computing,
    ),
    (
        "made-in-britain",
        "Made in Britain",
        "UK computing landmarks from Manchester, London, Stevenage, and beyond",
        _is_made_in_britain,
    ),
    (
        "surprising-computing",
        "Surprising Computing",
        "3D-printed art, medical implants, Y2K guides, and unexpected artefacts",
        _is_surprising_computing,
    ),
)


class CollectionIndex:
    """In-memory index for browsing exhibits by theme, object type, era, or maker."""

    def __init__(
        self,
        exhibits: Sequence[Exhibit],
        *,
        min_object_type_count: int = 10,
    ) -> None:
        self._exhibits = list(exhibits)
        self._min_object_type_count = max(1, min_object_type_count)
        self._by_uid: dict[str, Exhibit] = {e.uid: e for e in self._exhibits}

        self._themes: dict[str, list[Exhibit]] = {}
        self._theme_summaries: list[CollectionSummary] = []
        self._object_types: dict[str, list[Exhibit]] = {}
        self._object_type_summaries: list[CollectionSummary] = []
        self._eras: dict[str, list[Exhibit]] = {}
        self._era_summaries: list[CollectionSummary] = []
        self._makers: dict[str, list[Exhibit]] = {}
        self._maker_summaries: list[CollectionSummary] = []

        self._build_themes()
        self._build_object_types()
        self._build_eras()
        self._build_makers()

    @property
    def total_count(self) -> int:
        return len(self._exhibits)

    def get_by_uid(self, uid: str) -> Exhibit | None:
        """Return an exhibit by uid, or None if not found."""
        return self._by_uid.get(uid)

    def era_for(self, exhibit: Exhibit) -> str:
        """Return the era key for an exhibit."""
        return classify_era(exhibit.date)

    def era_label_for(self, exhibit: Exhibit) -> str:
        """Return the human-readable era label for an exhibit."""
        return _ERA_LABELS[classify_era(exhibit.date)]

    def curated_themes(self) -> list[CollectionSummary]:
        """Return curated story themes plus the full 'all' collection."""
        return list(self._theme_summaries)

    def object_type_collections(self, *, include_other: bool = True) -> list[CollectionSummary]:
        """Return top normalised object_name collections and optional 'other' bucket."""
        if include_other:
            return list(self._object_type_summaries)
        return [s for s in self._object_type_summaries if s.key != "other"]

    def era_collections(self) -> list[CollectionSummary]:
        """Return chronological era collections plus 'undated'."""
        return list(self._era_summaries)

    def maker_collections(self, *, min_count: int = 5) -> list[CollectionSummary]:
        """Return grouped maker collections with at least min_count exhibits."""
        return [s for s in self._maker_summaries if s.count >= min_count]

    def get_exhibits(self, kind: str, key: str) -> list[Exhibit]:
        """Return exhibits for a given collection kind ('theme', 'object_type', 'era', 'maker', 'all')."""
        norm_kind = kind.strip().lower()
        if norm_kind == "all":
            return list(self._exhibits)
        if norm_kind == "theme":
            if key == "all":
                return list(self._exhibits)
            return list(self._themes.get(key, ()))
        if norm_kind == "object_type":
            return list(self._object_types.get(key.strip().lower(), ()))
        if norm_kind == "era":
            return list(self._eras.get(key.strip().lower(), ()))
        if norm_kind == "maker":
            return list(self._makers.get(key, ()))
        return []

    def filter_exhibits(
        self,
        exhibits: Sequence[Exhibit],
        *,
        era_key: str | None = None,
        maker_group: str | None = None,
        object_type: str | None = None,
        require_complete_rights: bool = False,
    ) -> list[Exhibit]:
        """Filter an exhibit sequence using optional tap-friendly facet selections."""
        results = list(exhibits)
        if era_key:
            target_era = era_key.strip().lower()
            results = [e for e in results if classify_era(e.date) == target_era]
        if maker_group:
            target_maker = maker_group.strip().lower()
            results = [
                e for e in results
                if any(g.lower() == target_maker for g in exhibit_maker_groups(e))
            ]
        if object_type:
            target_obj = object_type.strip().lower()
            results = [e for e in results if target_obj in e.object_names]
        if require_complete_rights:
            results = [e for e in results if has_complete_image_rights(e)]
        return results

    def curated_highlights(
        self,
        kind: str,
        key: str,
        *,
        limit: int = 8,
        require_complete_rights: bool = False,
    ) -> list[Exhibit]:
        """Select a short highlight set (unique images, richer stories first) for slide mode."""
        pool = self.get_exhibits(kind, key)
        if require_complete_rights:
            pool = [e for e in pool if has_complete_image_rights(e)]
        if not pool or limit <= 0:
            return []

        ranked = sorted(
            pool,
            key=lambda e: (
                has_complete_image_rights(e),
                len(e.description) >= 80,
                e.date is not None,
                bool(e.makers),
                len(e.description),
            ),
            reverse=True,
        )
        chosen: list[Exhibit] = []
        seen_urls: set[str] = set()
        for exhibit in ranked:
            if exhibit.image_url in seen_urls:
                continue
            seen_urls.add(exhibit.image_url)
            chosen.append(exhibit)
            if len(chosen) >= limit:
                break
        return chosen

    def surprise_exhibit(
        self,
        rng: random.Random | None = None,
        *,
        require_complete_rights: bool = False,
    ) -> Exhibit | None:
        """Pick an engaging exhibit, preferring the Surprising Computing theme."""
        generator = rng if rng is not None else random.Random()
        pool = self._themes.get("surprising-computing") or self._exhibits
        if require_complete_rights:
            rights_pool = [e for e in pool if has_complete_image_rights(e)]
            if rights_pool:
                pool = rights_pool
        if not pool:
            return None
        return generator.choice(pool)

    def _preview_url(self, items: Sequence[Exhibit]) -> str | None:
        for item in items:
            if has_complete_image_rights(item) and item.image_url:
                return item.image_url
        return items[0].image_url if items else None

    def _build_themes(self) -> None:
        for key, label, subtitle, predicate in _CURATED_THEME_SPECS:
            matches = [e for e in self._exhibits if predicate(e)]
            self._themes[key] = matches
            self._theme_summaries.append(
                CollectionSummary(
                    key=key,
                    label=label,
                    kind="theme",
                    count=len(matches),
                    subtitle=subtitle,
                    preview_image_url=self._preview_url(matches),
                )
            )
        self._theme_summaries.append(
            CollectionSummary(
                key="all",
                label="All Exhibits",
                kind="all",
                count=len(self._exhibits),
                subtitle="Browse the complete Computing & Data Processing archive",
                preview_image_url=self._preview_url(self._exhibits),
            )
        )

    def _build_object_types(self) -> None:
        counts: Counter[str] = Counter()
        by_type: dict[str, list[Exhibit]] = {}
        for exhibit in self._exhibits:
            for name in exhibit.object_names:
                counts[name] += 1
                by_type.setdefault(name, []).append(exhibit)

        # Keep full lookup for all object types so direct queries always work.
        self._object_types = by_type

        top_keys = sorted(
            (k for k, count in counts.items() if count >= self._min_object_type_count),
            key=lambda k: (-counts[k], k),
        )
        top_key_set = set(top_keys)

        for key in top_keys:
            items = by_type[key]
            self._object_type_summaries.append(
                CollectionSummary(
                    key=key,
                    label=format_collection_name(key),
                    kind="object_type",
                    count=len(items),
                    preview_image_url=self._preview_url(items),
                )
            )

        other_items = [
            e for e in self._exhibits
            if not any(name in top_key_set for name in e.object_names)
        ]
        if other_items:
            self._object_types["other"] = other_items
            self._object_type_summaries.append(
                CollectionSummary(
                    key="other",
                    label="Other Object Types",
                    kind="object_type",
                    count=len(other_items),
                    subtitle="Specialised and one-of-a-kind artefacts",
                    preview_image_url=self._preview_url(other_items),
                )
            )

    def _build_eras(self) -> None:
        for key, label, subtitle, _, _ in ERA_DEFINITIONS:
            matches = [e for e in self._exhibits if classify_era(e.date) == key]
            self._eras[key] = matches
            self._era_summaries.append(
                CollectionSummary(
                    key=key,
                    label=label,
                    kind="era",
                    count=len(matches),
                    subtitle=subtitle,
                    preview_image_url=self._preview_url(matches),
                )
            )

    def _build_makers(self) -> None:
        by_maker: dict[str, list[Exhibit]] = {}
        for exhibit in self._exhibits:
            for group in exhibit_maker_groups(exhibit):
                by_maker.setdefault(group, []).append(exhibit)

        self._makers = by_maker
        sorted_makers = sorted(
            by_maker.keys(),
            key=lambda m: (-len(by_maker[m]), m.lower()),
        )
        for maker in sorted_makers:
            items = by_maker[maker]
            self._maker_summaries.append(
                CollectionSummary(
                    key=maker,
                    label=maker,
                    kind="maker",
                    count=len(items),
                    preview_image_url=self._preview_url(items),
                )
            )
