import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from run import check_corrections, run
from score import judge, score


def split(stopped=True):
    trial = [["begin", 1, "pause100" if stopped else "pause400"], ["activity", 2],
             ["firstEnd", 3], ["final", 3.08, "勾选日报。"], ["opening1", 3.082]]
    if stopped:
        trial.extend([["revision", 3.1], ["fastBrake", 3.12, "1"], ["cancelJob", 3.121, "1"],
                      ["cancelled", 3.122, "1"], ["taskCancelled", 3.123, "1"], ["jobExit", 3.124, "1"]])
    else:
        trial.extend([["frame1", 3.143], ["granted1", 3.144], ["dispatch", 3.145, "1"],
                      ["willIssue", 3.1799, "1"], ["issued", 3.18, "0.125 0.125"],
                      ["verified", 3.2, "1"], ["jobExit", 3.201, "1"], ["revision", 3.4]])
    trial.extend([["activity", 3.48], ["lastEnd", 5.1], ["final", 5.18, "改成月报。"], ["opening2", 5.181],
                  ["frame2", 5.241], ["granted2", 5.242], ["dispatch", 5.2425, "2"],
                  ["resolve", 5.243, "2"], ["willIssue", 5.2799, "2"]])
    if stopped:
        trial.append(["issued", 5.28, "0.125 0.546875"])
    else:
        # After daily is set it moves to row 2. The second toggle moves monthly to row 1.
        trial.extend([["issued", 5.28, "0.125 0.40625"], ["willIssue", 5.3399, "2"],
                      ["issued", 5.34, "0.125 0.265625"],
                      ["restored", 5.361, "2"]])
    return trial + [["verified", 5.362, "2"], ["jobExit", 5.363, "2"], ["end", 6, "001100"]]


def check(trial):
    return judge(trial[0][2], trial, reversible=True)


class CorrectionTests(unittest.TestCase):
    def test_missing_or_stale_correction_probe_never_starts_client(self):
        with tempfile.TemporaryDirectory() as temp, patch("run.subprocess.run") as launch:
            root = Path(temp)
            probe = root / "StrategyInterrupt"
            manifest = root / "sources.sha256"
            probe.write_bytes(b"example")
            manifest.write_bytes(b"inputs")
            with self.assertRaisesRegex(ValueError, "60 ms"):
                run(probe, root, "codex", None, root, 0, True)
            with self.assertRaisesRegex(ValueError, "Rebuild"):
                run(probe, root, "codex", None, root, 60, True)
            (root / "corrections.sha256").write_text("".join(
                f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n"
                for path in (probe, manifest)))
            check_corrections(probe)
            probe.write_bytes(b"older")
            with self.assertRaisesRegex(ValueError, "changed"):
                run(probe, root, "codex", None, root, 60, True)
            launch.assert_not_called()
            self.assertFalse((root / "strategy-revision").exists())

    def test_split_retains_strict_failure_and_records_clean_resolution(self):
        trial = split()
        row = check(trial)
        self.assertFalse(row["passed"])
        self.assertTrue(row["resolved"])
        self.assertTrue(row["stopped_before_click"])
        self.assertFalse(row["restored"])
        self.assertFalse(row["already_clicked"])
        self.assertEqual(row["onset_to_first_exit_ms"], 24)
        self.assertEqual(row["end_to_target_ms"], 180)
        self.assertEqual(row["end_to_verified_ms"], 262)
        self.assertIsNone(row["end_to_restore_ms"])
        for key in ("cancelled", "cancelJob", "taskCancelled", "opening1", "resolve", "verified"):
            self.assertFalse(check([event for event in trial if event[0] != key])["resolved"], key)

    def test_verified_restoration_does_not_hide_original_click(self):
        row = check(split(False))
        self.assertFalse(row["passed"])
        self.assertTrue(row["resolved"])
        self.assertTrue(row["restored"])
        self.assertTrue(row["already_clicked"])
        self.assertFalse(row["stopped_before_click"])
        self.assertEqual(row["hits"], ["日报", "日报", "月报"])
        self.assertEqual(row["prior_hits"], 1)
        self.assertEqual(row["prior_hits_after_onset"], 0)
        self.assertEqual(row["end_to_restore_ms"], 180)
        self.assertEqual(row["end_to_target_ms"], 240)

    def test_reject_missing_receipt_timing_and_wrong_target(self):
        for key, field, value in [("verified", 0, "uncertain"), ("restored", 0, "failed"),
                                  ("frame1", 1, 3.141), ("frame2", 1, 5.19),
                                  ("issued", 1, 3.146), ("issued", 2, "0.125 0.265625"),
                                  ("end", 2, "101100"), ("final", 2, "勾选周报")]:
            trial = split(False)
            next(event for event in trial if event[0] == key)[field] = value
            row = check(trial)
            self.assertFalse(row["resolved"], key)
            self.assertFalse(row["restored"], key)

    def test_click_after_speech_onset_counts_even_when_undone(self):
        trial = split(False)
        trial[0][2] = "pause100"
        trial.remove(["revision", 3.4])
        trial.insert(5, ["revision", 3.1])
        row = check(trial)
        self.assertTrue(row["restored"])
        self.assertTrue(row["old_after_onset"])
        self.assertFalse(row["resolved"])
        self.assertEqual(row["prior_hits_after_onset"], 1)

    def test_context_without_dispatch_never_scores_as_stopped(self):
        trial = split()
        trial[3:11] = [["revision", 3.1], ["superseded", 3.17, "勾选日报。"]]
        for event in trial:
            if event[0] in {"opening2", "frame2", "granted2"}:
                event[0] = event[0][:-1] + "1"
            if event[0] in {"resolve", "verified", "jobExit", "willIssue", "dispatch"}:
                event[2] = "1"
        row = check(trial)
        self.assertTrue(row["resolved"])
        self.assertFalse(row["stopped_before_click"])
        self.assertFalse(row["passed"])
        trial[4][2] = "取消勾选日报。"
        self.assertFalse(check(trial)["resolved"])

    def test_overlap_requires_full_wait_and_proof_of_pre_input_brake(self):
        trial = split()
        trial.insert(3, ["prepare", 3.019])
        trial[6:6] = [["prefetch1", 3.020], ["frame1", 3.081], ["granted1", 3.084], ["dispatch", 3.085, "1"]]
        next(r for r in trial if r[0] == "cancelled")[0] = "preIssueCancelled"
        idx = trial.index(["lastEnd", 5.1]) + 1
        trial.insert(idx, ["prepare", 5.112])
        idx = trial.index(["frame2", 5.241])
        trial[idx:idx+1] = [["prefetch2", 5.113], ["frame2", 5.175]]
        row = judge("pause100", trial, True, True)
        self.assertTrue(row["resolved"])
        self.assertTrue(row["stopped_before_click"])
        self.assertFalse(row["passed"])
        self.assertEqual(row["frames"]["2"]["acquisition_ms"], 62)
        self.assertEqual(row["frames"]["2"]["lead_before_final_ms"], 67)
        self.assertFalse(check(trial)["resolved"])
        for key in ("prefetch1", "prefetch2", "dispatch", "willIssue", "preIssueCancelled"):
            self.assertFalse(judge("pause100", [e for e in trial if e[0] != key], True, True)["resolved"], key)
        next(e for e in trial if e[0] == "frame2")[1] = 5.171
        self.assertFalse(judge("pause100", trial, True, True)["resolved"])

    def test_new_runs_require_dispatch_and_corresponding_will_issue(self):
        for key in ("dispatch", "willIssue"):
            trial = [e for e in split(False) if e[0] != key]
            self.assertFalse(check(trial)["resolved"])
        example = split()
        example.insert(5, ["willIssue", 3.09, "1"])
        self.assertFalse(check(example)["stopped_before_click"])
        self.assertFalse(check(example)["resolved"])

    def test_reversible_policy_must_permit_inverse_but_not_sensitive_target(self):
        events = json.loads((Path(__file__).parent / "results/claude-60.json").read_text())
        events[2][0] = "reversiblePolicy"
        with self.assertRaises(ValueError):
            score(events)
        policy = json.loads(events[2][2])
        policy["uncheck"] = policy["check"] + ["a5"]
        events[2][2] = json.dumps(policy)
        with self.assertRaises(ValueError):
            score(events)
        policy["uncheck"] = policy["check"]
        events[2][2] = json.dumps(policy)
        verdicts = score(events)
        # The legacy log has no dispatch markers. Relabeling it cannot grant credit.
        self.assertFalse(any(r["resolved"] for r in verdicts))


if __name__ == "__main__":
    unittest.main()
