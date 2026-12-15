import asyncio
import io
import json
from contextlib import redirect_stdout
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import codex_realtime_probe as probe


class ProbeSafety(unittest.TestCase):
    def test_only_explicit_opt_in(self):
        with patch.object(probe, 'probe') as run, redirect_stdout(io.StringIO()):
            for args in ([], ['--use-acc'], ['--use-account', '--model', 'other']):
                self.assertNotEqual(probe.main(args), 0)
            run.assert_not_called()

    def test_extract_only_started_model(self):
        for event in ({'model': 'gpt-5.5'}, {'session': {'model': 'gpt-5.5'}}):
            signal = json.dumps(dict(event, type='session.started', id='private'))
            self.assertEqual(probe.started_model(signal), 'gpt-5.5')
        for data in ('invalid', 'null', '{"type":"session.created","model":"gpt-5.5"}'):
            self.assertIsNone(probe.started_model(data))
        for event in ({}, {'model': 'private'}, {'session': {'model': 'gpt-5\nprivate'}},
                      {'model': 'gpt-5', 'session': {'model': 'gpt-4'}}):
            self.assertEqual(probe.started_model(json.dumps(dict(event, type='session.started'))), 'unknown')

    def test_errors_are_redacted(self):
        out = io.StringIO()
        with patch.object(probe, 'probe', AsyncMock(side_effect=ValueError('private'))), redirect_stdout(out):
            self.assertEqual(probe.main(['--use-account']), 1)
        self.assertEqual(out.getvalue(), 'status=failed model=unknown\n')


def server(provider='openai', model='gpt-5.5'):
    proc = Mock()
    proc.stdin.drain = AsyncMock()
    proc.stdout = asyncio.StreamReader()
    messages = [
        {'id': 1, 'result': {}},
        {'id': 2, 'result': {'config': {'mcp_servers': {'example': {}}, 'model': 'gpt-5.5'}}},
        {'id': 3, 'result': {'model': model, 'modelProvider': provider, 'thread': {'id': 'new'}}},
        {'method': 'thread/realtime/sdp', 'params': {'threadId': 'other', 'sdp': 'wrong'}},
        {'method': 'thread/realtime/sdp', 'params': {'threadId': 'new', 'sdp': 'answer'}},
        {'id': 4, 'result': {}},
    ]
    for msg in messages:
        proc.stdout.feed_data(json.dumps(msg).encode() + b'\n')
    proc.stdout.feed_eof()
    return proc


def requests(proc):
    return [json.loads(call.args[0]) for call in proc.stdin.write.call_args_list]


def peer(actual='gpt-5.5', offer='empty'):
    pc = Mock()
    pc.createOffer = AsyncMock(return_value=SimpleNamespace(sdp=offer))
    pc.setLocalDescription = AsyncMock()
    pc.localDescription.sdp = 'a=candidate:private'

    async def answer(description):
        if description.sdp != 'answer':
            raise ValueError
        on_message = pc.createDataChannel.return_value.on.return_value.call_args.args[0]
        on_message(json.dumps({'type': 'session.started', 'session': {'model': actual}}))

    pc.setRemoteDescription = answer
    return pc


@patch.dict('sys.modules', {'aiortc': SimpleNamespace(RTCSessionDescription=SimpleNamespace)})
class Handshake(unittest.IsolatedAsyncioTestCase):
    async def test_empty_one_shot(self):
        proc, pc = server(), peer()
        self.assertEqual(await probe.handshake(proc, pc, 'temp'), ('matched', 'gpt-5.5'))
        sent = requests(proc)
        self.assertEqual([msg['method'] for msg in sent], [
            'initialize', 'initialized', 'config/read', 'thread/start',
            'thread/realtime/start', 'thread/realtime/stop'])
        thread = sent[3]['params']
        self.assertTrue(thread['ephemeral'])
        self.assertFalse(thread['allowProviderModelFallback'])
        self.assertEqual(thread['modelProvider'], 'openai')
        self.assertEqual(thread['sandbox'], 'read-only')
        self.assertFalse(thread['config']['mcp_servers']['example']['enabled'])
        rtc = sent[4]['params']
        self.assertEqual(rtc['model'], thread['model'])
        self.assertEqual(rtc['transport'], {'type': 'webrtc', 'sdp': 'empty'})
        self.assertFalse(rtc['includeStartupContext'])
        self.assertNotIn('prompt', rtc)
        pc.addTransceiver.assert_called_once_with('audio', direction='recvonly')
        pc.addTrack.assert_not_called()
        pc.createDataChannel.return_value.send.assert_not_called()

    async def test_refuse_wrong_provider_model_or_candidates(self):
        for proc, pc in [(server('other'), peer()), (server(model='gpt-4'), peer()),
                         (server(), peer(offer='v=0\r\na=candidate:private'))]:
            with self.assertRaises(ValueError):
                await probe.handshake(proc, pc, 'temp')
            self.assertNotIn('thread/realtime/start', [msg['method'] for msg in requests(proc)])

    async def test_no_retry_or_assumption(self):
        for actual, expected in [('gpt-4', ('mismatch', 'gpt-4')), (None, ('unknown', 'unknown'))]:
            proc = server()
            self.assertEqual(await probe.handshake(proc, peer(actual), 'temp'), expected)
            self.assertEqual([msg['method'] for msg in requests(proc)].count('thread/realtime/start'), 1)

    async def test_timeout_shutdown(self):
        proc = server()
        proc.communicate = AsyncMock(side_effect=[TimeoutError, TimeoutError, (None, None)])
        await probe.shutdown(proc)
        proc.stdin.close.assert_called_once()
        proc.terminate.assert_called_once()
        proc.kill.assert_called_once()
