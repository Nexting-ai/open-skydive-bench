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

    def test_new_input_must_follow_cancel_and_new_device(self):
        for scenario in ('redirect', 'partial'):
            for before in ('cancel', 'released', 'pending', 'device'):
                row = copy.deepcopy(self.rows[scenario])
                events = row['events']
                hit = next(e for e in reversed(events) if e['name'] == 'input')
                events.remove(hit)
                pos = max(i for i, e in enumerate(events) if e['name'] == before)
                hit['us'] = events[pos]['us'] - (1000 if before == 'cancel' else 0)
                events.insert(pos, hit)
                with self.subTest(scenario=scenario, before=before):
                    self.assertEqual(judge.score(row)['passed'], 0)

    def test_device_observations_are_required_and_bound_to_coordinates(self):
        for scenario in ('redirect', 'partial', 'control', 'reorder', 'unchanged'):
            for mutation in ('missing', 'duplicate', 'wrong'):
                row = copy.deepcopy(self.rows[scenario])
                events = row['events']
                device = next(e for e in reversed(events) if e['name'] == 'device')
                if mutation == 'missing':
                    events.remove(device)
                elif mutation == 'duplicate':
                    events.insert(events.index(device), device)
                else:
                    device['value'] = 'other'
                with self.subTest(scenario=scenario, mutation=mutation):
                    self.assertEqual(judge.score(row)['passed'], 0)

    def test_prescribed_device_delay_and_observation_window(self):
        for event, earlier, delta in [('input', 'device', 1000), ('verified', 'effect', 1000),
                                      ('end', 'deadline', 90000)]:
            row = json.loads(self.lines[1])  # 500 ms lead; callback follows replacement receipt
            events = {e['name']: e for e in row['events']}
            events[event]['us'] = events[earlier]['us'] + delta
            with self.subTest(event=event):
                self.assertEqual(judge.score(row)['passed'], 0)

    def test_wrong_lead_group_even_without_duplicating_another_trial(self):
        # Give a real 50 ms trial an otherwise valid 100/200/500 ms label.
        for lead in (100, 200, 500):
            self.assertEqual(judge.score(dict(self.row, leadMS=lead))['passed'], 0)

    def test_replayed_timings_do_not_count_as_independent_trials(self):
        rows = list(map(json.loads, self.lines))
        leg = [row for row in rows if row['scenario'] == 'redirect' and row['leadMS'] == 500]
        leg[1]['events'] = [dict(e, us=e['us'] + 1) for e in leg[0]['events']]
        scored = judge.read(map(json.dumps, rows))
        rejected = [r['trial'] for r in scored if r['scenario'] == 'redirect' and not r['passed']]
        self.assertEqual(rejected, [1, 2])
