"""CSV loading and normalisation for Science Museum exhibit records."""

from __future__ import annotations

import csv
import re
from pathlib import Path

from kiosk.models import Exhibit

DEFAULT_CSV_PATH = (
    Path(__file__).resolve().parent.parent / "original data" / "comp-exhibits.csv"
)

REQUIRED_COLUMNS = frozenset(
    {
        "uid",
        "identifier",
        "title",
        "description",
        "category",
        "material",
        "object_name",
        "date",
        "place",
        "maker",
        "image",
        "image_url",
        "image_licence",
        "image_licence_url",
        "image_copyright",
        "image_credit",
    }
)

PLACEHOLDER_PLACES = frozenset({"unknown place", "unknown", "n/a", "na", "none"})
PLACEHOLDER_MAKERS = frozenset({"unknown maker", "unknown", "n/a", "na", "none"})

_MATERIAL_UNCERTAINTY_RE = re.compile(
    r"\s*\((?:unidentified|unknown)\)", re.IGNORECASE
)

_ACRONYM_MAP = {
    "pda": "PDA",
    "ram": "RAM",
    "rams": "RAMs",
    "tv": "TV",
    "3d": "3D",
    "pc": "PC",
    "cpu": "CPU",
    "led": "LED",
    "cd": "CD",
    "dvd": "DVD",
    "usb": "USB",
    "pcb": "PCB",
    "uk": "UK",
    "ibm": "IBM",
    "bbc": "BBC",
    "asus": "ASUS",
}


def _clean_optional_text(value: str | None) -> str | None:
    """Strip surrounding whitespace and return None for blank strings."""
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned if cleaned else None


def _split_semicolon_field(
    value: str | None,
    placeholders: frozenset[str] = frozenset(),
) -> tuple[str, ...]:
    """Split a semicolon-delimited field, dropping blanks, placeholders, and duplicates."""
    if not value:
        return ()
    items: list[str] = []
    seen: set[str] = set()
    for part in value.split(";"):
        cleaned = part.strip()
        if not cleaned:
            continue
        key = cleaned.lower()
        if key in placeholders or key in seen:
            continue
        seen.add(key)
        items.append(cleaned)
    return tuple(items)


def _normalise_materials(value: str | None) -> tuple[str, ...]:
    """Split material text into clean names and strip uncertainty qualifiers."""
    if not value or not value.strip():
        return ()
    # Semicolon-separated rows may contain commas inside parentheses, e.g.
    # "brass (copper, zinc alloy); steel (metal)"; only split on comma when ';' is absent.
    delimiter = ";" if ";" in value else ","
    materials: list[str] = []
    seen: set[str] = set()
    for part in value.split(delimiter):
        cleaned = _MATERIAL_UNCERTAINTY_RE.sub("", part).strip()
        if not cleaned:
            continue
        key = cleaned.lower()
        if key in seen:
            continue
        seen.add(key)
        materials.append(cleaned)
    return tuple(materials)


def _canonicalise_object_token(token: str, known_tokens: set[str]) -> str:
    """Merge a plural object_name token to its singular form when present in the dataset."""
    if token.endswith("ies") and len(token) > 3:
        singular = f"{token[:-3]}y"
        if singular in known_tokens:
            return singular
    if token.endswith("s") and len(token) > 1:
        singular = token[:-1]
        if singular in known_tokens:
            return singular
    return token


def _normalise_object_names(
    value: str | None,
    known_tokens: set[str],
) -> tuple[str, ...]:
    """Deduplicate repeated object_name tags and merge singular/plural variants."""
    if not value:
        return ()
    names: list[str] = []
    seen: set[str] = set()
    for part in value.split(";"):
        token = part.strip().lower()
        if not token:
            continue
        canonical = _canonicalise_object_token(token, known_tokens)
        if canonical in seen:
            continue
        seen.add(canonical)
        names.append(canonical)
    return tuple(names)


def format_collection_name(name: str) -> str:
    """Format a normalised lowercase object_name into a display label."""
    words = []
    for word in name.split():
        lower = word.lower()
        if lower in _ACRONYM_MAP:
            words.append(_ACRONYM_MAP[lower])
        elif "-" in lower:
            parts = [
                _ACRONYM_MAP.get(p, p.capitalize()) for p in lower.split("-")
            ]
            words.append("-".join(parts))
        else:
            words.append(lower.capitalize())
    return " ".join(words)


def _row_to_exhibit(
    row: dict[str, str],
    known_object_tokens: set[str],
) -> Exhibit:
    """Convert a raw CSV dictionary row into a normalised Exhibit dataclass."""
    return Exhibit(
        uid=row["uid"].strip(),
        identifier=row["identifier"].strip(),
        title=row["title"].strip(),
        description=row["description"].strip(),
        category=row["category"].strip(),
        object_names=_normalise_object_names(
            row.get("object_name"), known_object_tokens
        ),
        materials=_normalise_materials(row.get("material")),
        date=_clean_optional_text(row.get("date")),
        places=_split_semicolon_field(row.get("place"), PLACEHOLDER_PLACES),
        makers=_split_semicolon_field(row.get("maker"), PLACEHOLDER_MAKERS),
        image=row["image"].strip(),
        image_url=row["image_url"].strip(),
        image_licence=_clean_optional_text(row.get("image_licence")),
        image_licence_url=_clean_optional_text(row.get("image_licence_url")),
        image_copyright=_clean_optional_text(row.get("image_copyright")),
        image_credit=_clean_optional_text(row.get("image_credit")),
    )


def load_exhibits(csv_path: str | Path = DEFAULT_CSV_PATH) -> list[Exhibit]:
    """Load and normalise all exhibit records from a Science Museum CSV file."""
    path = Path(csv_path)
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError(f"CSV file is empty or missing headers: {path}")
        missing_cols = REQUIRED_COLUMNS - set(reader.fieldnames)
        if missing_cols:
            raise ValueError(
                f"CSV file missing required columns: {sorted(missing_cols)}"
            )
        rows = list(reader)

    known_object_tokens = {
        part.strip().lower()
        for row in rows
        for part in (row.get("object_name") or "").split(";")
        if part.strip()
    }

    return [_row_to_exhibit(row, known_object_tokens) for row in rows]
