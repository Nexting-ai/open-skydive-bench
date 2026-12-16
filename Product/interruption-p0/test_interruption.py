import json
from pathlib import Path
import unittest

from interruption import score


def trial(client='codex', local=False):
    event = 'interruptAccepted' if client == 'claude' else 'turnInterrupted'
    app = [['connect', 0], ['ready', 2], ['start', 3], ['activity', 3.05],
           ['stable', 5.4], ['matched', 5.401]]
    if local:
        app.extend([['posted', 6], ['blue', 6]])
    else:
        app.append(['attached', 5.402])
    app.extend([['activeAtRevision', 6.01], ['revision', 6.02], ['activity', 6.08]])
    if local:
        app.extend([['localStopped', 6.082], ['firstTaskEnded', 6.088]])
    else:
        app.extend([['revokeRequested', 6.081], ['cancel', 6.082],
                    ['cancelWritten', 6.083], [event, 6.21], ['ack', 6.98]])
    app.extend([['stable', 8], ['matched', 8.001]])
    if local:
        app.extend([['posted', 8.06], ['red', 8.06], ['PASS', None]])
    else:
        app.append(['attached', 8.02])
    app.append(['done', 10])
    board = [] if local else [['opensky_act', 5.97], ['blue', 6], ['opensky_act', 8.03], ['red', 8.06]]
    return dict(client=client, mode='local' if local else 'model', host=app, board=board,
                pcm={'blue': {'on_sample': 190, 'end_sample': 45814},
                     'red': {'on_sample': 148, 'end_sample': 34830}})


class TestInterruption(unittest.TestCase):
    def test_published_summary_recomputes(self):
        root = Path(__file__).parent / 'results'
        trials = json.loads((root / 'events.json').read_text())
        self.assertEqual(len(trials), 4)
        self.assertEqual([score(t) for t in trials], json.loads((root / 'summary.json').read_text()))

    def test_distinguish_cancel_written_response_and_poll(self):
        for client in ['claude', 'codex']:
            r = score(trial(client))
            self.assertEqual(r['status'], 'pass')
            self.assertEqual(r['onset_to_cancel_write_ms'], 56.83)
            self.assertEqual(r['onset_to_client_event_ms'], 183.83)
            self.assertEqual(r['cancel_observed_ms'], 960)
            self.assertIsNone(r['onset_to_stop_return_ms'])
            self.assertIsNone(r['onset_to_last_old_hit_ms'])
            self.assertEqual(r['red_end_to_hit_ms'], 588.75)

    def test_local_stop_is_not_model_cancel(self):
        data = trial(local=True)
        r = score(data)
        self.assertEqual(r['status'], 'pass')
        self.assertEqual(r['onset_to_stop_return_ms'], 55.83)
        self.assertEqual(r['onset_to_local_task_end_ms'], 61.83)
        self.assertIsNone(r['onset_to_cancel_write_ms'])
        data['host'].remove(['firstTaskEnded', 6.088])
        self.assertNotEqual(score(data)['status'], 'pass')

    def test_no_success_if_already_ended_or_missing_evidence(self):
        for key in ['activeAtRevision', 'matched', 'revokeRequested', 'cancelWritten',
                    'turnInterrupted', 'attached', 'ack', 'done']:
            data = trial()
            data['host'] = [p for p in data['host'] if p[0] != key]
            self.assertNotEqual(score(data)['status'], 'pass', key)
        event = trial()
        event['client'] = 'claude'
        self.assertNotEqual(score(event)['status'], 'pass')

    def test_old_hit_before_return_is_a_failure(self):
        data = trial()
        data['board'].insert(2, ['blue', 6.07])
        result = score(data)
        self.assertEqual(result['status'], 'extra_blue')
        self.assertEqual(result['old_hits_after_onset'], 1)
        self.assertEqual(result['onset_to_last_old_hit_ms'], 43.83)

    def test_fail_closed_on_wrong_recording_device_or_clock(self):
        for key, bad in [('time', float('nan')), ('collision', 'blue'), ('boundary', 34700)]:
            data = trial()
            if key == 'time':
                data['host'][0][1] = bad
            elif key == 'collision':
                data['host'].append([bad, 6.08])
            else:
                data['pcm']['red']['end_sample'] = bad
            with self.assertRaises(ValueError):
                score(data)

    def test_cannot_substitute_idle_or_late_ack(self):
        for key, value in [('idleAtRevision', 6.01), ('turnInterrupted', 5.99),
                           ('unconfirmedInterrupt', 6.42), ('mismatch', 7.8)]:
            data = trial()
            data['host'].append([key, value])
            self.assertNotEqual(score(data)['status'], 'pass')
        data = trial(local=True)
        data['host'].remove(['posted', 6])
        self.assertEqual(score(data)['status'], 'missing_local_input')
