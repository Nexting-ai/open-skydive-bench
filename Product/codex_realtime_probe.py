"""Opt-in, empty WebRTC handshake with the model of a fresh ephemeral Codex thread.

No turn, media source, data-channel input, model retry, or saved protocol trace.
Run with Python 3.12 and aiortc. Only --use-account starts Codex.
"""
import asyncio
import json
import logging
import os
import re
import sys
import tempfile
from contextlib import suppress


def model_name(value):
    # Only report a short OpenAI model slug, never a URL, session ID or error.
    if isinstance(value, str) and re.fullmatch(r'(?:gpt-[a-z0-9]|o[0-9])[a-z0-9.-]{0,47}', value):
        return value
    return 'unknown'


def started_model(data):
    """Ignore negotiation and other events. Only session.started attests a model."""
    try:
        event = json.loads(data)
    except (ValueError, TypeError):
        return None
    if not isinstance(event, dict) or event.get('type') != 'session.started':
        return None
    session = event.get('session')
    values = [obj['model'] for obj in (event, session) if isinstance(obj, dict) and 'model' in obj]
    if not values or any(value != values[0] for value in values):
        return 'unknown'
    return model_name(values[0])


def command():
    args = ['codex', 'app-server', '--listen', 'stdio://']
    for feature in ('shell_tool', 'apps', 'plugins', 'hooks', 'multi_agent', 'computer_use',
                    'browser_use', 'image_generation', 'view_image'):
        args.extend(['--disable', feature])
    return args + ['-c', 'web_search="disabled"', '-c', 'sandbox_mode="read-only"',
                   '-c', 'approval_policy="never"']


async def send(proc, method, number=None, **params):
    msg = {'method': method, 'params': params}
    if number is not None:
        msg['id'] = number
    proc.stdin.write(json.dumps(msg).encode() + b'\n')
    await proc.stdin.drain()


async def receive(proc):
    msg = json.loads(await proc.stdout.readline())
    if not isinstance(msg, dict) or 'error' in msg:
        raise ValueError
    return msg


async def request(proc, method, number, **params):
    await send(proc, method, number, **params)
    while True:
        msg = await receive(proc)
        if msg.get('id') == number and 'result' in msg:
            return msg['result']


async def ephemeral_thread(proc, cwd):
    await request(proc, 'initialize', 1, clientInfo={'name': 'opensky_bench', 'version': '1'},
                  capabilities={'experimentalApi': True})
    await send(proc, 'initialized')
    cfg = (await request(proc, 'config/read', 2, includeLayers=False, cwd=cwd))['config']
    locked = {key: {'enabled': False, 'required': False} for key in cfg.get('mcp_servers', {})}
    configured = cfg.get('model')
    if configured is not None and model_name(configured) == 'unknown':
        raise ValueError
    result = await request(proc, 'thread/start', 3, modelProvider='openai', model=configured,
                           allowProviderModelFallback=False, ephemeral=True, cwd=cwd,
                           sandbox='read-only', approvalPolicy='never', config={'mcp_servers': locked})
    model = model_name(result.get('model'))
    if (result.get('modelProvider') != 'openai' or model == 'unknown'
            or configured is not None and model != configured):
        raise ValueError
    return result['thread']['id'], model


async def negotiate(proc, pc, thread, model):
    from aiortc import RTCSessionDescription

    # No track is attached. Use the original offer, never the gathered local
    # description, which can contain host addresses. Never trickle candidates.
    offer = await pc.createOffer()
    await pc.setLocalDescription(offer)
    if 'candidate:' in offer.sdp.lower():
        raise ValueError
    await send(proc, 'thread/realtime/start', 4, threadId=thread, version='v3', model=model,
               outputModality='audio', includeStartupContext=False, clientManagedHandoffs=True,
               transport={'type': 'webrtc', 'sdp': offer.sdp})
    accepted = answered = False
    while not (accepted and answered):
        msg = await receive(proc)
        if msg.get('id') == 4 and 'result' in msg:
            accepted = True
        method = msg.get('method', '')
        params = msg.get('params', {})
        if params.get('threadId') != thread:
            continue
        if method in ('thread/realtime/error', 'thread/realtime/closed'):
            raise ValueError
        if method == 'thread/realtime/sdp':
            await pc.setRemoteDescription(RTCSessionDescription(sdp=params['sdp'], type='answer'))
            answered = True


async def handshake(proc, pc, cwd):
    thread, model = await ephemeral_thread(proc, cwd)
    result = asyncio.get_running_loop().create_future()
    pc.addTransceiver('audio', direction='recvonly')
    channel = pc.createDataChannel('oai-events')

    @channel.on('message')
    def on_message(data):
        actual = started_model(data)
        if actual is not None and not result.done():
            result.set_result(actual)

    try:
        await negotiate(proc, pc, thread, model)
        actual = await result
        status = 'unknown' if actual == 'unknown' else 'matched' if actual == model else 'mismatch'
        return status, actual
    finally:
        with suppress(TimeoutError, OSError):
            await asyncio.wait_for(send(proc, 'thread/realtime/stop', 5, threadId=thread), 2)


async def shutdown(proc):
    proc.stdin.close()
    for action in (None, proc.terminate, proc.kill):
        if action:
            with suppress(ProcessLookupError):
                action()
        try:
            await asyncio.wait_for(proc.communicate(), 3)
            return
        except TimeoutError:
            continue
    raise TimeoutError


async def probe():
    from aiortc import RTCConfiguration, RTCPeerConnection

    with tempfile.TemporaryDirectory(prefix='opensky-rtc-') as cwd:
        pc = RTCPeerConnection(configuration=RTCConfiguration(iceServers=[]))
        try:
            proc = await asyncio.create_subprocess_exec(
                *command(), cwd=cwd, env=dict(os.environ, PWD=cwd, TMPDIR=cwd),
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL, limit=2**20)
            try:
                return await asyncio.wait_for(handshake(proc, pc, cwd), 45)
            finally:
                await shutdown(proc)
        finally:
            await asyncio.wait_for(pc.close(), 3)


def main(args):
    if args != ['--use-account']:
        print('status=disabled model=unknown')
        return 2
    logging.disable(logging.CRITICAL)
    try:
        status, actual = asyncio.run(probe())
    except TimeoutError:
        status, actual = 'timeout', 'unknown'
    except (Exception, KeyboardInterrupt):
        # RPC errors and library exceptions can include SDP or account metadata.
        status, actual = 'failed', 'unknown'
    print(f'status={status} model={actual}')
    return 0 if status == 'matched' else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
