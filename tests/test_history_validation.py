import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from backend import history_validation as h


class HistoryValidationTest(unittest.TestCase):
    def test_recompute_matches_committed_report(self):
        report = h.build()
        self.assertEqual(report, h.read_report())
        c = report["chicago"]
        self.assertEqual(c["scored_hours"]["holdout"], 17470)
        self.assertEqual(c["selected"], "1y")
        self.assertGreater(c["mae"]["holdout"]["20y"], c["mae"]["holdout"][c["baseline"]])
        self.assertTrue(c["holdout_beats_baseline"])
        self.assertEqual(report["india"]["status"], "insufficient_history")

    def test_checksum_rejects_bad_shard(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.csv.gz").write_bytes(b"bad")
            with self.assertRaisesRegex(ValueError, "checksum"):
                h.rows(root, {"file": "a.csv.gz", "sha256": "0"*64, "rows": 1})

    def test_gaps_and_zero_baseline(self):
        years = {y: 10 for y in range(1990, 2020)}
        del years[2012]
        self.assertEqual(len(h.contiguous_tail(years)), 7)
        self.assertEqual(h.annual_benchmark([(("IN",), years)])["eligible_series"], 0)
        report = h.annual_benchmark([(("IN",), {y: 10 for y in range(1990, 2020)})])
        self.assertEqual(report["holdout_ties"], 1)
        self.assertIsNone(report["median_relative_mae"])

    def test_annual_model_selection_does_not_use_holdout(self):
        values = {y: y-1989 for y in range(1990, 2020)}
        prior = h.annual_benchmark([(("IN",), values)])
        for y in range(2017, 2020):
            values[y] = 1000
        after = h.annual_benchmark([(("IN",), values)])
        self.assertEqual(prior["selected"], after["selected"])

    def test_stale_report_fails_closed(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("global-history/manifest.json", "india/2012/manifest.json"):
                f = root / name
                f.parent.mkdir(parents=True)
                f.write_bytes((h.ROOT/name).read_bytes())
            (root/"history-validation.json").write_text(json.dumps(h.read_report()))
            self.assertEqual(h.read_report(root)["schema"], 1)
            (root/"global-history/manifest.json").write_text("{}")
            with self.assertRaisesRegex(ValueError, "out of date"):
                h.read_report(root)

