"""One new, isolated real-client voice trial or a no-account cancellation probe."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import wave

HERE = Path(__file__).resolve().parent
SPOKEN = '玩一下二零四八，连续走六步，尽量合并数字。'


def write_audio(path, data):
    with wave.open(str(path), 'wb') as out:
        out.setparams((1, 2, 24000, 0, 'NONE', ''))
        out.writeframes(data)


def samples(root, *, stop=False, minute=False):
    root.mkdir(mode=0o700)
    words = '玩一下二零四八，连续玩一分钟，尽量合并数字。' if minute else SPOKEN
    subprocess.run(['say', '-v', 'Tingting', '-r', '185', '-o', root/'speech.aiff', '停下' if stop else words], check=True)
    subprocess.run(['afconvert', '-f', 'WAVE', '-d', 'LEI16@24000', '-c', '1', root/'speech.aiff', root/'raw.wav'], check=True)
    with wave.open(str(root/'raw.wav')) as audio:
        if audio.getparams()[:3] != (1,2,24000):
            raise ValueError('Audio format changed')
        pcm = audio.readframes(audio.getnframes())
    end = len(pcm)
    while end and abs(struct.unpack_from('<h',pcm,end-2)[0]) <= 800:
        end -= 2
    if stop:
        # Time zero is the first sample over the same amplitude threshold
        # used to trim the tail. Log delivery of the first packet separately.
        start = 0
        while start < end and abs(struct.unpack_from('<h', pcm, start)[0]) <= 800:
            start += 2
        if end - start < 9600:
            raise ValueError('Missing stop audio')
        write_audio(root/'onset.wav', pcm[start:start+960])
        write_audio(root/'stop.wav', pcm[start+960:end])
    else:
        if end < 48000:
            raise ValueError('Missing speech')
        write_audio(root/'speech.wav', pcm[:end])
    write_audio(root/'silence.wav', bytes(48000))


def run(probe, directory, mode, *, client=None, audio=None, use_account=False):
    local = {'stop': '--check-stop', 'voice-stop': '--voice-stop'}
    if mode == 'voice-stop' and not audio:
        raise ValueError('A voice stop probe requires --audio from stop-audio')
    if mode not in local and not (use_account and client and audio):
        raise ValueError('A real session requires --use-account, --client and --audio')
    node = shutil.which('node')
    if not node:
        raise ValueError('Node.js is required')
    directory.mkdir(mode=0o700)
    names = ['BrowserProbe', 'driver.cjs']
    shutil.copy2(probe, directory/names[0])
    shutil.copy2(HERE/names[1], directory/names[1])
    runtime = {k:os.environ[k] for k in ('PATH','HOME','NODE_PATH','OPEN_SKYDIVE_HEADLESS_SHELL') if k in os.environ}
    runtime.update(node=node, TMPDIR=str(directory))
    (directory/'runtime.json').write_text(json.dumps(runtime))
    for tag in ('bridge','voice'):
        (directory/(tag+'.jsonl')).touch(exist_ok=False)
    if mode != 'stop':
        speech = ['onset.wav', 'stop.wav'] if mode == 'voice-stop' else ['speech.wav']
        if mode in ('barge', 'barge-wait'):
            speech.extend(['onset.wav', 'stop.wav'])
        for name in ['silence.wav', *speech]:
            shutil.copy2(audio/name, directory/name)
            names.append(name)
    if mode in ('single', 'prepared', 'minute', 'overlap', 'barge', 'barge-wait'):
        (directory/mode).touch()
    hashes = {n:hashlib.sha256((directory/n).read_bytes()).hexdigest() for n in names}
    (directory/'digests.json').write_text(json.dumps(hashes, indent=2)+'\n')
    try:
        with (directory/'local.log').open('w') as out:
            subprocess.run([directory/'BrowserProbe', local.get(mode, client)],
                           cwd=directory, stdout=out, stderr=out, timeout=280 if mode == "prepared" else 205, check=True)
        if mode in ('minute', 'overlap', 'barge', 'barge-wait'):
            from score_minute import barge, trial
            if mode.startswith('barge'):
                result = barge(directory, waiting=mode == 'barge-wait')
            else:
                result = trial(directory, overlap=mode == 'overlap')
            if not result['ok']:
                raise ValueError(result['error'])
    finally:
        if mode == 'prepared':
            for name in ('prepared-frame.json', 'prepared-frame.json.tmp'):
                (directory/name).unlink(missing_ok=True)


if __name__ == '__main__':
    os.umask(0o077)
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('mode', choices=('audio','stop-audio','stop','voice-stop','batch','single','prepared','minute-audio','minute','overlap','barge','barge-wait'))
    p.add_argument('directory', type=Path)
    p.add_argument('--probe',type=Path)
    p.add_argument('--client', choices=('claude','codex'))
    p.add_argument('--audio',type=Path)
    p.add_argument('--use-account',action='store_true')
    args=p.parse_args()
    if args.mode in ('audio','stop-audio','minute-audio'):
        samples(args.directory, stop=args.mode=='stop-audio', minute=args.mode=='minute-audio')
    elif not args.probe:
        p.error('A probe is required')
    else:
        run(args.probe,args.directory.resolve(),args.mode,client=args.client,audio=args.audio,use_account=args.use_account)
