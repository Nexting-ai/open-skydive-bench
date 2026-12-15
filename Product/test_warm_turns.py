import json
import wave
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import warm_turns


def trace(local=()):
    events = ['connect 1', 'launched 123', 'ready 3', 'end0 4']
    actions = []
    for turn, (target, index) in enumerate([('每日新闻', 1), ('天气预报', 3), ('体育新闻', 0), ('电影推荐', 2)], 1):
        t = 10*turn
        events += [f'end{turn} {t}', f'stable{turn} {t+1}', f'transcript {turn} 勾选{target}。']
        if turn in local:
            events += [f'local{turn} {t+1.01}', f'issued {t+1.04} 0.125 {(64+index*72)/512}',
                       f'localVerified{turn} {t+1.06}']
        else:
            events += [f'attached {t+1.01}', f'pipe {t+1.02}']
            actions += [f'opensky_act {t+3}', f'clicked {turn} {t+3.2} {index}', f'verified {t+3.3}']
        events.append(f'done{turn} {t+5}')
    for i in range(5, 8):
        events += [f'text{i} {10*i}', f'pipe {10*i+0.1}', f'reply {10*i+3}',
                   f'done{i} {10*i+4}', f'textOK {i} true']
    events.append(f'sameProcess true {7-len(local)} 0')
    return '\n'.join(events), '\n'.join(actions)


class WarmTurns(unittest.TestCase):
    def test_separation_changes_only_the_leading_silence(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            probe = folder/'BenchProbe'
            probe.touch()
            shutil.copy2(warm_turns.HERE/'virtual-board', folder/'virtual-board')
            contents = [bytes(48000)] + [bytes([n, 0])*24000 for n in range(1, 5)]
            for n, raw in enumerate(contents):
                warm_turns.write_clip(folder/f'{n}.wav', raw)
            with patch('runpy.run_path', return_value={'policy_image': lambda _: {'data': ''}}):
                warm_turns.prepare(probe, folder/'out', folder, True, 800)
            for n, raw in enumerate(contents):
                with wave.open(str(folder/f'out/{n}.wav')) as clip:
                    self.assertEqual(clip.readframes(clip.getnframes()), (bytes(38400) if n >= 2 else b'') + raw)

    def test_same_process_and_timing(self):
        rows = warm_turns.score('codex', *trace())
        self.assertEqual(len(rows), 7)
        self.assertEqual(rows[1][4:11], ['model', 1000, 20, 1980, 200, 3200, 5000])
        self.assertEqual(rows[-1][-2:], [4000, 2900])

    def test_local_hits_and_model_fallback(self):
        events, actions = trace((2, 4))
        rows = warm_turns.score('claude', events, actions, True)
        self.assertEqual([row[4] for row in rows[:4]], ['model', 'local', 'model', 'local'])
        self.assertEqual(rows[1][6:10], [None, None, 40, 1040])
        self.assertRaises(ValueError, warm_turns.score, 'claude', events, actions)
        self.assertRaises(ValueError, warm_turns.score, 'claude', events.replace('0.125', '0.5'), actions, True)
        self.assertRaises(ValueError, warm_turns.score, 'claude', events.replace('localVerified2', 'local2'), actions, True)

    def test_invalid_session_or_timing(self):
        events, actions = trace()
        for old, new in [('true 7 0', 'false 7 0'), ('true 7 0', 'true 7 1'), ('textOK 5 true', 'textOK 5 false'),
                         ('done7 74', 'done7 126'), ('pipe 11.02', 'pipe 0'), ('pipe 11.02', 'pipe nan'),
                         ('天气预报', '财经新闻'), ('勾选体育新闻', '勾旋体育新闻'), ('ready 3', 'ready 3\nlaunched 456')]:
            with self.subTest(old=old, new=new), self.assertRaises(ValueError):
                warm_turns.score('codex', events.replace(old, new), actions)
        for invalid in [actions + '\nrejected 10', actions + '\nclicked 2 26 3', actions.replace('13.2 1', '13.2 2'),
                        actions.replace('verified 13.3', 'verified 12'), actions.replace('verified 13.3', '')]:
            self.assertRaises(ValueError, warm_turns.score, 'codex', events, invalid)


class WarmBoard(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.folder = Path(root.name)
        shutil.copy2(warm_turns.HERE/'virtual-board', self.folder)
        for name in ('warm-turns', 'policy', 'continuation'):
            (self.folder/name).touch()
        (self.folder/'checks.json').write_text(json.dumps([False]*6))
        self.device = runpy.run_path(str(self.folder/'virtual-board'))['Board']()
        self.args = dict(frame_id='00000000-0000-0000-0000-000000000001', action='set_checked',
                         ids=['t3'], checked=True, continue_ids=['r6', 'z9'])
        (self.folder/'attached').write_text(self.args['frame_id'] + ' 1 10')
        raw_clock = patch('time.CLOCK_UPTIME_RAW', 1, create=True)
        raw_clock.start()
        self.addCleanup(raw_clock.stop)
        clock = patch('time.clock_gettime', return_value=11)
        self.addCleanup(clock.stop)
        self.clock = clock.start()

    def test_first_bindings_replay_and_state(self):
        with patch('subprocess.run', return_value=subprocess.CompletedProcess([], 0, 'issued 11 0.125 0.265625')) as replay:
            self.device.call('opensky_act', self.args)
            self.assertEqual(json.loads(replay.call_args.kwargs['input']),
                             dict(action='set_checked', ids=['t3'], checked=True))
            self.assertEqual(json.loads((self.folder/'checks.json').read_text()),
                             [False, True, False, False, False, False])
            self.assertEqual(json.loads((self.folder/'bindings-1.json').read_text()), ['r6', 'z9'])
            self.assertRaises(ValueError, self.device.call, 'opensky_act', self.args)
            self.assertEqual(replay.call_count, 1)

    def test_later_proposals_are_specific_to_their_model_turn(self):
        for i, extra in enumerate([dict(continue_ids=['z9']), {}, dict(continue_ids=['a5'])], 1):
            ticket = self.args['frame_id'][:-1] + str(i)
            (self.folder/'attached').write_text(f'{ticket} {i} 10')
            args = dict(frame_id=ticket, action='set_checked', checked=True, ids=['t3'], **extra)
            result = subprocess.CompletedProcess([], 0, f'issued 11 0.125 {(64+72*i)/512}')
            with patch('subprocess.run', return_value=result):
                self.device.call('opensky_act', args)
        self.assertEqual(json.loads((self.folder/'bindings-1.json').read_text()), ['z9'])
        self.assertFalse((self.folder/'bindings-2.json').exists())
        self.assertEqual(json.loads((self.folder/'bindings-3.json').read_text()), ['a5'])

    def test_natural_accepts_optional_ids_without_changing_clicks(self):
        (self.folder/'warm-turns').unlink()
        (self.folder/'natural').touch()
        device = runpy.run_path(str(self.folder/'virtual-board'))
        result = subprocess.CompletedProcess([], 0, '\n'.join(
            f'issued 11 0.125 {(64+row*72)/512}' for row in (0, 3, 1)))
        args = dict(self.args, ids=['r6', 't3', 'z9'])
        with patch('subprocess.run', return_value=result) as replay:
            device['judge_policy'](args)
            self.assertNotIn('continue_ids', json.loads(replay.call_args.kwargs['input']))
            device['judge_policy'](dict(args, continue_ids=[]))
            for invalid in [None, ['a', 'a'], [1]]:
                self.assertRaises(ValueError, device['judge_policy'], dict(args, continue_ids=invalid))
            self.assertEqual(replay.call_count, 2)

    def test_baseline_discards_bindings(self):
        (self.folder/'continuation').unlink()
        with patch('subprocess.run', return_value=subprocess.CompletedProcess([], 0, 'issued 11 0.125 0.265625')):
            self.device.call('opensky_act', self.args)
        self.assertFalse((self.folder/'bindings-1.json').exists())

    def test_rejected_action_consumes_ticket(self):
        with patch('subprocess.run') as replay:
            self.assertRaises(ValueError, self.device.call, 'opensky_act', dict(self.args, checked=1))
            self.assertRaises(ValueError, self.device.call, 'opensky_act', self.args)
            replay.assert_not_called()

    def test_expired_ticket(self):
        self.clock.return_value = 40
        with patch('subprocess.run') as replay:
            self.assertRaises(ValueError, self.device.call, 'opensky_act', self.args)
            replay.assert_not_called()

    def test_timeout_no_binding_or_state_change(self):
        with patch('subprocess.run', side_effect=subprocess.TimeoutExpired('probe', 10)):
            self.assertRaises(ValueError, self.device.call, 'opensky_act', self.args)
        self.assertFalse((self.folder/'bindings-1.json').exists())
        self.assertFalse(any(json.loads((self.folder/'checks.json').read_text())))
        self.assertNotIn('verified', (self.folder/'actions').read_text())
