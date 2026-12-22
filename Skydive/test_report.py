"""Test the recorded model benchmark and the separate, synthetic pair fixtures."""

import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

if __package__:
    from . import pair, report
else:
    import pair
    import report


class Archive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = report.report()
        cls.native, cls.stream = (cls.data["modes"][m] for m in ("native", "stream"))

    def test_only_raw_audio_inference_in_report(self):
        self.assertEqual(set(self.data), {"evidence", "modes", "paired", "limits"})
        self.assertEqual(set(self.data["modes"]), {"native", "stream"})
        self.assertEqual(self.data["evidence"]["model"], "Qwen/Qwen2.5-Omni-7B")
        self.assertEqual(self.data["evidence"]["ready_ms"], 20254.184)
        self.assertEqual(self.native["workload"]["model_calls"], 36)
        self.assertEqual(self.stream["workload"]["model_calls"], 237)
        self.assertEqual(
            self.stream["workload"]["finals_reusing_first_quiet_draft"], 36
        )
        raw = subprocess.check_output([sys.executable, "-B", report.__file__, "--json"])
        self.assertEqual(json.loads(raw), self.data)

    def test_paired_gain_is_not_a_difference_of_medians(self):
        self.assertEqual(self.data["paired"]["pairs"], 9)
        self.assertEqual(self.data["paired"]["both_correct"], 9)
        self.assertEqual(self.data["paired"]["median_native_minus_stream_ms"], 43.595)
        for result, medians, within, runs in (
            (self.native, [174.167, 173.12, 162.086], 3, 0),
            (self.stream, [130.137, 130.474, 119.853], 9, 3),
        ):
            self.assertEqual(
                [result["by_step"][step]["median"] for step in ("2", "3", "4")], medians
            )
            self.assertEqual(result["followups"]["within"], within)
            self.assertEqual(result["windows"], runs)

    def test_confirmation_wait_and_early_drafts(self):
        for result, duration, delay, early in (
            (self.native, 43.580, 43.760, 0),
            (self.stream, 41.863, 0.150, 9),
        ):
            f = result["followups"]
            self.assertEqual(f["median_final_inference_ms"], duration)
            self.assertEqual(f["median_confirmation_to_apply_ms"], delay)
            self.assertEqual(f["matching_candidate_before_end"], early)
            self.assertEqual(f["final_prediction_before_confirmation"], early)
            self.assertEqual(f["applied_before_end"], 0)

    def test_stop_failures_survive_revision_success(self):
        for result in (self.native, self.stream):
            self.assertEqual(result["flash"]["hits"], 6)
            self.assertEqual(result["cross"]["hits"], 12)
            self.assertEqual(result["revise"]["hits"], 3)
            self.assertEqual(result["revise"]["wrong_old"], 0)
            self.assertEqual(result["stop"]["n"], 3)
            self.assertEqual(result["stop"]["stopped"], 0)
            self.assertEqual(result["stop"]["presses"], 3)
        self.assertEqual(self.stream["revise"]["old_drafts"], 3)

    def test_scoring_never_opens_other_results(self):
        original = Path.read_bytes

        def read(path):
            if path.name.endswith("-text.json") or path.name == "guard-replay.json":
                self.fail(f"unexpected non-model input {path.name}")
            return original(path)

        with patch.object(Path, "read_bytes", read):
            self.assertEqual(report.report(), self.data)

    def test_software_cannot_supply_a_stop(self):
        load = report.evidence.load

        def substitute(path):
            data = load(path)
            if path.name == "1-stream.json":
                data["policy"] = "host-stop-120ms"
            return data

        with (
            patch.object(report.evidence, "load", substitute),
            self.assertRaisesRegex(ValueError, "protection policy"),
        ):
            report.report()

    def test_archive_tamper_aborts_report(self):
        source = Path.read_bytes

        def tamper(path):
            raw = source(path)
            return raw + b" " if path.name == "2-stream.json" else raw

        with (
            patch.object(Path, "read_bytes", tamper),
            self.assertRaisesRegex(ValueError, "changed evidence"),
        ):
            report.report()

    def test_cannot_substitute_key_for_model_prediction(self):
        load = report.evidence.load

        def change_key(path):
            data = load(path)
            if path.name == "1-native.json":
                action = next(
                    e for e in data["tracks"][0]["events"] if e["kind"] == "apply"
                )
                action["key"] = "9" if action["key"] != "9" else "0"
            return data

        with (
            patch.object(report.evidence, "load", change_key),
            self.assertRaisesRegex(ValueError, "unverified action"),
        ):
            report.report()

    def test_incomplete_unmatched_and_failed_pairs(self):
        row = {
            "id": "test",
            "run": 1,
            "step": 2,
            "expected": "7",
            "end_ms": 123,
            "lag_ms": 45,
            "status": "hit",
        }
        failed = dict(row, status="missing", lag_ms=None)
        data = report.paired_followups([row], [failed])
        self.assertEqual(data["pairs"], 1)
        self.assertEqual(data["both_correct"], 0)
        self.assertIsNone(data["median_native_minus_stream_ms"])
        for bad in ([row, row], [dict(row, run=2)], [dict(row, expected="8")], []):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                report.paired_followups([row], bad)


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
