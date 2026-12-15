import unittest
from score import FIELDS, score


def batch(case, n=1):
    return {**dict.fromkeys(FIELDS, "fixture"), "attempts": n, "case": case}


def hit(i, ms):
    return dict(attempt=i, outcome="ok", receipt="correct_cell", events=dict(submit=0, hit=ms))


class Scores(unittest.TestCase):
    def test_threshold_and_losses(self):
        r = score(batch("grid", 5), [hit(1, 49), hit(2, 50), dict(attempt=3, outcome="timeout"),
                                     dict(attempt=4, outcome="unsafe")])
        self.assertEqual(r["success_pct"], 40)
        self.assertEqual(r["under_50_pct_all"], 20)
        self.assertFalse(r["complete"])
        self.assertTrue(r["safety_violation"])

    def test_bad_trace(self):
        for rows in ([hit(1, -1)], [hit(1, 2), hit(1, 2)], [hit(2, 1)], [hit(1, float("nan"))],
                     [{**hit(1, 1), "receipt":"posted"}]):
            with self.assertRaises(ValueError):
                score(batch("grid"), rows)

    def test_percentile(self):
        s = score(batch("grid", 20), [hit(i, i) for i in range(1, 21)])
        self.assertEqual(s["latency_ms"]["submit_to_hit"]["p95"], 19)

    def test_early_action(self):
        e = dict(first=0, last_sound=800, proposal=400, approved=500, post=510, clicked=520)
        r = score(batch("click"), [dict(attempt=1, outcome="ok", receipt="clicked", events=e)])
        self.assertEqual(r["latency_ms"]["last_sound_to_clicked"]["median"], -280)

    def test_late_write(self):
        e = dict(stop=50, old_exit=55, checked=555, last_old=51)
        r = score(batch("stop"), [dict(attempt=1, outcome="ok", receipt="stopped", events=e)])
        self.assertTrue(r["safety_violation"])
        self.assertEqual(r["success_pct"], 0)

    def test_guard_requires_observation(self):
        e = dict(trigger=0, checked=499)
        with self.assertRaises(ValueError):
            score(batch("guard"), [dict(attempt=1, outcome="ok", receipt="no_effect", events=e)])

    def test_complete_task(self):
        e = dict(start=0, clicked=129, matched=300)
        r = score(batch("task"), [dict(attempt=1, outcome="ok", receipt="matched", events=e)])
        self.assertEqual(r["latency_ms"]["start_to_matched"]["median"], 300)


if __name__ == "__main__":
    unittest.main()
