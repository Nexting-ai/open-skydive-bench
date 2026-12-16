"""Synthetic protocol tests. No devices, network or agent clients."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import score


def trace(gaps=(), window=60_000, source='provider'):
    rows = [dict(event='start', at=0, source=source, model='test')]
    at = 3000
    for i, gap in enumerate([0, *gaps], 1):
        at += gap
        key = score.ARROWS[i % 4]
        rows.extend([dict(event='target', at=at-(2000 if i == 1 else 90), id=i, expected=key),
                     dict(event='request', at=at-70, id=i),
                     dict(event='decision', at=at-10, id=i, key=key),
                     dict(event='hit', at=at, id=i, key=key)])
    return rows + [dict(event='end', at=3000+window)]


class Protocol(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'run.jsonl'

    def report(self, rows, window=60_000):
        self.path.write_text(''.join(json.dumps(r)+'\n' for r in rows))
        return score.score(self.path, window)

    def rejected(self, rows):
        r = self.report(rows)
        self.assertFalse(r['ok'] or r['completed_minute'] or r['provider_minute'], r)

    def test_full_minute_separates_startup_and_all_six_key_edges(self):
        rows = trace([100]*5+[170]+[100]*5+[1001, 1000])
        rows[-1]['at'] += 20
        r = self.report(rows)
        self.assertTrue(r['ok'] and r['completed_minute'] and r['provider_minute'], r)
        self.assertEqual((r['first_hit_ms'], r['first_target_to_hit_ms']), (3000, 2000))
        self.assertEqual((r['hits'], r['targets'], r['unfinished']), (14, 14, None))
        self.assertEqual(r['warm_target_to_hit_ms']['max'], 90)
        self.assertEqual(r['request_to_decision_ms']['median'], 60)
        self.assertEqual(r['decision_to_hit_ms']['median'], 10)
        self.assertEqual(r['hit_interval_ms']['n'], 13)
        self.assertEqual(r['hit_interval_ms']['over_170_ms'], 2)
        self.assertEqual(r['hit_interval_ms']['over_1000_ms'], 1)
        self.assertEqual(r['within_six_ms']['n'], 11)
        self.assertEqual(r['between_six_ms']['n'], 2)
        self.assertEqual(r['boundaries'], [dict(after_hit=6, next_hit=7, gap_ms=170),
                                           dict(after_hit=12, next_hit=13, gap_ms=1001)])
        self.assertEqual((r['tail_idle_ms'], r['observed_ms']), (56829, 60020))

    def test_pending_target_never_counts_as_a_hit(self):
        for n, stage in enumerate(['request', 'decision', 'hit'], 1):
            rows = trace([100]*6, source='loopback')
            rows = rows[:1+6*4+n]+rows[-1:]
            r = self.report(rows)
            self.assertTrue(r['ok'] and r['completed_minute'], r)
            self.assertFalse(r['provider_minute'])
            self.assertEqual((r['hits'], r['targets'], r['between_six_ms']['n']), (6, 7, 0))
            self.assertEqual(r['unfinished'], dict(id=7, waiting_for=stage, elapsed_ms=59490))
            self.assertEqual(r['request_to_decision_ms']['n'], 6+(n == 3))

    def test_short_cli_sample_is_never_formal(self):
        self.rejected(trace([170], window=1000))
        for args, expected_rc in [([], 1), (['--window-ms', '1000'], 0)]:
            cmd = [sys.executable, '-B', score.__file__, self.path, *args]
            proc = subprocess.run(cmd, capture_output=True, text=True)
            r = json.loads(proc.stdout)
            self.assertEqual(proc.returncode, expected_rc)
            self.assertFalse(r['provider_minute'] or r['completed_minute'])

    def test_reject_reuse_failure_wrong_arrow_and_invalid_time(self):
        for i, change in [(0, dict(source='unknown')), (0, dict(at=.1)), (1, dict(id=True)),
                          (1, dict(expected='none')), (2, dict(at=900)), (3, dict(key='left')),
                          (4, dict(key='left')), (5, dict(id=1)), (6, dict(id=1)),
                          (7, dict(event='failed')), (8, dict(at=float('nan'))),
                          (8, dict(at=63000)), (-1, dict(at=62999.9)), (-1, dict(at=float('inf'))),
                          (-1, dict(ok=False)), (-1, dict(error='timeout'))]:
            with self.subTest(i=i, change=change):
                rows = trace([170])
                rows[i].update(change)
                self.rejected(rows)

    def test_incomplete_and_duplicate_events(self):
        repeated = trace([170])
        repeated[5]['expected'] = repeated[7]['key'] = repeated[8]['key'] = repeated[1]['expected']
        self.rejected(repeated)
        rows = trace()
        for broken in [[], rows[:1]+rows[-1:], rows[:-1], rows[1:], rows+rows[-1:],
                       rows[:2]+rows[3:], rows[:3]+rows[2:], rows[:4]+rows[3:], rows[:5]+rows[4:]]:
            self.rejected(broken)
        self.report(rows)
        self.path.write_text(self.path.read_text().replace('"id": 1', '"id": 2, "id": 1', 1))
        self.assertFalse(score.score(self.path)['ok'])


if __name__ == '__main__':
    unittest.main()
