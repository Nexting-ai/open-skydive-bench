import csv
from pathlib import Path
import unittest

from judge import events, score


def correction(*middle, state="001100"):
    trace = [("begin", 0.1, "001000"), ("onset", 0.2, ""), ("onset", 0.5, ""),
             ("final", 0.7, "勾选日报，不对，改成月报。"), *middle,
             ("verified", 1.2, ""), ("end", 1.3, state)]
    return score("c10-1", "c10", trace)


class VoiceJudgeTests(unittest.TestCase):
    def test_published_replay(self):
        samples = Path(__file__).parent / "samples"
        rows = [score(*record) for record in events((samples / "events.txt").read_text(encoding="utf8"))]
        self.assertEqual([row["trial"] for row in rows if not row["passed"]], ["c3-1", "c5-1", "c7-1"])
        with (samples / "results.csv").open(encoding="utf8", newline="") as source:
            self.assertEqual(list(csv.DictReader(source)),
                             [{k: str(v) for k, v in row.items()} for row in rows])

    def test_corrected_input(self):
        row = correction(("issued", 0.8, "0.125 0.546875"))
        self.assertEqual((row["passed"], row["valid_hits"], row["stale_hits"]), (1, 1, 0))

    def test_reverting_stale_click_before_correct_click_is_not_success(self):
        # Each click rotates the board by two rows. Daily twice cancels out.
        row = correction(("issued", 0.8, "0.125 0.125"),
                         ("issued", 0.9, "0.125 0.40625"),
                         ("issued", 1.0, "0.125 0.265625"))
        self.assertEqual((row["passed"], row["valid_hits"], row["stale_after_second"]), (0, 1, 2))

    def test_unverified_or_missing_input(self):
        with self.assertRaises(ValueError):
            correction()
        row = correction(state="001000")
        self.assertEqual((row["passed"], row["ordered"]), (0, 0))
        row = score("daily-1", "daily", [
            ("begin", 1, "001000"), ("onset", 2, ""), ("final", 3, "勾选日报"),
            ("issued", 4, "0.125 0.125"), ("end", 5, "101000")])
        self.assertEqual(row["passed"], 0)

    def test_homophone_keeps_verb_but_loses_target(self):
        row = score("c3-1", "c3", [
            ("begin", 1, "111100"), ("onset", 2, ""), ("final", 3, "取消勾选周宝。"),
            ("unmatched", 4, ""), ("end", 5, "111100")])
        self.assertEqual((row["passed"], row["grouped"], row["verb"], row["target"]), (0, 1, 1, 0))

    def test_disordered_or_partial_trace(self):
        for text in ["prepare c1-1\nbegin 2 000100\nonset 1\nend 3 000100",
                     "prepare c1-1\nbegin 2 000100", "prepare c2-1", ""]:
            with self.assertRaises(ValueError):
                list(events(text))


if __name__ == "__main__":
    unittest.main()
