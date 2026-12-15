import copy
import csv
import json
from pathlib import Path
import unittest

import judge


SAMPLES = Path(__file__).resolve().parent / 'samples'


class PlanScores(unittest.TestCase):
    def setUp(self):
        self.lines = (SAMPLES/'before.jsonl').read_text().splitlines()
        self.rows = {r['scenario']: r for r in map(json.loads, self.lines)}
        self.row = self.rows['redirect']

    def test_replay_published_events(self):
        for path in sorted(SAMPLES.glob('*.jsonl')):
            with self.subTest(batch=path.name):
                scored = judge.read(path.read_text().splitlines())
                self.assertEqual(len(scored), 27)
                with path.with_suffix('.csv').open() as source:
                    self.assertEqual(list(csv.DictReader(source)),
                                     [{key: str(val) for key, val in row.items()} for row in scored])
                self.assertEqual([r['scenario'] for r in scored if not r['passed']],
                                 ['reuse_position'] if path.stem == 'before' else [])

    def test_replacement_measures_effect_and_verification_separately(self):
        result = judge.score(self.row)
        self.assertEqual(result['passed'], 1)
        self.assertEqual(result['old_effect_after_cancel'], 0)
        self.assertLess(result['cancel_receipt_ms'], result['writer_free_ms'])
        self.assertLess(result['writer_free_ms'], result['new_effect_ms'])
        self.assertLess(result['new_effect_ms'], result['new_verified_ms'])

    def test_no_late_old_input_even_if_final_state_looks_correct(self):
        events = self.row['events']
        after = next(i+1 for i, e in enumerate(events) if e['name'] == 'cancel')
        when = events[after-1]['us']
        events[after:after] = [dict(name='input', us=when, value='64,280'),
                               dict(name='effect', us=when, value=judge.OLD)]
        result = judge.score(self.row)
        self.assertEqual((result['old_input_after_cancel'], result['old_effect_after_cancel']), (1, 1))
        self.assertEqual(result['passed'], 0)

    def test_wrong_coordinates_cannot_pass_via_recorded_labels(self):
        row = self.rows['reorder']
        second = [e for e in row['events'] if e['name'] == 'input'][1]
        second['value'] = '64,136'
        self.assertEqual(judge.score(row)['passed'], 0)
        second['value'] = '200,300'
        self.assertRaises(ValueError, judge.score, row)

    def test_suppressed_or_unverified_change(self):
        for key in ('verified', 'blocked', 'effect'):
            row = copy.deepcopy(self.row)
            row['events'] = [e for e in row['events'] if e['name'] != key]
            with self.subTest(key=key):
                self.assertEqual(judge.score(row)['passed'], 0)
        row = self.rows['unchanged']
        next(e for e in row['events'] if e['name'] == 'receipt')['value'] = 'verified'
        self.assertEqual(judge.score(row)['passed'], 0)

    def test_disabled_before_enqueue_or_after_enqueue(self):
        self.assertEqual(judge.score(self.rows['disabled'])['passed'], 1)
        row = dict(scenario='disabled', trial=1, leadMS=0, checked=[],
                   events=[dict(name='rejected', us=1, value=''), dict(name='end', us=2, value='idle')])
        result = judge.score(row)
        self.assertEqual((result['passed'], result['receipts']), (1, 'rejected'))

    def test_missing_extra_or_invalid_clocks_fail(self):
        for lines in [self.lines[1:], self.lines+self.lines[:1], self.lines[:-1]+self.lines[:1]]:
            self.assertRaises(ValueError, judge.read, lines)
        for bad in (-1, float('nan'), 10000000):
            self.row['events'][1]['us'] = bad
            self.assertRaises(ValueError, judge.score, self.row)

    def test_first_effect_must_survive_partial_cancellation(self):
        row = self.rows['partial']
        self.assertEqual(judge.score(row)['passed'], 1)
        row['checked'] = [judge.NEW]
        self.assertEqual(judge.score(row)['passed'], 0)
