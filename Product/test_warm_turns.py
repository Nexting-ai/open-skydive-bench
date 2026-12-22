import json
import sys
import threading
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
                warm_turns.prepare(probe, folder/'jobs', folder, True, 800, True)
            self.assertFalse((folder/'out/background').exists())
            self.assertTrue((folder/'jobs/background').is_file())
            self.assertTrue((folder/'jobs/continuation').is_file())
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

    def test_expiry_counts_from_last_model_tool_not_local_hit_or_completion(self):
        # Turn 4 resolves at t=41.01. The first action starts at t=13 and
        # the first turn ends at t=15. Only the model can reset the lease.
        for local, delay, succeeds in [((2, 3, 4), 16, True), ((2, 3, 4), 17, False),
                                       ((2, 4), 17, True)]:
            events, actions = trace(local)
            shifted = []
            for line in events.splitlines():
                key, value, *rest = line.split()
                if key not in ('transcript', 'textOK', 'sameProcess', 'launched') and float(value) >= 40:
                    value = str(float(value) + delay)
                shifted.append(' '.join([key, value, *rest]))
            with self.subTest(local=local, delay=delay):
                if succeeds:
                    self.assertEqual(len(warm_turns.score('codex', '\n'.join(shifted), actions, True)), 7)
                else:
                    self.assertRaises(ValueError, warm_turns.score, 'codex', '\n'.join(shifted), actions, True)

    def test_action_receipt_cannot_come_from_host_instead_of_device(self):
        events, actions = trace()
        actions = actions.replace('verified 13.3\n', '')
        self.assertRaises(ValueError, warm_turns.score, 'codex', events + '\nverified 13.3', actions)

    def test_valid_order_alone_does_not_prove_a_physical_click(self):
        events, actions = trace((2,))
        for before, after in [('issued 21.04', 'issued 21.011'), ('localVerified2 21.06', 'localVerified2 21.041'),
                              ('clicked 1 13.2', 'clicked 1 13.001'), ('verified 13.3', 'verified 13.201')]:
            with self.subTest(before=before), self.assertRaises(ValueError):
                warm_turns.score('claude', events.replace(before, after), actions.replace(before, after), True)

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

    def background(self, tail=None):
        (self.folder/'background').touch()
        probe = self.folder/'BenchProbe'
        self.job_id = '10000000-0000-0000-0000-00000000000A'
        if tail is None:
            tail = f'print("issued 11.2 0.125 0.265625")\nprint("readyJob 11.25 {self.job_id}")'
        probe.write_text(f'''#!{sys.executable}
import sys, json, time
if sys.argv[1:] != ["--replay-job"] or json.load(sys.stdin) != dict(action="set_checked", ids=["t3"], checked=True):
    sys.exit(2)
print("pending 11.1 {self.job_id}", flush=True)
{tail}
''')
        probe.chmod(0o700)
        self.device = runpy.run_path(str(self.folder/'virtual-board'))['Board']()
        self.addCleanup(self.device.close)
        return self.device.call('opensky_act', dict(self.args, background=True))[0]['text']

    def test_background_only_narrows_existing_schemas(self):
        (self.folder/'natural').touch()
        tools = [dict(name='opensky_act', description='act', inputSchema=dict(
            properties=dict(background=dict(type='boolean')), required=['frame_id'])),
            dict(name='opensky_status', description='status', inputSchema=dict(
                properties=dict(job_id=dict(type='string', format='uuid'))))]
        (self.folder/'tools.json').write_text(json.dumps(tools))

        def discover():
            raw = subprocess.run([sys.executable, str(self.folder/'virtual-board')],
                                 input='{"id":1,"method":"tools/list"}\n', cwd=self.folder, capture_output=True,
                                 text=True, check=True, timeout=3)
            return json.loads(raw.stdout)['result']['tools']

        self.assertEqual(discover(), tools)
        (self.folder/'background').touch()
        act, status = discover()
        self.assertEqual(act['inputSchema']['required'], ['frame_id', 'background'])
        self.assertEqual(act['inputSchema']['properties']['background']['enum'], [True])
        self.assertEqual(status['inputSchema']['required'], ['job_id'])

    def test_background_is_pending_until_status_even_if_worker_finished(self):
        pending = self.background()
        self.assertIn('state=pending job_id=' + self.job_id, pending)
        self.assertEqual(self.device.job.worker.wait(timeout=3), 0)
        self.assertFalse((self.folder/'bindings-1.json').exists())
        self.assertFalse(any(json.loads((self.folder/'checks.json').read_text())))
        self.clock.return_value = 12
        reply = self.device.call('opensky_status', dict(job_id=self.job_id.lower()))
        self.assertIn('state=verified', reply[0]['text'])
        self.assertEqual(json.loads((self.folder/'bindings-1.json').read_text()), ['r6', 'z9'])
        self.assertEqual(json.loads((self.folder/'checks.json').read_text()),
                         [False, True, False, False, False, False])
        self.device.call('opensky_stop', {})
        self.assertEqual([line.split()[0] for line in (self.folder/'actions').read_text().splitlines()],
                         ['opensky_act', 'pending', 'opensky_status', 'readyJob', 'clicked', 'verified', 'opensky_stop'])
        self.assertRaises(ValueError, self.device.call, 'opensky_stop', {})

    def test_background_no_fallback_or_duplicate_submit(self):
        (self.folder/'background').touch()
        for bad in [self.args, dict(self.args, background=False), dict(self.args, background=1)]:
            device = runpy.run_path(str(self.folder/'virtual-board'))['Board']()
            with patch('subprocess.run') as sync, patch('subprocess.Popen') as worker:
                self.assertRaises(ValueError, device.call, 'opensky_act', bad)
                sync.assert_not_called()
                worker.assert_not_called()
        self.background('time.sleep(60)')
        child = self.device.job.worker
        self.assertRaises(ValueError, self.device.call, 'opensky_act', dict(self.args, background=True))
        self.assertIsNotNone(child.poll())
        self.assertFalse(any(json.loads((self.folder/'checks.json').read_text())))

    def test_wrong_status_and_early_stop_never_commit(self):
        for name, args in [('opensky_status', {}), ('opensky_status', {'job_id': self.args['frame_id']}),
                           ('opensky_stop', {})]:
            with self.subTest(name=name, args=args):
                self.background('time.sleep(60)')
                child = self.device.job.worker
                self.assertRaises(ValueError, self.device.call, name, args)
                self.assertIsNotNone(child.poll())
        self.assertNotIn('verified', (self.folder/'actions').read_text())
        self.assertFalse((self.folder/'bindings-1.json').exists())

    def test_wrong_worker_id_or_invalid_result_never_commit(self):
        for tail in ['print("issued 11.2 0.125 0.265625")',
                     'print("issued 11.2 0.125 0.265625")\nprint("readyJob 11.25 ' + self.args['frame_id'] + '")',
                     'print("issued 11.2 0.125 0.265625")\nsys.exit(1)']:
            self.background(tail)
            self.assertRaises(ValueError, self.device.call, 'opensky_status', {'job_id': self.job_id})
        self.assertFalse(any(json.loads((self.folder/'checks.json').read_text())))
        self.assertNotIn('verified', (self.folder/'actions').read_text())

    def test_hung_worker_killed_without_status(self):
        timer = threading.Timer
        with patch('threading.Timer', side_effect=lambda _, fn: timer(0.5, fn)):
            self.background('time.sleep(60)')
            child = self.device.job.worker
            self.assertNotEqual(child.wait(timeout=3), 0)
            self.assertRaises(ValueError, self.device.call, 'opensky_status', {'job_id': self.job_id})
        self.assertFalse((self.folder/'bindings-1.json').exists())


def job_trace(local=()):
    events, actions = trace(local)
    for turn in range(1, 5):
        if turn in local:
            continue
        t = 10*turn+3
        job_id = f'10000000-0000-0000-0000-00000000000{turn}'
        actions = actions.replace(f'opensky_act {t}\n',
                                  f'opensky_act {t}\npending {t+.1} {job_id}\n'
                                  f'opensky_status {t+.29} {job_id}\nreadyJob {t+.25} {job_id}\n')
        actions = actions.replace(f'verified {t+.3}', f'verified {t+.3}\nopensky_stop {t+.4} {job_id}')
    return events, actions


class BackgroundScoring(unittest.TestCase):
    def test_exact_timings_and_optional_stop(self):
        events, actions = job_trace()
        rows = warm_turns.score('codex', events, actions, background=True)
        self.assertEqual(rows[0][-5:], [100, 190, 150, 50, 1700])
        self.assertEqual(rows[-1][-5:], [None]*5)
        early = actions.replace('opensky_status 13.29', 'opensky_status 13.15')
        early = '\n'.join(line for line in early.splitlines() if not line.startswith('opensky_stop '))
        rows = warm_turns.score('claude', events, early, background=True)
        self.assertEqual(rows[0][-5:], [100, 50, 150, 50, 1700])

    def test_background_combines_with_verified_continuation(self):
        events, actions = job_trace((2, 4))
        rows = warm_turns.score('claude', events, actions, continuation=True, background=True)
        self.assertEqual([row[4] for row in rows[:4]], ['model', 'local', 'model', 'local'])
        self.assertEqual(rows[1][-5:], [None]*5)
        self.assertRaises(ValueError, warm_turns.score, 'codex', events, actions, True, False)
        self.assertRaises(ValueError, warm_turns.score, 'codex', *trace(), False, True)

    def test_wrong_id_repeated_job_invalid_order_or_missing_receipt(self):
        events, actions = job_trace()
        for before, after in [('opensky_status 13.29 1', 'opensky_status 13.29 2'),
                              ('readyJob 13.25 1', 'readyJob 13.25 2'),
                              ('opensky_stop 13.4 1', 'opensky_stop 13.4 2'),
                              ('000000000002', '000000000001'), ('readyJob 13.25', 'readyJob 13.19'),
                              ('opensky_status 13.29', 'opensky_status 13.4'), ('pending 13.1', 'pending 13.21'),
                              ('opensky_stop 13.4', 'opensky_stop 13.1'), ('readyJob 13.25', 'readyJob nan'),
                              ('pending 13.1', 'pending 13.19'), ('readyJob 13.25', 'readyJob 13.21'),
                              ('clicked 1 13.2 1', 'clicked')]:
            with self.subTest(before=before), self.assertRaises(ValueError):
                warm_turns.score('codex', events, actions.replace(before, after), background=True)
        for tag in ['readyJob', 'pending', 'opensky_status', 'verified']:
            malformed = '\n'.join(line for line in actions.splitlines() if not line.startswith(tag + ' '))
            self.assertRaises(ValueError, warm_turns.score, 'codex', events, malformed, False, True)


class PublishedVoiceTrials(unittest.TestCase):
    def test_published_sessions_reproduce_every_scored_row(self):
        import csv
        import io
        root = Path(__file__).parent/'verified-plan'/'sessions'
        samples = json.loads((root/'warm-events.json').read_text())
        self.assertEqual(len(samples), 6)
        self.assertEqual({(row['run'], row['client']) for row in samples},
                         {(run, agent) for run in ('sync', 'background', 'pilot') for agent in ('claude', 'codex')})
        for sample in samples:
            run, client = sample['run'], sample['client']
            with self.subTest(run=run, client=client):
                rows = warm_turns.score(client, '\n'.join(sample['events']), '\n'.join(sample['actions']),
                                        continuation=True, background=run != 'sync')
                scored = io.StringIO()
                csv.writer(scored, lineterminator='\n').writerows(rows)
                self.assertEqual(scored.getvalue().splitlines(),
                                 (root/f'{run}-{client}.csv').read_text().splitlines()[1:])


class FrameGateTests(unittest.TestCase):
    def test_production_gate_must_precede_every_click(self):
        events, actions = trace((2, 3, 4))
        for n in range(1, 5):
            t = n*10
            if n == 1:
                events = events.replace('attached 11.01', 'attached 11.09').replace('pipe 11.02', 'pipe 11.10')
            else:
                events = events.replace(f'issued {t+1.04}', f'issued {t+1.12}')
                events = events.replace(f'localVerified{n} {t+1.06}', f'localVerified{n} {t+1.15}')
                events += f'\ncandidate{n} {t-0.07}\nprescan{n} {t+1.03}'
            events += f'\nopening{n} {t+1.012}\nframe{n} {t+1.075}\ngranted{n} {t+1.08}'
        rows = warm_turns.score('codex', events, actions, True, frame_ms=60)
        self.assertEqual(rows[1][-4:], [-70, 63, 5, 1])
        paced = events + '\nadvance2 20.001\nadvance3 30.002'
        self.assertEqual(warm_turns.score('codex', paced, actions, True, frame_ms=60, paced=True), rows)
        for invalid in [events, paced.replace('advance3 30.002', 'advance3 30.5'),
                        paced.replace('advance2 20.001', 'advance2 19.90')]:
            with self.assertRaises(ValueError):
                warm_turns.score('codex', invalid, actions, True, frame_ms=60, paced=True)
        for bad in [events.replace('granted2 21.08','granted2 21.06'),
                    events.replace('frame2 21.075','frame2 21.05'),
                    events.replace('candidate2 19.93','candidate2 21.01'),
                    events.replace('prescan2 21.03','prescan2 21.21'),
                    events.replace('issued 21.12','issued 21.10'),
                    events + '\nframe2 21.075', trace((2, 3, 4))[0]]:
            with self.assertRaises(ValueError):
                warm_turns.score('codex', bad, actions, True, frame_ms=60)


if __name__ == '__main__':
    unittest.main()
