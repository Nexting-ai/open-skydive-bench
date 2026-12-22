"""All paired traces here are generated in memory and never published as runs."""

import json
import unittest
from pathlib import Path
from unittest.mock import Mock

if __package__:
    from . import pair, report
else:
    import pair
    import report


class Archive(unittest.TestCase):
    def test_report_keeps_protocols_separate(self):
        data = report.report()
        self.assertIsNone(data["paired_visual_60s"])
        self.assertIsNone(data["osworld_2_1"])
        self.assertIsNone(data["user_takeover"])
        self.assertIsNone(data["official_voice_latency"])
        fast = data["video_60s"]["fastest"]
        self.assertEqual(fast["visible_changes"], 322)
        self.assertEqual(fast["visible_mean_interval_ms"], 186.18)
        self.assertEqual(fast["card_mean_ms"], 178)
        codex = data["virtual_screenshots_60s"]["codex"]
        self.assertEqual((codex["hits"], codex["misses"]), (5, 5))
        self.assertEqual(codex["remaining_after_last_hit_ms"], 460.72)
        voice = data["virtual_keypad_800ms_gap"]
        self.assertEqual(voice["matching_candidate_before_end"], 9)
        self.assertEqual(voice["applied_before_end"], 0)
        self.assertEqual(voice["stop_without_guard"]["presses"], 3)
        self.assertEqual(voice["stop_without_guard"]["stopped"], 0)

    def test_actual_cli_turns_and_fixed_grammar(self):
        claude = report.sequential("claude")
        codex = report.sequential("codex")
        local = report.sequential("local")
        self.assertEqual(
            claude["turn_hit_medians_ms"][1:], [1622.351, 1651.017, 1748.384]
        )
        self.assertEqual(
            codex["turn_hit_medians_ms"][1:], [2543.376, 3572.604, 2849.981]
        )
        for result in (claude, codex):
            self.assertEqual(result["warm_hits"], 9)
            self.assertEqual(result["warm_within_170"], 0)
            self.assertGreater(result["observed_silence_median_ms"], 1700)
        self.assertEqual(local["warm_within_170"], 9)
        self.assertAlmostEqual(local["observed_silence_median_ms"], 802.519)

    def test_prepared_click_is_distinct_from_completion(self):
        data = report.prepared()
        self.assertEqual(
            data["claude"]["turn_hit_medians_ms"][1:], [142.215, 140.318, 143.726]
        )
        self.assertEqual(
            data["codex"]["turn_hit_medians_ms"][1:], [140.87, 142.201, 140.502]
        )
        self.assertEqual(sum(r["warm_within_170"] for r in data.values()), 30)
        self.assertEqual(
            sum(r["warm_completion_within_170"] for r in data.values()), 24
        )

    def test_sequential_requires_both_hit_and_silence(self):
        events = [
            {"event": name, "at": n * 1_000 + offset}
            for n in range(4)
            for name, offset in [("speech", 0), ("end_audio", 200), ("hit", 950)]
        ]
        self.assertEqual(report.silences(events), [800] * 3)
        for index, time in ((3, 999), (2, 1001)):
            bad = events.copy()
            bad[index] = {**events[index], "at": time}
            with self.assertRaises(ValueError):
                report.silences(bad)

    def test_changed_archive_is_rejected(self):
        with (
            unittest.mock.patch.dict(report.GRID_HASHES, {"codex": "0" * 64}),
            self.assertRaisesRegex(ValueError, "changed archive"),
        ):
            report.archived_grid("codex")

    def test_missing_switch_and_bad_clock(self):
        rows = report.read_rows(report.GRID / "visible.csv")
        with self.assertRaises(ValueError):
            report.visual(rows[:-1])
        rows[1]["frame"] = rows[0]["frame"]
        with self.assertRaises(ValueError):
            report.visual(rows)

    def test_miss_cannot_advance_target_or_reset_clock(self):
        rows = report.read_rows(report.GRID / "codex.csv")[:4]
        rows[3]["since_target_ms"] = "6016.07"
        with self.assertRaises(ValueError):
            report.screenshot_run(rows, [111, 215, 37])
        with self.assertRaises(ValueError):
            report.screenshot_run(rows[:3], [111, 215, 99])


def trace(official, **changes):
    data = {
        "client": "Skydive" if official else "OpenSkydive",
        "build": "fixture",
        "model_speed": "Default",
        "action_speed": "Balanced",
        "setup_ms": 111,
        "pair_id": "fixture",
        "host": "isolated",
        "board_sha256": "a" * 64,
        "prompt_sha256": "b" * 64,
        "seed": "0" * 64,
        "events": [[0, "show", 106], [60_000_000, "end", None]],
    }
    data.update(changes)
    path = Mock(spec=Path)
    path.read_text.return_value = json.dumps(data)
    return path


class Pairs(unittest.TestCase):
    def setUp(self):
        self.events = [
            [0, "show", 106],
            [10_000, "click", 50],
            [50_000, "click", 106],
            [52_000, "click", 106],
            [55_000, "show", 0],
            [60_000_000, "end", None],
        ]

    def test_miss_and_redraw(self):
        result = pair.score_pair(trace(True), trace(False, events=self.events))
        row = result["candidate"]
        self.assertEqual(row["wrong_clicks"], 1)
        self.assertEqual(row["hits"], 1)
        self.assertEqual(row["mean_hit_ms"], 50)
        self.assertEqual(row["clicks_during_redraw"], 1)
        self.assertEqual(row["no_target_ms"], 5)
        self.assertEqual(row["unfinished_target_age_ms"], 59945)

    def test_no_input_is_a_valid_failure(self):
        result = pair.score_pair(trace(True), trace(False))
        self.assertIsNone(result["candidate"]["mean_hit_ms"])
        self.assertEqual(result["skydive"]["unfinished_target_age_ms"], 60000)

    def test_unmatched_metadata(self):
        for key in pair.SHARED:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "unmatched"):
                pair.score_pair(trace(True), trace(False, **{key: "c" * 64}))

    def test_inconsistent_evidence(self):
        for i, event in enumerate(
            [
                [0, "show", 12],
                [0, "click", 3],
                [11_000, "show", 0],
                [51_000, "click", True],
                [55_000, "show", 99],
                [59_000_000, "end", None],
            ]
        ):
            events = self.events.copy()
            events[i] = event
            with self.subTest(event=event), self.assertRaises(ValueError):
                pair.score_pair(trace(True), trace(False, events=events))

    def test_swapped_duplicates_or_conflated_speed(self):
        for a, b in [
            (trace(False), trace(True)),
            (trace(True, events=self.events), trace(False, events=self.events)),
            (trace(True, model_speed="Fast"), trace(False)),
        ]:
            with self.assertRaises(ValueError):
                pair.score_pair(a, b)


if __name__ == "__main__":
    unittest.main()
