"""Synthetic traces for score_minute.py. No browser, microphone or agent."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import score_minute as minute


def sample(overlap=False, starts=(10, 15, 69.84), counts=(6, 6, 2)):
    voice = [dict(event=name, at=at) for name, at in
             [('connect', 0), ('ready', 1), ('audioEnd', 4), ('final', 4.5), ('complete', 72)]]
    voice[3]['text'] = '玩一分钟'
    rows = [dict(event='loaded', at=5, score=0), dict(event='observation', at=6, score=0)]
    for i, (start, count) in enumerate(zip(starts, counts)):
        arrows = ['up', 'left', 'up', 'down', 'right', 'left']
        image = [r for r in rows if r['event'] == ('preview' if overlap and i else 'observation')][-1]
        rows.extend([dict(event='returnFrame', at=image['at']+.01), dict(event='opensky_act', at=start-.11),
                     dict(event='plan', at=start-.1, keys=arrows)])
        for j, key in enumerate(arrows[:count]):
            at = start+j*.11
            rows.append(dict(event='dispatch', at=at, key=key))
            rows.append(dict(event='keydown', at=at+.03, key=key, trusted=True,
                             browser_key_ms=123_456+at*1000+2*j))
            if not j and overlap:
                rows.append(dict(event='preview', at=at+.04))
        done = start+.66 if count == 6 else 70.05
        rows.append(dict(event='sent', at=done, count=count))
        rows.append(dict(event='observation', at=done+.14, score=4*(i+(count > 0)), board=None))
    rows.append(dict(event='budgetBlocked', at=10.7))
    rows.extend([dict(event='deadline', at=70.1), dict(event='opensky_stop', at=70.5)])
    return voice, sorted(rows, key=lambda row: row['at'])


class MinuteScore(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def save(self, voice, rows, name='claude-minute01'):
        path = self.root/name
        path.mkdir(exist_ok=True)
        for tag, events in [('voice', voice), ('bridge', rows)]:
            (path/f'{tag}.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in events))
        return minute.trial(path)

    def test_page_intervals_and_host_breakdown(self):
        self.save(*sample())
        r = minute.report(self.root)['trials']['claude-minute01']
        self.assertTrue(r['ok'], r)
        self.assertEqual((r['trusted'], r['full_groups'], r['final_score']), (14, 2, 12))
        self.assertEqual(r['sent_counts'], [6, 6, 2])
        self.assertTrue(r['budget_blocked'])
        self.assertEqual(r['audio_end_to_first_dispatch_ms'], 6000)
        self.assertEqual(r['browser_within_ms']['n'], 11)
        self.assertEqual(r['browser_within_ms']['median'], 112)
        self.assertEqual(r['browser_between_ms']['over_1000_ms'], 2)
        self.assertEqual(r['browser_between_ms']['over_170_ms'], 2)
        self.assertEqual([b['next_key'] for b in r['boundaries']], [7, 13])
        self.assertEqual([b['browser_gap_ms'] for b in r['boundaries']], [4440, 54280])
        self.assertEqual(r['between_share_pct'], 97.867)
        self.assertEqual(r['tail_idle_ms'], 50)
        b = r['boundaries'][0]
        self.assertEqual(b['host_dispatch_gap_ms'], 4450)
        self.assertEqual(b['host_receipt_to_observation_ms'], 220)
        self.assertEqual(b['host_observation_to_plan_ms'], 4100)
        self.assertEqual(b['host_plan_to_dispatch_ms'], 100)

    def test_overlap_measures_early_plan_on_its_own_clock(self):
        voice, rows = sample(True, (10, 10.81), (6, 6))
        r = self.save(voice, rows, 'codex-overlap01')
        self.assertTrue(r['ok'], r)
        self.assertEqual(r['browser_between_ms']['over_170_ms'], 1)
        self.assertEqual(r['browser_between_ms']['over_1000_ms'], 0)
        b = r['boundaries'][0]
        self.assertAlmostEqual(b['host_observation_to_plan_ms'], -90)
        self.assertAlmostEqual(b['host_preview_to_plan_ms'], 670)
        self.assertAlmostEqual(b['host_preview_to_last_dispatch_ms'], 510)
        self.assertFalse(self.save(voice, rows)['ok'])
        self.assertFalse(self.save(voice, [x for x in rows if x['event'] != 'preview'], 'codex-overlap01')['ok'])

    def test_request_before_settled_frame_is_separate_from_plan_acceptance(self):
        voice, rows = sample(True, (10, 11), (6, 6))
        rows = [r for r in rows if r['event'] not in ('returnFrame', 'opensky_act')]
        for request, returned in ((9.4, 6.1), (10.6, 10.05)):
            rows.extend([dict(event='opensky_act', at=request), dict(event='returnFrame', at=returned)])
        rows.sort(key=lambda r: r['at'])
        r = self.save(voice, rows, 'codex-overlap01')
        self.assertTrue(r['ok'], r)
        gap = r['boundaries'][0]
        self.assertAlmostEqual(gap['host_observation_to_request_ms'], -200)
        self.assertAlmostEqual(gap['host_observation_to_plan_ms'], 100)
        self.assertAlmostEqual(gap['host_return_to_request_ms'], 550)
        self.assertAlmostEqual(gap['host_return_to_last_dispatch_ms'], 500)
        self.assertAlmostEqual(gap['host_preview_to_return_ms'], 10)
        self.assertAlmostEqual(gap['host_request_to_plan_ms'], 300)

    def test_early_brake_distinguishes_sound_from_transcript(self):
        _, trace = sample(True, (10, 15), (6, 2))
        rows = [r for r in trace if r['at'] <= 15.15]
        rows.extend([dict(event='brakeReceived', at=15.21), dict(event='cancelled', at=15.22)])
        voice = [dict(event=name, at=at) for name, at in [
            ('stopAudioStart', 15.12), ('firstPacket', 15.14), ('activity', 15.18),
            ('recognizedStop', 15.6), ('complete', 16.6)]]
        name = 'claude-barge01'
        self.save(voice, rows, name)
        r = minute.report(self.root)['interruptions'][name]
        self.assertTrue(r['ok'], r)
        self.assertEqual((r['post_audio_dispatches'], r['audio_to_cancelled_ms']), (0, 100))
        rows.extend([dict(event='dispatch', at=15.23, key='left'),
                     dict(event='keydown', at=15.25, key='left', trusted=True)])
        self.save(voice, rows, name)
        self.assertFalse(minute.barge(self.root/name)['ok'])

    def test_stop_while_waiting_observes_a_possible_late_request(self):
        _, trace = sample(True, (10, 15), (6, 2))
        rows = [r for r in trace if r['at'] <= 10.8]
        rows.extend([dict(event='waitingForPlan', at=10.9),
                     dict(event='opensky_act', at=14), dict(event='brakeReceived', at=14.01),
                     dict(event='cancelled', at=14.02)])
        rows.sort(key=lambda r:r['at'])
        voice = [dict(event=name, at=at) for name, at in [
            ('stopAudioStart', 10.91), ('firstPacket', 10.93), ('activity', 11.05),
            ('recognizedStop', 11.4), ('complete', 21.4)]]
        voice[-1].update(active=True, inFlight=False)
        name = 'codex-barge-wait01'
        self.save(voice, rows, name)
        r = minute.report(self.root)['interruptions'][name]
        self.assertTrue(r['ok'], r)
        self.assertEqual((r['later_requests'], r['post_audio_dispatches']), (1, 0))
        voice[-1]['at'] = 12
        self.save(voice, rows, name)
        self.assertFalse(minute.barge(self.root/name)['ok'])
        voice[-1]['at'] = 21.4
        rows.extend([r for r in trace if r['event'] in ('dispatch','keydown') and r['at'] >= 15])
        self.save(voice, rows, name)
        self.assertFalse(minute.barge(self.root/name)['ok'])

    def test_silence_at_tail_is_not_an_extra_boundary(self):
        for starts, counts in [((10,), (6,)), ((10, 70), (6, 0))]:
            r = self.save(*sample(starts=starts, counts=counts))
            self.assertTrue(r['ok'], r)
            self.assertFalse(r['reached_seventh'])
            self.assertEqual(r['browser_between_ms']['n'], 0)
            self.assertEqual(r['between_share_pct'], 0)
            self.assertAlmostEqual(r['tail_idle_ms'], 59450)

    def test_known_and_unrecognized_boards(self):
        voice, rows = sample(starts=(10,), counts=(6,))
        opening, end = [r for r in rows if r['event'] == 'observation']
        opening['board'] = [[2, 2, 0, 0]] + [[0]*4]*3
        end['board'] = [[4, 2, 0, 0]] + [[0]*4]*3
        r = self.save(voice, rows)
        self.assertEqual(r['effective_moves'], 1)
        self.assertEqual(r['keys_with_known_moves'], 6)
        end.update(board=None, boardRGB=[[100, 101, 102]]*16,
                   boardHash=hashlib.sha256(bytes([100, 101, 102]*16)).hexdigest())
        r = self.save(voice, rows)
        self.assertTrue(r['ok'], r)
        self.assertEqual(r['trusted'], 6)
        self.assertIsNone(r['effective_moves'])
        self.assertEqual(r['keys_with_known_moves'], 0)
        end['boardHash'] = 'tampered'
        self.assertFalse(self.save(voice, rows)['ok'])

    def test_corrupt_or_late_evidence(self):
        for event, change in [('sent', {'count': 5}), ('plan', {'keys': ['up']*7}),
                              ('observation', {'score': 4}), ('dispatch', {'key': 'left'}),
                              ('keydown', {'trusted': 1}), ('keydown', {'browser_key_ms': 99}),
                              ('keydown', {'browser_key_ms': float('nan')}), ('deadline', {'at': 69.99})]:
            with self.subTest(event=event, change=change):
                voice, rows = sample()
                next(r for r in rows if r['event'] == event).update(change)
                self.assertFalse(self.save(voice, rows)['ok'])
        self.assertFalse(self.save(*sample(starts=(10, 69.90), counts=(6, 2)))['ok'])
        voice, rows = sample()
        for missing in ['deadline', 'observation', 'sent', 'plan', 'keydown']:
            self.assertFalse(self.save(voice, [x for x in rows if x['event'] != missing])['ok'])

    def test_no_substitution_for_missing_or_rejected_attempts(self):
        voice, rows = sample()
        self.save(voice, rows+[dict(event='rejected', at=71)])
        self.save(voice, rows, 'claude-minute02')
        report = minute.report(self.root)
        self.assertEqual(len(report['trials']), 4)
        self.assertEqual(len(report['failures']), 4)
        self.assertEqual(report['failures']['claude-minute01'], 'rejected')
        self.assertTrue(report['extra_trials']['claude-minute02']['ok'])


if __name__ == '__main__':
    unittest.main()
