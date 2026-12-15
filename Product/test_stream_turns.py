from pathlib import Path
import runpy
import shutil
import tempfile
import unittest
from unittest.mock import patch

import stream_turns


ACTIONS = 'waitBegin 7\nwaitEnd 18'
EVENTS = """connect 1
launched 17
ready 2
end0 3
activity 3.1
began 3.3
partial 3.4
end1 4
stable 4.1 勾选每日新闻
pipe 4.2
sent 4.2 turn/start initial
activity 7.1
began 7.3
partial 7.4
end2 9
stable 9.3 再加上天气预报
sent 9.35 turn/steer addition
steered 9.36
end3 9.5
activity 9.6
began 9.8
partial 10
end4 13
stable 13.3 不对把天气预报换成电影推荐
sent 13.35 turn/steer revision
steered 13.37
end5 14
model 19 correct
host 19 correct
answer 20 correct
finished 21 0 correct"""


class StreamTurns(unittest.TestCase):
    def test_voice_endpoint_preserves_file_clock(self):
        samples = b'\x9b\xff' + b'\x64\x00' * 2400
        self.assertEqual(stream_turns.quiet_tail_ms(samples), 100)
        self.assertRaises(ValueError, stream_turns.quiet_tail_ms, bytes(48000))
        value = {'speech': [{'step': 'revision', 'audio_end_to_write_ms': -10}],
                 'final_audio_end_to_answer_ms': 555, 'final_correct': False}
        with patch.object(stream_turns, 'pcm', return_value=samples):
            stream_turns.add_endpoints(value, Path('.'))
        self.assertEqual(value['speech'][0]['audio_end_to_write_ms'], -10)
        self.assertEqual(value['speech'][0]['estimated_voice_end_to_write_ms'], 90)
        self.assertEqual(value['estimated_voice_end_to_answer_ms'], 655)
        self.assertFalse(value['final_correct'])

    def test_codex_same_turn(self):
        row = stream_turns.score('codex', EVENTS, ACTIONS)
        self.assertTrue(row['final_correct'])
        self.assertTrue(row['same_connection'])
        self.assertEqual(row['steering_acks'], 2)
        self.assertEqual(row['revision_audio_end_to_write_ms'], 350)
        self.assertEqual(row['addition_transcript_to_write_ms'], 50)
        self.assertEqual(row['tool_end_to_answer_ms'], 2000)
        self.assertEqual(row['final_write_to_answer_ms'], 6650)

    def test_claude_separates_replay_from_result(self):
        events = EVENTS.replace('turn/start', 'user').replace('turn/steer', 'user')
        events = events.replace('steered 9.36', 'pipe 9.35').replace('steered 13.37', 'pipe 13.35')
        metadata = 'metadata 13.4 user 3 1 1 uuid\nmetadata 19 result 3 3 3 user_message_uuids'
        events = events.replace('model 19', metadata + '\nmodel 19')
        row = stream_turns.score('claude', events, ACTIONS)
        self.assertTrue(row['final_correct'])
        self.assertEqual(row['steering_acks'], 0)
        self.assertEqual([r['matched'] for r in row['claude_receipts']], [1, 3])
        self.assertRaises(ValueError, stream_turns.score, 'claude', events.replace('3 3 3', '3 2 3'), ACTIONS)

    def test_stale_result_with_and_without_host_exposure(self):
        events = EVENTS.replace('model 19', 'model 18.5 weather\nmodel 19')
        row = stream_turns.score('codex', events, ACTIONS)
        self.assertTrue(row['final_correct'])
        self.assertTrue(row['old_model_after_revision'])
        self.assertFalse(row['old_host_after_revision'])
        events = events.replace('host 19', 'host 18.6 weather\nhost 19')
        self.assertTrue(stream_turns.score('codex', events, ACTIONS)['old_host_after_revision'])
        for tag in ['model 19', 'answer 20', 'finished 21 0']:
            wrong = EVENTS.replace(tag + ' correct', tag + ' initial')
            self.assertFalse(stream_turns.score('codex', wrong, ACTIONS)['final_correct'])

    def test_initial_selection_is_also_stale_after_revision(self):
        events = EVENTS.replace('model 19', 'model 18.5 initial\nmodel 19')
        row = stream_turns.score('codex', events, ACTIONS)
        self.assertTrue(row['old_model_after_revision'])
        self.assertFalse(row['old_host_after_revision'])

    def test_held_tool_result_cannot_follow_answer_or_skip_observation(self):
        for before, after in [('model 19', 'model 20.1'), ('finished 21', 'finished 20.5'),
                              ('steered 13.37', 'steered 19.5')]:
            with self.subTest(before=before), self.assertRaises(ValueError):
                stream_turns.score('codex', EVENTS.replace(before, after), ACTIONS)

    def test_rejects_restarts_late_updates_and_partial_runs(self):
        for before, after in [('launched 17', 'launched 17\nlaunched 18'), ('ready 2', 'ready nan'),
                              ('steered 13.37\n', ''), ('steered 9.36', 'steered 9.1'),
                              ('turn/steer', 'turn/start'), ('end5 14', 'end5 19'),
                              ('sent 13.35', 'sent 18.1'), ('sent 9.35', 'sent 6'),
                              ('pipe 4.2', 'pipe 2'), ('再加上天气预报', '勾选每日新闻再加上天气预报'),
                              ('finished 21 0', 'finished 21 1'), ('model 19 correct\n', '')]:
            with self.subTest(before=before), self.assertRaises(ValueError):
                stream_turns.score('codex', EVENTS.replace(before, after), ACTIONS)
        for actions in [ACTIONS + '\nrejected 18.1', ACTIONS + '\nwaitBegin 19',
                        'waitBegin 7\nwaitEnd 12', 'waitBegin 7']:
            self.assertRaises(ValueError, stream_turns.score, 'codex', EVENTS, actions)

    def test_status_only_does_not_reveal_targets(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            (folder/'stream-turns').touch()
            shutil.copy2(stream_turns.HERE/'virtual-board', folder)
            board = runpy.run_path(str(folder/'virtual-board'))['Board']()
            trace = []
            with patch.dict(board.call.__globals__, {'mark': trace.append}), patch('time.sleep', trace.append):
                self.assertRaises(ValueError, board.call, 'opensky_act', {})
                self.assertRaises(ValueError, board.call, 'opensky_status', {'extra': 1})
                self.assertEqual(board.call('opensky_status', {}), [{'type': 'text', 'text': 'Wait completed.'}])
                self.assertRaises(ValueError, board.call, 'opensky_status', {})
            self.assertEqual(trace, ['waitBegin', 11, 'waitEnd'])

    def test_same_pcm_no_overwrite(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            shutil.copy2(stream_turns.HERE/'virtual-board', folder)
            for name in stream_turns.CLIPS:
                stream_turns.write_clip(folder/f'{name}.wav', bytes(48000))
            args = folder/'BenchProbe', folder, folder/'stream'
            stream_turns.prepare(*args)
            self.assertRaises(FileExistsError, stream_turns.prepare, *args)
            for name in stream_turns.CLIPS:
                self.assertEqual(stream_turns.pcm(folder/f'{name}.wav'),
                                 stream_turns.pcm(folder/'stream'/f'{name}.wav'))
            stream_turns.write_clip(folder/'gap.wav', b'\x01' * 24000)
            self.assertRaises(ValueError, stream_turns.prepare, *args[:2], folder/'second')


NATURAL = """connect 1
launched 17
ready 2
end0 3
activity 3.1
began 3.3
partial 3.4
end1 4
stable 4.1 勾选每日新闻
pipe 4.2
sent 4.2 turn/start initial start
started 4.35
end2 4.8
activity 5
began 5.1
partial 5.2
end3 7
stable 7.3 再加上天气预报
sent 7.35 turn/steer addition update
steered 7.5
end4 7.8
activity 8
began 8.1
partial 8.2
model 9 weather
complete 9.2 1 other
end5 11
stable 11.3 不对把天气预报换成电影推荐
pipe 11.35
sent 11.35 turn/start revision start
started 11.6
model 11.8 correct
complete 11.9 2 correct
host 11.9 correct
end6 12
answer 12.1 correct
finished 13.1 0 correct"""


class NaturalTurns(unittest.TestCase):
    def test_distinguishes_in_flight_update_from_new_turn(self):
        row = stream_turns.score('codex', NATURAL, '', True)
        self.assertTrue(row['final_correct'])
        self.assertEqual((row['turns'], row['updates'], row['steering_acks']), (2, 1, 1))
        self.assertEqual([r['turn'] for r in row['speech']], [1, 1, 2])
        self.assertEqual([r['mode'] for r in row['speech']], ['start', 'update', 'start'])
        # The model finished before the trailing silence ran out.
        self.assertEqual(row['final_audio_end_to_answer_ms'], 900)
        self.assertEqual(row['final_write_to_answer_ms'], 550)
        self.assertFalse(row['old_model_after_revision'])
        # The preceding client message was weather, but the product's
        # answer could already be empty when the new voice activity began.
        self.assertEqual(row['completions'][0], dict(turn=1, at_ms=6200, answer='other'))

    def test_strict_final_labels_even_if_other_observations_pass(self):
        for tag in ('model 11.8', 'complete 11.9 2', 'answer 12.1', 'finished 13.1 0'):
            with self.subTest(tag=tag):
                text = NATURAL.replace(tag + ' correct', tag + ' other')
                self.assertFalse(stream_turns.score('codex', text, '', True)['final_correct'])

    def test_three_messages_one_claude_turn(self):
        text = NATURAL.replace('turn/start', 'user').replace('turn/steer', 'user')
        text = text.replace('started 4.35\n', '').replace('steered 7.5', 'pipe 7.35')
        text = text.replace('model 9 weather\ncomplete 9.2 1 other\n', '')
        text = text.replace('revision start', 'revision update').replace('complete 11.9 2', 'complete 11.9 1')
        text = text.replace('started 11.6', 'metadata 11.8 result 3 3 3 user_message_uuids')
        row = stream_turns.score('claude', text, '', True)
        self.assertTrue(row['final_correct'])
        self.assertEqual((row['turns'], row['updates']), (1, 2))
        self.assertEqual(row['claude_receipts'][0]['at_ms'], 8800)

    def test_three_independent_turns(self):
        text = NATURAL.replace('sent 7.35 turn/steer addition update',
                               'pipe 7.35\nsent 7.35 turn/start addition start')
        text = text.replace('steered 7.5', 'started 7.5')
        text = text.replace('complete 9.2 1', 'complete 9.2 2').replace('complete 11.9 2', 'complete 11.9 3')
        text = text.replace('end2 4.8', 'model 4.5 initial\ncomplete 4.6 1 initial\nend2 4.8')
        row = stream_turns.score('codex', text, '', True)
        self.assertEqual((row['turns'], row['updates']), (3, 0))
        self.assertTrue(row['final_correct'])

    def test_rejects_tool_restarts_and_mismatched_ack(self):
        self.assertRaises(ValueError, stream_turns.score, 'codex', NATURAL, ACTIONS, True)
        for before, after in [('started 11.6', 'steered 11.6'), ('started 11.6\n', ''),
                              ('end4 7.8', 'end4 6'), ('complete 11.9', 'complete 11.1'),
                              ('turn/steer', 'turn/start'), ('addition update', 'addition start'),
                              ('launched 17', 'launched 17\nlaunched 18')]:
            with self.subTest(before=before), self.assertRaises(ValueError):
                stream_turns.score('codex', NATURAL.replace(before, after), '', True)

    def test_completion_must_follow_own_writes_acks_and_model_output(self):
        for before, after in [('complete 11.9', 'complete 11.35001'), ('complete 11.9', 'complete 11.799999'),
                              ('model 9 weather\n', ''), ('model 9', 'model 9.3'),
                              ('complete 9.2', 'complete 11.5'), ('steered 7.5', 'steered 10'),
                              ('started 11.6', 'started 11.95'), ('started 11.6', 'started 11.85'),
                              ('finished 13.1', 'finished 12.5')]:
            with self.subTest(before=before, after=after), self.assertRaises(ValueError):
                stream_turns.score('codex', NATURAL.replace(before, after), '', True)

    def test_moving_completion_line_does_not_hide_late_result(self):
        text = NATURAL.replace('model 11.8 correct\ncomplete 11.9 2 correct',
                               'complete 11.7 2 correct\nmodel 11.8 correct')
        self.assertRaises(ValueError, stream_turns.score, 'codex', text, '', True)
        text = text.replace('turn/start', 'user').replace('turn/steer', 'user')
        text = text.replace('started 4.35\n', '').replace('steered 7.5', 'pipe 7.35').replace('started 11.6\n', '')
        self.assertRaises(ValueError, stream_turns.score, 'claude', text, '', True)

    def test_no_tools_including_status(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            (folder/'stream-turns').touch()
            (folder/'no-tools').touch()
            shutil.copy2(stream_turns.HERE/'virtual-board', folder)
            fixture = runpy.run_path(str(folder/'virtual-board'))
            board = fixture['Board']()
            with patch('time.sleep') as sleep:
                for tool in fixture['tools']:
                    self.assertRaises(ValueError, board.call, tool['name'], {})
                sleep.assert_not_called()
