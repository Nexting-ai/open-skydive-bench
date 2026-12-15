import unittest

from live_score import score


EVENTS = """ready 9
start 10
stable 13
activeAtRevision 14.01
revision 14.02
activity 14.08
cancel 14.62
ack 14.90
stable 16.90
done 18"""
ACTIONS = """opensky_act 13.97
blue 14
opensky_act 16.97
red 17"""


class TestLiveScore(unittest.TestCase):
    def row(self, events=EVENTS, actions=ACTIONS):
        return score('codex', 'Tingting185', events, actions)

    def test_distinguishes_activity_from_interrupt(self):
        row = self.row()
        self.assertEqual(row['status'], 'pass')
        self.assertEqual(row['voice_gate_ms'], 60)
        self.assertEqual(row['cancel_request_ms'], 600)
        self.assertEqual(row['cancel_observed_ms'], 880)
        self.assertAlmostEqual(row['blue_ms'] - row['first_action_ms'], 30)

    def test_wrong_action_cannot_pass(self):
        for event, status in [('blue', 'extra_blue'), ('miss', 'wrong_action'), ('rejected', 'wrong_action')]:
            row = self.row(actions=ACTIONS + f'\n{event} 14.25')
            self.assertEqual(row['status'], status)

    def test_no_completion_or_no_cancel(self):
        self.assertEqual(self.row(EVENTS.replace('done 18', ''))['status'], 'incomplete')
        for token in ('cancel', 'ack', 'activeAtRevision'):
            self.assertEqual(self.row(EVENTS.replace(token, 'absent'))['status'], 'no_active_cancel')

    def test_no_hit_has_no_latency(self):
        for log, status in [('', 'not_run'), ('FAIL', 'no_connection'), ('ready 9\nstart 10', 'no_blue')]:
            row = self.row(log, '')
            self.assertEqual(row['status'], status)
            self.assertIsNone(row.get('blue_ms'))

    def test_invalid_clock(self):
        with self.assertRaises(ValueError):
            self.row(actions=ACTIONS.replace('blue 14', 'blue 1'))

    def test_connected_local_has_no_model_cancellation(self):
        events = 'ready 9\nstart 10\nstable 13\nblue 14\nrevision 14.02\nactivity 14.08\nstable 16.9\nred 17\nPASS\ndone 18'
        row = score('claude', 'Meijia185', events, '', local=True)
        self.assertEqual(row['status'], 'pass')
        self.assertIsNone(row['cancel_request_ms'])
        self.assertIsNone(row['active_at_revision'])
        self.assertNotEqual(score('claude', 'Meijia185', events, ACTIONS, local=True)['status'], 'pass')


class TestVirtualBoard(unittest.TestCase):
    def test_coordinates_and_stale_frames(self):
        import runpy
        from unittest.mock import patch
        from pathlib import Path
        board = runpy.run_path(str(Path(__file__).with_name('virtual-board')))['Board']()
        with patch.dict(board.call.__globals__) as namespace:
            events = []
            namespace['mark'] = events.append
            response = board.call('opensky_start', {'mode': 'control'})
            self.assertEqual(response[1]['mimeType'], 'image/png')
            frame = response[0]['text'].split('=')[1]
            click = dict(action='click', x=.125, y=.875, frame_id=frame)
            new = board.call('opensky_act', click)
            self.assertEqual(events[-1], 'blue')
            with self.assertRaises(ValueError):
                board.call('opensky_act', click)
            click.update(x=.875, y=.125, frame_id=new[0]['text'].split('=')[1])
            board.call('opensky_act', click)
            self.assertEqual(events[-1], 'red')
            board.call('opensky_stop', {})
            with self.assertRaises(ValueError):
                board.call('opensky_act', click)
