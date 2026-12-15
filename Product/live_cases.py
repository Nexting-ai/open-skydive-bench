"""Explicit paid run against one dedicated, otherwise idle test session."""
from pathlib import Path
import argparse
import base64
import os
import runpy
import hashlib
import json
import shutil
import subprocess
import wave
import time

HERE = Path(__file__).resolve().parent
CASES = [v+str(rate) for rate in (185,155,215) for v in ('Tingting','Meijia')]


def prepare_first(out):
    if os.environ.get('OPENSKY_BENCH_FIRST') != '1':
        return
    if os.environ.get('OPENSKY_BENCH_QUICK') != '1':
        raise ValueError('First frame requires quick mode')
    board = runpy.run_path(str(out/'virtual-board'))
    size = 2 if (out/'redirect').exists() else 1
    for cell in (board['sequence'][:size] or [0, 1]):
        data = base64.b64decode(board['image'](cell)['data'])
        (out/f'first-{cell}.png').write_bytes(data)


def prepare(out, samples, case, local=False):
    manifest = json.loads((HERE.parent/'Nexting-Voice/manifest.json').read_text())
    files = []
    for label in ('silence', 'blue', 'red'):
        if label == 'silence':
            pcm = bytes(48000)
        else:
            name = case+'-'+label+'.pcm'
            pcm = (samples/name).read_bytes()
            if hashlib.sha256(pcm).hexdigest() != manifest[name]['sha256']:
                raise ValueError('Wrong sample')
        # The model route keeps feeding silence while awaiting its answer.
        # Give the local executor the same tail as session_cases.py.
        if local and label == 'red':
            pcm += bytes(96000)
        path = out/(label+'.wav')
        with wave.open(str(path), 'wb') as f:
            f.setparams((1,2,24000,0,'NONE',''))
            f.writeframes(pcm)
        files.append(str(path))
    return files


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('probe', type=Path)
    ap.add_argument('client', choices=('claude','codex','opencode','gemini','cursor-agent'))
    ap.add_argument('root', type=Path)
    ap.add_argument('samples', type=Path)
    ap.add_argument('--session', default='new')
    ap.add_argument('--cases', nargs='+', choices=CASES, default=CASES)
    ap.add_argument('--connected-local', action='store_true')
    ap.add_argument('--use-account', action='store_true', required=True)
    a = ap.parse_args()
    exe, root = a.probe.resolve(), a.root.resolve()
    if a.client in ('claude','codex') and a.session == 'new':
        ap.error('Specify the test session created in root')
    if a.connected_local and a.client not in ('claude','codex'):
        ap.error('Connected local replay needs a Codex or Claude Code session')
    if not root.is_dir():
        ap.error('Create the dedicated client directory first')
    if len(set(a.cases)) != len(a.cases):
        ap.error('Duplicate case')
    failures = 0
    for case in a.cases:
        out = root/(('local-' if a.connected_local else '')+case)
        out.mkdir(mode=0o700)
        shutil.copy2(HERE/'virtual-board', out/'virtual-board')
        shutil.copy2(exe, out/'BenchProbe')
        if not a.connected_local:
            prepare_first(out)
        files = prepare(out, a.samples.resolve(), case, a.connected_local)
        try:
            with (out/'events').open('w') as log:
                p = subprocess.run([exe,'--connected-local' if a.connected_local else '--real-agent',a.client,a.session,out,*files],cwd=root,
                                   stdout=log,stderr=subprocess.STDOUT,timeout=175)
            ok = p.returncode == 0
        except subprocess.TimeoutExpired:
            ok = False
        print(a.client,case,'completed' if ok else 'failed',flush=True)
        if not ok:
            failures += 1
            log = (out/'events').read_text()
            if 'FAIL Connection failed' in log or 'FAIL Stopped' in log or 'ready ' not in log or not 'FAIL' in log:
                break
        time.sleep(1)
    raise SystemExit(1 if failures else 0)


if __name__ == '__main__':
    main()
