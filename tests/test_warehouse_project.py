from __future__ import annotations

import unittest
from pathlib import Path


class WarehouseProjectTests(unittest.TestCase):
    def test_each_mart_reads_one_source_without_cross_domain_joins(self) -> None:
        model_paths = sorted(
            (Path(__file__).parents[1] / "warehouse" / "models" / "marts").glob(
                "*.sql"
            )
        )
        self.assertEqual(len(model_paths), 3)
        for model_path in model_paths:
            sql = model_path.read_text(encoding="utf-8").casefold()
            with self.subTest(model=model_path.name):
                self.assertIn("{{ source(", sql)
                self.assertEqual(sql.count("{{ source("), 1)
                self.assertNotIn(" join ", sql)


if __name__ == "__main__":
    unittest.main()
