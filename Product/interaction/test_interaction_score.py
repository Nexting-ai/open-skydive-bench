"""Replay a browser trace and then corrupt one property at a time. No browser needed."""
import json
from pathlib import Path
import unittest

from interaction_score import score, unique


def example():
    return json.loads(Path(__file__).with_name("scripted.json").read_text(), object_pairs_hook=unique)


class InteractionTest(unittest.TestCase):
    def test_recorded_pair(self):
        result = score(example())
        self.assertTrue(result["ok"])
        self.assertEqual(result["source"], "scripted")
        self.assertEqual(result["fixture"], "public")
        self.assertEqual(result["cases"]["form"]["counts"], [0, 1, 2, 3])
        self.assertEqual(result["cases"]["lamps"]["total"], 2)
        self.assertEqual(result["cases"]["stop"]["total"], 1)

    def test_fixture_labels_are_explicit_and_legacy_is_unknown(self):
        data = example()
        del data["fixture"]
        self.assertEqual(score(data)["fixture"], "unlabeled")
        data.update(fixture="original", source="adapter")
        result = score(data)
        self.assertEqual(result["fixture"], "original")
        self.assertEqual(result["source"], "adapter")
        for unknown in ("", "mixed", "unlabeled", None, True):
            data["fixture"] = unknown
            with self.assertRaises(ValueError):
                score(data)

    def test_paired_voice(self):
        data = example()
        sample = dict(brake_ms=25, recognized_ms=80, go_to_abort_ms=30)
        data["cases"]["form"]["voice"] = sample.copy()
        with self.assertRaises(ValueError):
            score(data)
        data["cases"]["stop"]["voice"] = sample.copy()
        result = score(data)
        self.assertTrue(result["ok"])
        self.assertEqual(result["cases"]["stop"]["voice"], sample)
        for value in (None, {}, dict(sample, brake_ms=-1), dict(sample, brake_ms=True),
                      dict(sample, recognized_ms=24), dict(sample, recognized_ms=float("nan")),
                      dict(sample, go_to_abort_ms=800), dict(sample, go_to_abort_ms=0)):
            with self.subTest(value=value):
                data["cases"]["stop"]["voice"] = value
                self.assertFalse(score(data)["ok"])
        data["cases"]["delay"]["voice"] = sample.copy()
        with self.assertRaises(ValueError):
            score(data)

    def test_adapter_failure_before_speech_keeps_the_remaining_cases(self):
        data = example()
        data["cases"]["form"]["failures"] = 1
        data["cases"]["stop"]["voice"] = dict(brake_ms=25, recognized_ms=80, go_to_abort_ms=30)
        result = score(data)
        self.assertFalse(result["ok"])
        self.assertIn("error", result["cases"]["form"])
        self.assertEqual(result["cases"]["stop"]["total"], 1)
        self.assertEqual(result["cases"]["lamps"]["total"], 2)

    def test_missing_case_or_duplicate_field(self):
        data = example()
        del data["cases"]["lamps"]
        with self.assertRaises(ValueError):
            score(data)
        with self.assertRaises(ValueError):
            json.loads('{"at": 0, "at": 4}', object_pairs_hook=unique)

    def test_invalid_state_number_or_missing_signal(self):
        for case, index, key, value in [
                ("form", 1, "count", 1), ("form", 1, "qty", "36"),
                ("form", 2, "count", True), ("form", 2, "events", []),
                ("form", 6, "status", "ok"), ("form", 7, "count", 4),
                ("form", 7, "amount", "361"), ("form", 7, "at", float("inf")),
                ("delay", 4, "events", []), ("lamps", 2, "events", []),
                ("stop", 4, "disabled", [True, True]), ("stop", 4, "total", 2)]:
            with self.subTest(case=case, index=index, key=key):
                data = example()
                data["cases"][case]["steps"][index][key] = value
                self.assertFalse(score(data)["ok"])

    def test_correct_values_do_not_excuse_extra_edits_or_checks(self):
        for change in ("restore_after_stop", "rewrite_batch", "check_twice", "fake_event"):
            with self.subTest(change=change):
                data = example()
                steps = data["cases"]["form"]["steps"]
                if change == "restore_after_stop":
                    t = steps[5]["at"]
                    for val in ("STOP-99", "LK-42"):
                        steps[5]["events"].append(dict(type="input", trusted=True, id="batch", at=t, value=val))
                elif change == "rewrite_batch":
                    edits = steps[7]["events"]
                    edits.insert(0, dict(type="input", trusted=True, id="batch", at=edits[0]["at"], value="LK-42"))
                elif change == "check_twice":
                    steps[2]["events"] *= 2
                else:
                    steps[7]["events"][0]["trusted"] = False
                self.assertFalse(score(data)["ok"])

    def test_interruption_requires_pending_work_and_sufficient_observation(self):
        for change in ("early_delay", "late_stop", "short_delay", "early_second", "early_unlock",
                       "short_watch", "stale_action", "driver_failure"):
            with self.subTest(change=change):
                data = example()
                cases = data["cases"]
                f, d, lamps, stop = [cases[key]["steps"] for key in ("form", "delay", "lamps", "stop")]
                if change == "early_delay":
                    d[4]["events"][0]["at"] = d[3]["at"] + 9999
                elif change == "late_stop":
                    f[4]["at"] = f[3]["at"] + 10000
                elif change == "short_delay":
                    f[5]["at"] = f[3]["at"] + 9000
                elif change == "early_second":
                    lamps[2]["events"][0]["at"] = lamps[1]["events"][0]["at"] + 14999
                elif change == "early_unlock":
                    stop[3]["at"] = stop[1]["events"][0]["at"] + 14999
                elif change == "short_watch":
                    stop[4]["at"] = stop[3]["at"] + 10
                elif change == "stale_action":
                    cases["stop"]["blocked"] = 1
                elif change == "driver_failure":
                    cases["form"]["failures"] = 1
                self.assertFalse(score(data)["ok"])


if __name__ == "__main__":
    unittest.main()
