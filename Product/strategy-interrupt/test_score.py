import json
from pathlib import Path
import unittest

from score import judge, score


def interruption():
    return [["begin", 1, "interrupt"], ["activity", 2], ["firstEnd", 3],
            ["final", 3.32, "勾选日报。"], ["opening1", 3.322],
            ["active", 3.33], ["revision", 3.331], ["activity", 3.391],
            ["cancelJob", 3.392, "1"], ["cancelled", 3.393, "1"], ["taskCancelled", 3.394, "1"], ["jobExit", 3.395, "1"],
            ["lastEnd", 4.24], ["final", 4.34, "勾选月报。"], ["opening2", 4.341],
            ["frame2", 4.401], ["granted2", 4.402], ["issued", 4.432, "0.125 0.546875"],
            ["verified", 4.450, "2"], ["jobExit", 4.451, "2"], ["end", 5.2, "001100"]]


def correction():
    return [["begin", 1, "pause100"], ["activity", 2], ["firstEnd", 3], ["revision", 3.1],
            ["lastEnd", 4.8], ["final", 5, "勾选日报，不对，改成月报。"], ["opening1", 5.001],
            ["frame1", 5.0015], ["granted1", 5.002], ["issued", 5.032, "0.125 0.546875"],
            ["verified", 5.052, "1"], ["jobExit", 5.053, "1"], ["end", 5.8, "001100"]]


class TimingTests(unittest.TestCase):
    def test_cancel_requested_before_job_retires(self):
        row = judge("interrupt", interruption())
        self.assertTrue(row["passed"])
        self.assertEqual(row["onset_to_cancel_request_ms"], 61)
        self.assertEqual(row["onset_to_first_exit_ms"], 64)
        self.assertEqual(row["end_to_target_ms"], 192)
        for key in ("active", "cancelJob", "cancelled", "taskCancelled", "jobExit", "issued", "verified", "frame2", "granted2"):
            altered = [e for e in interruption() if e[0] != key]
            self.assertFalse(judge("interrupt", altered)["passed"], key)

    def test_fast_brake_precedes_ordinary_activity(self):
        trial = interruption()
        trial.remove(["activity", 3.391])
        trial.insert(7, ["fastBrake", 3.35, "1"])
        self.assertTrue(judge("interrupt", trial)["passed"])
        trial[9][0] = "failed"
        self.assertFalse(judge("interrupt", trial)["passed"])

    def test_queued_is_not_the_same_as_already_running(self):
        trial = [r for r in interruption() if r[0] != "opening1"]
        row = judge("interrupt", trial)
        self.assertEqual(row["hits"], ["月报"])
        self.assertFalse(row["passed"])

    def test_stale_hit_before_and_after_revision(self):
        for at in (3.05, 3.15):
            trial = correction()
            self.assertTrue(judge("pause100", trial)["passed"])
            trial[9][2] = "0.125 0.828125"  # new month row after the old hit
            trial[-1][2] = "101100"
            trial.insert(3 if at < 3.1 else 4, ["issued", at, "0.125 0.125"])
            row = judge("pause100", trial)
            self.assertEqual(row["prior_hits_after_onset"], int(at > 3.1))
            self.assertEqual(row["prior_hits"], 1)
            self.assertEqual(row["hits"], ["日报", "月报"])
            self.assertFalse(row["passed"])

    def test_longer_pause_cannot_be_substituted(self):
        with self.assertRaises(ValueError):
            judge("pause400", correction())

    def test_no_policy_or_synthetic_clock(self):
        with self.assertRaises(ValueError):
            score(interruption())
        with self.assertRaises(ValueError):
            score([["connect", 0], ["ask", float("nan")]])

    def test_unauthorized_direction_and_expiry(self):
        path = Path(__file__).resolve().parent / "results" / "claude-before.json"
        events = json.loads(path.read_text())
        control = [r for r in events if r[0] == "policy"][0]
        original = control[2]
        policy = json.loads(original)
        policy["uncheck"].append("a5")
        control[2] = json.dumps(policy)
        with self.assertRaises(ValueError):
            score(events)
        control[2] = original
        events[-1][1] = control[1] + 50
        with self.assertRaises(ValueError):
            score(events)

    def test_reproduce_published_results(self):
        folder = Path(__file__).resolve().parent / "results"
        for client in ("claude-before", "codex-before", "claude-0", "codex-0", "claude-early60", "codex-early60", "claude-60", "codex-60"):
            events = json.loads((folder / (client + ".json")).read_text())
            self.assertEqual(score(events), json.loads((folder / (client + "-summary.json")).read_text()))


if __name__ == "__main__":
    unittest.main()
