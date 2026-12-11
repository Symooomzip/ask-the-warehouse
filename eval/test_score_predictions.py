import json
from pathlib import Path
import tempfile
import unittest

from score_predictions import CASES, clean_sql, compare_rows, lenient_match, run_read_only, score


class ScoringTest(unittest.TestCase):
    def test_equivalent_numeric_values_match(self):
        self.assertTrue(compare_rows([(1, 42.0)], [(1.0, 42)], ordered=True))

    def test_order_matters_for_ordered_results(self):
        self.assertFalse(compare_rows([(2,), (1,)], [(1,), (2,)], ordered=True))
        self.assertTrue(compare_rows([(2,), (1,)], [(1,), (2,)], ordered=False))

    def test_clean_sql_strips_a_markdown_fence(self):
        self.assertEqual(clean_sql("```sql\nSELECT 1\n```"), "SELECT 1")
        self.assertEqual(clean_sql("  SELECT 2  "), "SELECT 2")

    def test_lenient_forgives_extra_columns_order_and_rounding(self):
        reference = [("Rabat", 10.5), ("Fes", 3.0)]
        self.assertTrue(lenient_match([(7, 10.504, "Rabat"), (9, 3, "Fes")], reference, ordered=True))
        self.assertTrue(lenient_match([("Fes", 3.0), ("Rabat", 10.5)], reference, ordered=False))
        self.assertTrue(lenient_match([("01", 4)], [(1, 4)], ordered=True))

    def test_lenient_still_rejects_wrong_answers(self):
        reference = [("Rabat", 10.5), ("Fes", 3.0)]
        self.assertFalse(lenient_match([("Fes", 3.0), ("Rabat", 10.5)], reference, ordered=True))
        self.assertFalse(lenient_match([("Rabat", 10.6), ("Fes", 3.0)], reference, ordered=False))
        self.assertFalse(lenient_match([("Rabat",), ("Fes",)], reference, ordered=False))
        self.assertFalse(lenient_match([("Rabat", 10.5)], reference, ordered=False))

    def test_generated_write_is_blocked(self):
        self.assertEqual(run_read_only("DELETE FROM fact_sales")[0], "blocked")
        self.assertEqual(run_read_only("WITH x AS (SELECT 1) DELETE FROM fact_sales")[0],
                         "execution_error")

    def test_complete_reference_predictions_pass_as_a_scorer_check(self):
        cases = json.loads(CASES.read_text(encoding="utf-8"))
        predictions = [
            {"id": case["id"], "language": language, "sql": case["sql"]}
            for case in cases for language in ("en", "fr")
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "predictions.jsonl"
            path.write_text("".join(json.dumps(row) + "\n" for row in predictions),
                            encoding="utf-8")
            report = score(path)
        self.assertEqual(report["evaluated"], len(predictions))
        self.assertEqual(report["passed"], len(predictions))
        self.assertEqual(report["lenient_passed"], len(predictions))


if __name__ == "__main__":
    unittest.main()
