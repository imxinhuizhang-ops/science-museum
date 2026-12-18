"""Unit tests for collection, era, maker, and theme indexing (Task 2)."""

from __future__ import annotations

import random
import unittest

from kiosk.index import (
    CollectionIndex,
    classify_era,
    extract_primary_year,
    has_complete_image_rights,
    normalise_maker_group,
)
from kiosk.loader import DEFAULT_CSV_PATH, load_exhibits
from kiosk.models import Exhibit


def _make_exhibit(**overrides: object) -> Exhibit:
    defaults: dict[str, object] = {
        "uid": "co-test",
        "identifier": "2026-1",
        "title": "Sample Computer",
        "description": "A sample computing artefact for unit tests.",
        "category": "Computing & Data Processing",
        "object_names": ("personal computer",),
        "materials": ("metal",),
        "date": "1984",
        "places": ("London, United Kingdom",),
        "makers": ("Ferranti Computer Systems Limited",),
        "image": "1/2/sample.jpg",
        "image_url": "https://coimages.sciencemuseumgroup.org.uk/1/2/sample.jpg",
        "image_licence": "CC BY-NC-SA 4.0",
        "image_licence_url": "https://creativecommons.org/licenses/by-nc-sa/4.0/",
        "image_copyright": "© Science Museum",
        "image_credit": "Science Museum Group",
    }
    defaults.update(overrides)
    return Exhibit(**defaults)  # type: ignore[arg-type]


class TestIndexHelpers(unittest.TestCase):
    """Tests for date/era parsing, maker alias grouping, and rights checks."""

    def test_extract_primary_year_variants(self) -> None:
        self.assertEqual(extract_primary_year("1968"), 1968)
        self.assertEqual(extract_primary_year("1978-1988"), 1978)
        self.assertEqual(extract_primary_year("circa 1985"), 1985)
        self.assertEqual(extract_primary_year("1984; 1983"), 1983)
        self.assertEqual(extract_primary_year("circa 1940s-circa 1950s"), 1940)
        self.assertIsNone(extract_primary_year(None))
        self.assertIsNone(extract_primary_year(""))

    def test_classify_era(self) -> None:
        self.assertEqual(classify_era("1832"), "mechanical")
        self.assertEqual(classify_era("circa 1940s-circa 1950s"), "mainframes")
        self.assertEqual(classify_era("1978-1988"), "micro-boom")
        self.assertEqual(classify_era("2003"), "personal-mobile")
        self.assertEqual(classify_era("2021"), "modern")
        self.assertEqual(classify_era(None), "undated")

    def test_normalise_maker_group(self) -> None:
        self.assertEqual(normalise_maker_group("Ferranti Computer Systems Limited"), "Ferranti")
        self.assertEqual(normalise_maker_group("Ferranti International plc"), "Ferranti")
        self.assertEqual(normalise_maker_group("International Business Machines Corporation"), "IBM")
        self.assertEqual(normalise_maker_group("IBM United Kingdom Ltd"), "IBM")
        self.assertEqual(normalise_maker_group("Hewlett-Packard Limited"), "Hewlett-Packard")
        self.assertEqual(normalise_maker_group("Control Data Limited"), "Control Data Limited")


class TestCollectionIndexRealDataset(unittest.TestCase):
    """Tests against the real 1,089-row Science Museum dataset."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.exhibits = load_exhibits(DEFAULT_CSV_PATH)
        cls.index = CollectionIndex(cls.exhibits, min_object_type_count=10)

    def test_all_curated_themes_populated_and_previewed(self) -> None:
        themes = self.index.curated_themes()
        keys = [t.key for t in themes]
        self.assertEqual(
            keys,
            [
                "pioneers",
                "pocket-power",
                "home-computing",
                "made-in-britain",
                "surprising-computing",
                "all",
            ],
        )
        for summary in themes:
            self.assertGreater(summary.count, 0, f"Theme {summary.key} was empty")
            self.assertIsNotNone(summary.preview_image_url)
            self.assertEqual(
                len(self.index.get_exhibits(summary.kind, summary.key)),
                summary.count,
            )

    def test_era_counts_partition_all_1089_records(self) -> None:
        eras = self.index.era_collections()
        self.assertEqual(sum(e.count for e in eras), 1089)
        by_key = {e.key: e.count for e in eras}
        # 226 rows have empty date -> all undated
        self.assertEqual(by_key["undated"], 226)
        # Ensure 'circa 1940s-circa 1950s' records (co8591884, co8591885) are in mainframes
        mainframes = {e.uid for e in self.index.get_exhibits("era", "mainframes")}
        self.assertIn("co8591884", mainframes)
        self.assertIn("co8591885", mainframes)

    def test_object_type_collections_include_top_and_other(self) -> None:
        top_only = self.index.object_type_collections(include_other=False)
        with_other = self.index.object_type_collections(include_other=True)
        self.assertTrue(all(c.count >= 10 for c in top_only))
        self.assertEqual(top_only[0].key, "calculator")
        self.assertEqual(top_only[0].count, 68)
        self.assertGreater(len(with_other), len(top_only))
        self.assertEqual(with_other[-1].key, "other")

        # Every single exhibit appears in at least one object_type collection or 'other'
        covered_uids = {
            e.uid
            for c in with_other
            for e in self.index.get_exhibits("object_type", c.key)
        }
        self.assertEqual(len(covered_uids), 1089)

    def test_ferranti_maker_grouping(self) -> None:
        ferranti_exhibits = self.index.get_exhibits("maker", "Ferranti")
        makers_summary = {m.key: m.count for m in self.index.maker_collections(min_count=5)}
        self.assertIn("Ferranti", makers_summary)
        self.assertEqual(len(ferranti_exhibits), makers_summary["Ferranti"])
        self.assertGreaterEqual(len(ferranti_exhibits), 70)

    def test_invalid_queries_return_empty_list(self) -> None:
        self.assertEqual(self.index.get_exhibits("theme", "nonexistent"), [])
        self.assertEqual(self.index.get_exhibits("object_type", "unicorn"), [])
        self.assertEqual(self.index.get_exhibits("era", "3000s"), [])
        self.assertEqual(self.index.get_exhibits("maker", "Nobody"), [])
        self.assertEqual(self.index.get_exhibits("unknown-kind", "all"), [])

    def test_curated_highlights_deduplicate_images_and_respect_rights(self) -> None:
        highlights = self.index.curated_highlights(
            "theme", "pioneers", limit=8, require_complete_rights=True
        )
        self.assertEqual(len(highlights), 8)
        self.assertEqual(len({e.image_url for e in highlights}), 8)
        self.assertTrue(all(has_complete_image_rights(e) for e in highlights))

    def test_filter_exhibits_and_surprise_me(self) -> None:
        uk = self.index.get_exhibits("theme", "made-in-britain")
        uk_ferranti_70s = self.index.filter_exhibits(
            uk, era_key="micro-boom", maker_group="Ferranti"
        )
        self.assertGreater(len(uk_ferranti_70s), 0)
        for item in uk_ferranti_70s:
            self.assertEqual(self.index.era_for(item), "micro-boom")

        pick_a = self.index.surprise_exhibit(random.Random(42))
        pick_b = self.index.surprise_exhibit(random.Random(42))
        self.assertIsNotNone(pick_a)
        self.assertEqual(pick_a, pick_b)


class TestCollectionIndexSynthetic(unittest.TestCase):
    """Focused unit tests with synthetic exhibits."""

    def test_empty_dataset_handled_gracefully(self) -> None:
        idx = CollectionIndex([])
        self.assertEqual(idx.total_count, 0)
        self.assertEqual(idx.get_exhibits("all", "all"), [])
        self.assertEqual(idx.curated_highlights("theme", "pioneers"), [])
        self.assertIsNone(idx.surprise_exhibit())

    def test_rights_filter_excludes_unlicensed_item(self) -> None:
        licensed = _make_exhibit(uid="co-ok")
        unlicensed = _make_exhibit(uid="co-no-rights", image_licence=None)
        idx = CollectionIndex([licensed, unlicensed], min_object_type_count=1)
        filtered = idx.filter_exhibits(
            idx.get_exhibits("all", "all"), require_complete_rights=True
        )
        self.assertEqual([e.uid for e in filtered], ["co-ok"])


if __name__ == "__main__":
    unittest.main()
