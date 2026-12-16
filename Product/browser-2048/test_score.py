"""Synthetic logs for testing the scorer only. No browser, agents or network."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import score


def grid(*values):
    flat = list(values) + [0] * (16 - len(values))
    return [flat[i:i+4] for i in range(0, 16, 4)]


def trace(mode='batch'):
    stop = mode == 'stop'
    voice = [] if stop else [
        dict(event='connect', at=0), dict(event='ready', at=1), dict(event='audioEnd', at=4),
        dict(event='final', at=4.2, text='走六步'), dict(event='complete', at=30)]
    rows = []

    def put(name, at, **fields):
        rows.append(dict(event=name, at=at, **fields))

    if not stop:
        put('opensky_status', 4.7)
        put('opensky_start', 5)
    put('loaded', 5.8, board=grid(2, 2), score=0)
    put('observation', 6, board=grid(2, 2), score=0)
    if not stop:
        put('opensky_observe', 6.1)
        put('observation', 6.25, board=grid(2, 2), score=0)
    plans = [['left']] * 6 if mode == 'single' else [score.STOP_PLAN if stop else ['left']*6]
    t = 7
    for j, plan in enumerate(plans):
        if not stop:
            put('opensky_act', t-.2)
        put('plan', t-.1, keys=plan)
        for i, arrow in enumerate(plan[:2] if stop else plan):
            put('dispatch', t, key=arrow)
            stamp = 90000 + t*1000 + i
            changed = i+j < 2  # The second pixel response may be the first animation.
            put('keydown', t+.05, key=arrow, trusted=True, browser_key_ms=stamp,
                browser_effect_ms=stamp+20 if changed else None, dispatch_ms=2+i,
                effect_ms=22+i if changed else None, changed=changed, elapsed_ms=45)
            t += .13
        if stop:
            put('takeover', t)
            put('cancelled', t+.002)
            put('observation', t+.3, board=grid(*([0]*8), 2, 0, 0, 0, 4, 2), score=4)
        else:
            put('sent', t, count=len(plan))
            put('observation', t+.3, board=grid(4, 2), score=4)
            t += 2
    if not stop:
        put('opensky_stop', t)
    return voice, rows


def first(rows, name):
    return next(r for r in rows if r['event'] == name)


class OfflineScore(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def save(self, name, voice, rows):
        path = self.root/name
        path.mkdir(exist_ok=True)
        for tag, events in [('voice', voice), ('bridge', rows)]:
            (path/f'{tag}.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in events))
        return path

    def check_failure(self, voice, rows, mode='batch'):
        result = score.trial(self.save('sample', voice, rows), mode)
        self.assertFalse(result['ok'], result)
        self.assertIn('error', result)
        return result

    def test_batch(self):
        self.save('claude-batch01', *trace())
        row = score.report(self.root)['trials']['claude-batch01']
        self.assertTrue(row['ok'], row)
        self.assertEqual(row['trusted'], 6)
        self.assertEqual(row['browser_inter_key_ms'], [131]*5)
        self.assertEqual(row['inter_dispatch_ms'], [130]*5)
        self.assertEqual(row['audio_end_to_first_dispatch_ms'], 3000)
        self.assertEqual(row['observation_to_first_dispatch_ms'], 1000)
        self.assertEqual(row['audio_end_to_first_observation_ms'], 2000)
        self.assertEqual(row['key_to_pixel_ms'], [20, 20, None, None, None, None])
        self.assertEqual(row['effective_moves'], 1)
        self.assertEqual(row['final_score'], 4)
        self.assertEqual(row['changed_cells'], 1)

    def test_single(self):
        self.save('codex-single01', *trace('single'))
        report = score.report(self.root)
        self.assertTrue(report['trials']['codex-single01']['ok'])
        self.assertEqual(report['groups']['codex-single']['browser_inter_key_ms']['median'], 2130)
        self.assertEqual(report['groups']['codex-single']['browser_inter_key_ms']['within_170_ms'], 0)

    def test_protocol_differs_by_condition(self):
        self.check_failure(*trace('single'))
        self.check_failure(*trace(), 'single')
        voice, rows = trace()
        rows.pop()
        result = score.trial(self.save('no-stop', voice, rows), 'batch')
        self.assertTrue(result['ok'])
        self.assertFalse(result['explicit_stop'])

    def test_stop(self):
        voice, rows = trace('stop')
        self.save('stop01', voice, rows)
        row = score.report(self.root)['trials']['stop01']
        self.assertTrue(row['ok'], row)
        self.assertEqual(row['old_keys_after_takeover'], 0)
        self.assertEqual(row['takeover_to_cancelled_ms'], 2)
        self.assertNotIn('audio_end_to_first_dispatch_ms', row)
        rows.append(dict(event='dispatch', key='right', at=10))
        self.assertEqual(self.check_failure(voice, rows, 'stop')['old_keys_after_takeover'], 1)

    def test_rejected_and_missing_never_disappear(self):
        self.save('claude-batch01', *trace())
        voice, rows = trace()
        rejected = rows[:7] + [dict(event='rejected', at=7)]
        self.save('claude-batch02', voice, rejected)
        self.save('claude-pilot', voice, rejected)
        result = score.report(self.root)
        self.assertEqual(len(result['trials']), 9)
        self.assertEqual(result['trials']['claude-batch03']['error'], 'missing trial')
        self.assertEqual(result['extra_trials']['claude-pilot']['error'], 'rejected')
        group = result['groups']['claude-batch']
        self.assertEqual((group['passed'], group['failed']), (1, 2))
        self.assertEqual(group['browser_inter_key_ms']['n'], 5)
        self.assertEqual(group['browser_inter_key_ms']['within_170_ms'], 5)
        self.assertNotIn('走六步', json.dumps(result, ensure_ascii=False))

    def test_corrupt_trace(self):
        path = self.save('codex-batch01', *trace())
        (path/'voice.jsonl').write_text('{')
        self.assertFalse(score.trial(path, 'batch')['ok'])
        (path/'voice.jsonl').unlink()
        self.assertEqual(score.trial(path, 'batch')['error'], 'missing voice.jsonl')

    def test_inconsistent_voice(self):
        for patch in [dict(text='走两步'), dict(at=5), dict(at=float('nan')), dict(event='complete')]:
            voice, rows = trace()
            first(voice, 'final').update(patch)
            self.check_failure(voice, rows)

    def test_bad_evidence(self):
        for name, patch in [
            ('loaded', dict(score=4)), ('observation', dict(board=grid(0, 2, 2))),
            ('observation', dict(board=[[2, 2]])), ('plan', dict(keys=['bad']*6)),
            ('dispatch', dict(key='up')), ('keydown', dict(trusted=1)), ('keydown', dict(key='up')),
            ('keydown', dict(at=6)), ('keydown', dict(changed=False)),
            ('keydown', dict(browser_key_ms=5000, browser_effect_ms=5020)),
            ('keydown', dict(browser_key_ms=None)), ('keydown', dict(browser_effect_ms=5000)),
            ('keydown', dict(elapsed_ms=300)), ('sent', dict(count=1)), ('sent', dict(event='duplicate')),
        ]:
            with self.subTest(name=name, patch=patch):
                voice, rows = trace()
                first(rows, name).update(patch)
                self.check_failure(voice, rows)

    def test_mixed_spawns_and_merges(self):
        start = ([2, 2, 0], 0)
        # The same final tiles imply different spawn counts depending on score.
        self.assertEqual(score.effective(start, ([4, 4, 2], 4), 3), 2)
        self.assertEqual(score.effective(start, ([4, 4, 2], 8), 3), 3)
        for after, keys in [(([4, 4, 2], 8), 2), (([4, 4, 2], 12), 6),
                            (([4, 4, 2], 0), 6), (([4, 0, 0], 4), 1),
                            (([8, 0, 0], 12), 1)]:
            with self.assertRaises(score.Invalid):
                score.effective(start, after, keys)


if __name__ == '__main__':
    unittest.main()
