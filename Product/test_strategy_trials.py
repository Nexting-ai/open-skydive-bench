import copy
import csv
import json
from pathlib import Path
import subprocess
import sys
import unittest

import strategy_trials

ROOT = Path(__file__).parent / 'strategy-results'


class StrategyEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.trials = json.loads((ROOT / 'observations.json').read_text())

    def sample(self, arm):
        return copy.deepcopy(next(trial for trial in self.trials.values()
                             if trial['arm'] == arm and trial['passed'] and not trial['paced']))

    def test_no_client_in_offline(self):
        example = self.sample('offline')
        example['actions'] = 'opensky_act 0'
        with self.assertRaises(ValueError):
            strategy_trials.score(example)

    def test_wrong_direction_even_if_decision_and_strategy_agree(self):
        example = self.sample('prepared')
        first = example['decisions']['1']['voice_strategy']
        for handle in list(first['check']):
            if example['handles']['1'][handle] == 'z9':
                first['check'].remove(handle)
                example['strategies']['1']['check'].remove('z9')
        with self.assertRaisesRegex(ValueError, 'outside agent strategy'):
            strategy_trials.score(example)

    def test_no_backfill_from_board(self):
        example = self.sample('prepared')
        example['decisions']['1'].pop('voice_strategy')
        with self.assertRaises(ValueError):
            strategy_trials.score(example)

    def test_online_no_reused_observation(self):
        example = self.sample('online')
        example['handles']['2'] = example['handles']['1']
        with self.assertRaises(ValueError):
            strategy_trials.score(example)

    def test_require_model_action_for_each_online_request(self):
        example = self.sample('online')
        example['actions'] = '\n'.join(example['actions'].splitlines()[:-3])
        with self.assertRaises(ValueError):
            strategy_trials.score(example)

    def test_rejected_extra_tool_in_text_control_does_not_score(self):
        example = self.trials['claude-zeroEnd']
        self.assertFalse(example['passed'])
        self.assertIn('rejected ', example['actions'])
        with self.assertRaises(ValueError):
            strategy_trials.score(example)

    def test_published_scores(self):
        latest = [t for t in self.trials.values() if t['build'] == 'packet' and t['frame_ms'] == 60]
        self.assertEqual(sorted((t['arm'], t['client'], t['paced']) for t in latest), sorted(
            [('offline', 'none', p) for p in (False, True)] +
            [('prepared', c, p) for c in ('claude', 'codex') for p in (False, True)] +
            [('online', c, False) for c in ('claude', 'codex')]))
        self.assertTrue(all(t['passed'] for t in latest))
        zero = sorted((t['client'], t['arm'], t['passed']) for t in self.trials.values()
                      if t['frame_ms'] == 0)
        self.assertEqual(zero, [('claude', 'prepared', False), ('claude', 'prepared', True),
                                ('codex', 'prepared', True), ('none', 'offline', True)])
        data = subprocess.check_output([sys.executable, '-B', ROOT / 'rescore.py'], text=True)
        self.assertEqual(data, (ROOT / 'scores.csv').read_text())
        self.assertEqual({r['trial'] for r in csv.DictReader(data.splitlines())}, set(self.trials))
