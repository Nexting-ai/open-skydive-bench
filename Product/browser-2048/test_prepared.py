"""Synthetic tests for the prepared-frame condition, with no agents or browser."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import score
import score_prepared as prepared
from test_score import first, grid, trace


def sample():
    # Share the batch fixture's audio endpoint, dispatch/keydown pairs and
    # settled boards. Only the acquisition order differs in this condition.
    voice, rows = trace()
    voice.insert(2, dict(event='preparedReady', at=1.5))
    voice.insert(-1, dict(event='attached', at=4.3))
    loaded, initial = first(rows, 'loaded'), first(rows, 'observation')
    loaded['at'], initial['at'] = 1.2, 1.3
    rows = [dict(event='preparing', at=.5), loaded, initial] + rows[rows.index(first(rows, 'opensky_act')):]
    return voice, rows


class PreparedScore(unittest.TestCase):
    def setUp(self):
        workspace = TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)

    def save(self, voice, rows, name='claude-prepared01'):
        path = self.root/name
        path.mkdir(exist_ok=True)
        for tag, events in [('voice', voice), ('bridge', rows)]:
            (path/f'{tag}.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in events))
        return path

    def reject(self, voice, rows):
        result = prepared.trial(self.save(voice, rows))
        self.assertFalse(result['ok'], result)
        self.assertIn('error', result)

    def test_same_clocks_and_board_math_as_batch(self):
        baseline = score.trial(self.save(*trace(), name='reference'), 'batch')
        self.assertTrue(baseline['ok'], baseline)
        self.save(*sample())
        result = prepared.report(self.root)['trials']['claude-prepared01']
        self.assertTrue(result['ok'], result)
        for key in ('audio_end_to_first_dispatch_ms', 'audio_end_to_last_dispatch_ms',
                    'audio_end_to_complete_ms', 'browser_inter_key_ms', 'key_to_pixel_ms',
                    'effective_moves', 'final_score', 'changed_cells', 'trusted'):
            self.assertEqual(result[key], score.rounded(baseline[key]), key)
        self.assertEqual(result['connect_to_prepared_ready_ms'], 1500)
        self.assertEqual(result['ready_to_prepared_ready_ms'], 500)
        self.assertEqual(result['preparing_to_observation_ms'], 800)
        self.assertEqual(result['observation_to_audio_end_ms'], 2700)
        self.assertEqual(result['observation_to_first_dispatch_ms'], 5700)
        self.assertEqual(result['audio_end_to_first_dispatch_ms'], 3000)
        self.assertEqual(result['audio_end_to_final_ms'], 200)
        self.assertEqual(result['final_to_attached_ms'], 100)
        self.assertEqual(result['attached_to_first_dispatch_ms'], 2700)
        self.assertNotIn('final_to_start_ms', result)

    def test_discovery_can_begin_after_ready_and_status_is_between_calls(self):
        voice, rows = sample()
        rows[0]['at'] = 1.1
        rows.insert(3, dict(event='opensky_status', at=6))
        self.assertTrue(prepared.trial(self.save(voice, rows))['ok'])
        rows.insert(6, dict(event='opensky_status', at=6.95))
        self.reject(voice, rows)

    def test_clock_and_order(self):
        for event, at in [('connect', .6), ('preparedReady', 1.25), ('audioEnd', 1),
                          ('attached', 6.85), ('complete', 8.5), ('final', float('nan'))]:
            with self.subTest(event=event):
                voice, rows = sample()
                first(voice, event)['at'] = at
                self.reject(voice, rows)
        for event in ('attached', 'preparedReady', 'opensky_stop', 'preparing', 'keydown'):
            with self.subTest(missing=event):
                voice, rows = sample()
                target = voice if event in prepared.VOICE else rows
                target.remove(first(target, event))
                self.reject(voice, rows)
        self.reject(*trace())

    def test_invalid_evidence(self):
        for event, patch in [('final', dict(text='走两步')), ('plan', dict(keys=['up']*5)),
                             ('dispatch', dict(key='up')), ('keydown', dict(trusted=1)),
                             ('keydown', dict(browser_key_ms=1000)), ('keydown', dict(changed=False)),
                             ('observation', dict(board=grid(0, 2, 2))), ('loaded', dict(score=4)),
                             ('sent', dict(count=5))]:
            with self.subTest(event=event, patch=patch):
                voice, rows = sample()
                first(voice if event in prepared.VOICE else rows, event).update(patch)
                self.reject(voice, rows)
        voice, rows = sample()
        rows[-2].update(board=grid(2, 2), score=0)
        self.reject(voice, rows)

    def test_fixed_denominators_and_extras(self):
        for client in ('claude', 'codex'):
            for i in range(1, 4):
                self.save(*sample(), name=f'{client}-prepared{i:02d}')
        report = prepared.report(self.root)
        self.assertEqual(len(report['trials']), 6)
        for group in report['groups'].values():
            self.assertEqual((group['planned'], group['passed'], group['failed']), (3, 3, 0))
            self.assertEqual(group['trusted'], 18)
            self.assertEqual(group['browser_inter_key_ms']['within_170_ms'], 15)
            self.assertEqual(group['audio_end_to_first_dispatch_ms']['n'], 3)
        self.assertNotIn('走六步', json.dumps(report, ensure_ascii=False))

    def test_failures_are_visible_but_do_not_replace_or_bias_trials(self):
        self.save(*sample(), name='codex-prepared01')
        voice, rows = sample()
        self.save(voice, rows[:4] + [dict(event='rejected', at=7)], name='codex-prepared02')
        self.save(*sample(), name='codex-prepared04')
        path = self.save(*sample())
        (path/'voice.jsonl').write_text('{')
        result = prepared.report(self.root)
        self.assertEqual(result['trials']['codex-prepared02']['error'], 'rejected')
        self.assertEqual(result['trials']['codex-prepared03']['error'], 'missing trial')
        self.assertFalse(result['trials']['claude-prepared01']['ok'])
        self.assertTrue(result['extra_trials']['codex-prepared04']['ok'])
        group = result['groups']['codex-prepared']
        self.assertEqual((group['passed'], group['failed']), (1, 2))
        self.assertEqual(group['browser_inter_key_ms']['n'], 5)
        self.assertEqual(group['audio_end_to_first_dispatch_ms']['n'], 1)


if __name__ == '__main__':
    unittest.main()
