"""Unit tests for CSV loading and normalisation (Task 1)."""

from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path

from kiosk.loader import (
    DEFAULT_CSV_PATH,
    REQUIRED_COLUMNS,
    format_collection_name,
    load_exhibits,
)


def _write_temp_csv(rows: list[dict[str, str]], fieldnames: list[str] | None = None) -> Path:
    cols = fieldnames if fieldnames is not None else sorted(REQUIRED_COLUMNS)
    tmp = tempfile.NamedTemporaryFile(
        mode="w", newline="", encoding="utf-8", suffix=".csv", delete=False
    )
    with tmp as handle:
        writer = csv.DictWriter(handle, fieldnames=cols)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
    return Path(tmp.name)


class TestLoaderWithOriginalDataset(unittest.TestCase):
    """Tests against the real Science Museum Group dataset (read-only)."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.exhibits = load_exhibits(DEFAULT_CSV_PATH)
        cls.by_uid = {e.uid: e for e in cls.exhibits}

    def test_loads_all_1089_records(self) -> None:
        self.assertEqual(len(self.exhibits), 1089)
        self.assertTrue(all(e.uid for e in self.exhibits))
        self.assertTrue(all(e.title for e in self.exhibits))
        self.assertTrue(all(e.image_url.startswith("https://") for e in self.exhibits))

    def test_complete_record_cdc_6600(self) -> None:
        cdc = self.by_uid["co62625"]
        self.assertEqual(cdc.identifier, "1989-530")
        self.assertEqual(cdc.date, "1968")
        self.assertEqual(cdc.places, ("United States",))
        self.assertEqual(cdc.makers, ("Control Data Limited",))
        self.assertEqual(cdc.object_names, ("super computer",))
        self.assertEqual(
            cdc.materials,
            ("metal", "plastic", "electronic components", "composites"),
        )
        self.assertEqual(cdc.image_licence, "CC BY-NC-SA 4.0")

    def test_strips_unknown_place_and_maker_placeholders(self) -> None:
        calc = self.by_uid["co8405007"]
        self.assertEqual(calc.places, ())
        self.assertEqual(calc.makers, ())
        self.assertEqual(calc.materials, ("metal", "wood"))

        # Verify no exhibit keeps "Unknown maker" or "Unknown place" (including
        # partial entries like "Sinclair Research Limited; Unknown maker")
        for exhibit in self.exhibits:
            self.assertNotIn("Unknown maker", exhibit.makers)
            self.assertNotIn("Unknown place", exhibit.places)

    def test_handles_empty_optional_fields(self) -> None:
        creed = self.by_uid["co62963"]
        self.assertIsNone(creed.date)
        self.assertEqual(creed.places, ())
        self.assertEqual(creed.materials, ())
        self.assertEqual(creed.makers, ("Creed and Company Limited",))

    def test_handles_missing_image_rights_metadata(self) -> None:
        ipod = self.by_uid["co8190563"]
        self.assertIsNone(ipod.image_licence)
        self.assertIsNone(ipod.image_licence_url)
        self.assertIsNone(ipod.image_copyright)
        self.assertIsNone(ipod.image_credit)
        self.assertTrue(ipod.image_url.endswith("medium_thumbnail_2010_5003.jpg"))

        ace = self.by_uid["co62349"]
        self.assertIsNone(ace.image_licence)
        self.assertIsNotNone(ace.image_copyright)
        self.assertIsNotNone(ace.image_credit)

    def test_deduplicates_and_merges_singular_plural_object_names(self) -> None:
        # co439965 has "personal computers; personal computers" -> merges to "personal computer"
        pcjr = self.by_uid["co439965"]
        self.assertEqual(pcjr.object_names, ("personal computer",))

        # co8405007 has "calculator; calculator"
        calc = self.by_uid["co8405007"]
        self.assertEqual(calc.object_names, ("calculator",))

        # No exhibit retains raw plural "calculators" or "accessories"
        all_names = {name for e in self.exhibits for name in e.object_names}
        self.assertIn("calculator", all_names)
        self.assertNotIn("calculators", all_names)
        self.assertIn("accessory", all_names)
        self.assertNotIn("accessories", all_names)
        # Non-plural words ending in 's' must remain intact
        self.assertIn("london university computing service atlas", all_names)
        self.assertIn("asus eee 900 series", all_names)

    def test_preserves_multiline_descriptions(self) -> None:
        till = self.by_uid["co8566643"]
        self.assertIn("\n", till.description)
        self.assertIn("Manufactured by National Cash Register Company", till.description)


class TestLoaderSyntheticEdgeCases(unittest.TestCase):
    """Focused tests using temporary synthetic CSV fixtures."""

    def _base_row(self, **overrides: str) -> dict[str, str]:
        row = {
            "uid": "co1",
            "identifier": "1999-1",
            "title": "Test Computer",
            "description": "Line one\nLine two",
            "category": "Computing & Data Processing",
            "material": "brass (copper, zinc alloy); plastic (unidentified); metal (unknown)",
            "object_name": "calculator; calculators; Calculator",
            "date": "  ",
            "place": "London, England; Unknown place",
            "maker": "Unknown maker; Ferranti Ltd",
            "image": "1/2/thumb.jpg",
            "image_url": "https://coimages.sciencemuseumgroup.org.uk/1/2/thumb.jpg",
            "image_licence": "",
            "image_licence_url": "",
            "image_copyright": "",
            "image_credit": "",
        }
        row.update(overrides)
        return row

    def test_normalises_synthetic_edge_cases(self) -> None:
        path = _write_temp_csv([self._base_row()])
        try:
            exhibits = load_exhibits(path)
            self.assertEqual(len(exhibits), 1)
            item = exhibits[0]
            self.assertIsNone(item.date)
            self.assertEqual(item.places, ("London, England",))
            self.assertEqual(item.makers, ("Ferranti Ltd",))
            self.assertEqual(item.materials, ("brass (copper, zinc alloy)", "plastic", "metal"))
            self.assertEqual(item.object_names, ("calculator",))
        finally:
            path.unlink(missing_ok=True)

    def test_raises_on_missing_required_column(self) -> None:
        cols = sorted(REQUIRED_COLUMNS - {"title"})
        path = _write_temp_csv([{"uid": "co1"}], fieldnames=cols)
        try:
            with self.assertRaises(ValueError):
                load_exhibits(path)
        finally:
            path.unlink(missing_ok=True)

    def test_format_collection_name(self) -> None:
        self.assertEqual(format_collection_name("personal computer"), "Personal Computer")
        self.assertEqual(format_collection_name("computer ram"), "Computer RAM")
        self.assertEqual(format_collection_name("3d printing"), "3D Printing")
        self.assertEqual(format_collection_name("pda"), "PDA")


if __name__ == "__main__":
    unittest.main()
