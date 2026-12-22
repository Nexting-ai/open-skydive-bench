import unittest

from offline_strategy import score


def trace(paced=False):
    lines = ["offline 1", "end0 2"]
    cases = [("每日新闻", 1, "010000"), ("天气预报", 3, "010100"),
             ("体育新闻", 0, "110100"), ("电影推荐", 2, "111100")]
    for n, (target, row, state) in enumerate(cases, 1):
        t = n*3
        if n == 2:
            lines.append(f"candidate2 {t-0.3}")
        lines.append(f"end{n} {t}")
        if paced and n in (2, 3):
            lines.append(f"advance{n} {t+0.001}")
        if n == 3:
            lines.append(f"candidate3 {t+0.05}")
        lines += [f"stable{n} {t+0.07}", f"transcript {n} 勾选{target}。", f"local{n} {t+0.071}",
                  f"opening{n} {t+0.072}"]
        if n in (2, 3):
            lines.append(f"prescan{n} {t+0.073}")
        lines += [f"frame{n} {t+0.132}", f"granted{n} {t+0.135}",
                  f"issued {t+0.165} 0.125 {(64+72*row)/512}", f"state {n} {state}",
                  f"localVerified{n} {t+0.182}", f"done{n} {t+0.2}"]
    return "\n".join(lines + ["offlineComplete 13"])


class OfflineStrategyTests(unittest.TestCase):
    def test_hit_measures_issued_input_including_the_frame_and_device(self):
        for paced in (True, False):
            rows = score(trace(paced), 60, paced)
            self.assertEqual([row["turn"] for row in rows], [1, 2, 3, 4])
            for row in rows:
                self.assertEqual(row["audio_end_to_transcript_ms"], 70)
                self.assertEqual(row["audio_end_to_hit_ms"], 165)
                self.assertEqual(row["input_end_to_completion_ms"], 200)
                self.assertEqual(row["route"], "local")

    def test_no_model_calls_or_missing_duplicate_and_misdirected_actions(self):
        for old, new in [("end1", "pipe 2.1\nend1"), ("天气预报", "体育新闻"),
                         ("勾选电影", "勾旋电影"), ("0.125", "0.75"), ("0.125", "nan"),
                         ("0.546875", "0.125"), ("state 2 010100", "state 2 010000"),
                         ("issued", "issued 3.14 0.125 0.125\nissued"), ("issued", "candidate"),
                         ("localVerified4", "localVerified3"), ("offlineComplete 13", "")]:
            with self.subTest(old=old, new=new), self.assertRaises(ValueError):
                score(trace().replace(old, new), 60, False)
        self.assertRaises(ValueError, score, trace()+"\nlaunched 42", 60, False)

    def test_impossible_timing_failed_cadence_and_no_invented_latency(self):
        self.assertRaises(ValueError, score, trace(True), 60, False)
        self.assertRaises(ValueError, score, trace(False), 60, True)
        self.assertRaises(ValueError, score, trace(), 250, False)
        for old, new in [("advance2 6.001", "advance2 6.06"), ("stable1 3.07", "stable1 2.99"),
                         ("candidate2 5.7\n", ""), ("issued 3.165", "issued 3.150"),
                         ("issued 3.165", "issued nan"), ("localVerified2 6.182", "localVerified2 6.17")]:
            with self.subTest(old=old, new=new), self.assertRaises(ValueError):
                score(trace(True).replace(old, new), 60, True)
