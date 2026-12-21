"""Mutate in-memory copies. No GPU, external media, file writes or runner imports."""

import unittest
from collections import Counter
from unittest.mock import patch

from evidence import check_run, fixtures, load, verify_guard
from scoring import score_track
from verify import HERE, verify


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.cases, self.masks = fixtures(HERE / "fixtures")
        self.run1 = load(HERE / "results/1-stream.json")
        self.tracks = {self.cases[t["id"]]["group"]: t for t in self.run1["tracks"]}

    def event(self, kind):
        return next(e for e in self.tracks["series"]["events"] if e["kind"] == kind)

    def reject(self, error):
        with self.assertRaisesRegex(ValueError, error):
            check_run(
                self.run1, 1, "stream", self.cases, self.masks, Counter(), Counter()
            )

    def test_published_results_and_negative_control(self):
        report, workload, guard = verify()
        self.assertEqual(
            report["text"]["followups"]["counts"], {"hit": 6, "missing": 3}
        )
        self.assertEqual(report["stream"]["followups"]["within"], 9)
        self.assertEqual(report["stream"]["stop"]["presses"], 3)
        self.assertEqual(report["stream"]["stop"]["stopped"], 0)
        self.assertEqual(workload["stream"]["counts"]["periodic"], 201)
        self.assertEqual(guard, 335.116)

    def test_duplicate_track(self):
        self.run1["tracks"][0] = self.run1["tracks"][1]
        self.reject("duplicated clip")

    def test_unrelated_policy(self):
        self.run1["policy"] = "host-stop-120ms"
        self.reject("protection policy")

    def test_lookahead(self):
        self.event("voice")["ms"] -= 1
        self.reject("future media")

    def test_extra_audio_samples_in_draft(self):
        self.event("draft")["samples_used"] += 320
        self.reject("media schedule")

    def test_incomplete_audio_tokens(self):
        self.event("prediction")["audio_tokens"] = 0
        self.reject("audio token")

    def test_candidate_substitution(self):
        self.event("apply")["key"] = "0"
        self.reject("unverified action")

    def test_action_from_stale_frame(self):
        self.event("apply")["scene"] += 1
        self.reject("stale")

    def test_incorrect_readback(self):
        self.event("readback")["keys"] = "0"
        self.reject("readback")

    def test_receipt_erased(self):
        self.tracks["series"]["events"].remove(self.event("receipt_committed"))
        self.reject("missing receipt")

    def test_early_guess_is_not_free(self):
        track = self.tracks["revise"]
        track["events"].insert(0, {"kind": "apply", "ms": 999, "key": "6"})
        score, _ = next(score_track(track, self.cases[track["id"]], "stream", 1))
        self.assertEqual(score["status"], "extra")
        self.assertTrue(score["old_pressed"])
        self.assertFalse(score["hit170"])

    def test_stop_replay_hides_applied_key(self):
        replay = load(HERE / "results/guard-replay.json")
        keys = {(r["run"], r["id"]): r["unprotected"] for r in replay["rows"]}
        row = replay["rows"][-1]
        row["events"].append({"kind": "apply", "ms": 3600, "key": "7"})
        row["protected"].append("7")
        with self.assertRaisesRegex(ValueError, "unsafe stop replay"):
            verify_guard(replay, self.cases, keys)

    def test_raw_trace_or_label_edited(self):
        from pathlib import Path

        original = Path.read_bytes
        for name in (
            "results/2-stream.json",
            "fixtures/private.json",
            "fixtures/activity.json",
        ):
            target = HERE / name
            with (
                self.subTest(name=name),
                patch.object(
                    Path,
                    "read_bytes",
                    lambda p, target=target: (
                        original(p) + (b" " if p == target else b"")
                    ),
                ),
                self.assertRaisesRegex(ValueError, "changed evidence"),
            ):
                verify()

    def test_latency_edited(self):
        from pathlib import Path

        original = Path.read_text

        def altered(path, **kwargs):
            data = original(path, **kwargs)
            return (
                data.replace("130.513", "10.001") if path.name == "timing.csv" else data
            )

        with (
            patch.object(Path, "read_text", altered),
            self.assertRaisesRegex(ValueError, "timing.csv"),
        ):
            verify()

    def test_summary_drops_stop_failures(self):
        def altered(path):
            data = load(path)
            if path.name == "summary.json":
                data["stream"]["stop"]["stopped"] = 3
            return data

        with (
            patch("verify.load", altered),
            self.assertRaisesRegex(ValueError, "summary.json"),
        ):
            verify()


if __name__ == "__main__":
    unittest.main()
