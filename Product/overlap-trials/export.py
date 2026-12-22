"""Export a fixed set of headless, paced strategy trials. Never starts a client."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import wave

import rescore
from rescore import strategy_trials

# Only clocks, virtual coordinates, synthetic instructions and test verdicts
# can leave the local run folder. An unrecognized record invalidates its trial.
NUMBER = r'[0-9]{1,12}(?:\.[0-9]{1,18})?'
LOG = re.compile(
    rf'(?:(?:connect|ready|attached|pipe|reply|advance[23]|end[0-4]|text[5-7]|done[1-7]'
    rf'|(?:stable|candidate|prefetch|opening|frame|prescan|granted|local|localVerified)[1-4]'
    rf'|opensky_(?:act|start|status|stop)|rejected|verified) {NUMBER}'
    rf'|issued {NUMBER} {NUMBER} {NUMBER}|clicked [1-4] {NUMBER} [0-5]'
    r'|textOK [5-7] (?:true|false)|sameProcess (?:true|false) [0-9]{1,2} [0-9]{1,2}'
    r'|transcript [1-4] [勾选每日新闻天气预报体育电影推荐旋 。！.!]{1,32}|ineligible [1-4])')
TOKEN = re.compile(r'1|2|3|4|[0-9A-F]{8}|r6|t3|q1|z9|k4|a5|check|uncheck|checked|ids|voice_strategy')


def sanitize(lines):
    result = []
    for line in lines.splitlines():
        if re.fullmatch('launched [0-9]{1,10}', line) and int(line.split()[1]) > 1:
            result.append('launched 1001')
        elif LOG.fullmatch(line):
            result.append(line)
        else:
            result.append('FAIL')
    return '\n'.join(result) + ('\n' if result else '')


def known(value):
    if isinstance(value, dict):
        return all(known(k) and known(v) for k, v in value.items())
    if isinstance(value, list):
        return all(known(v) for v in value)
    return isinstance(value, bool) or (isinstance(value, str) and TOKEN.fullmatch(value))


def inputs(folder):
    # Compare unpadded samples with the exact batch used for the serial
    # baseline. Keep only digests and lengths. Do not copy any audio.
    expected = json.loads((rescore.HERE.parent/'strategy-results/builds.json').read_text())['samples']
    hashes, durations = {}, []
    for i in range(5):
        name = f'{i}.wav'
        audio = (folder/name).read_bytes()
        hashes[name] = hashlib.sha256(audio).hexdigest()
        with wave.open(io.BytesIO(audio)) as src:
            if src.getparams()[:3] != (1, 2, 24000):
                raise ValueError('Unexpected audio format')
            durations.append(src.getnframes()/24000)
            pcm = src.readframes(src.getnframes())
        pad = 38400 if i >= 2 else 0
        if pcm[:pad] != bytes(pad):
            raise ValueError('Missing 800 ms of leading silence')
        clip = io.BytesIO()
        with wave.open(clip, 'wb') as out:
            out.setparams((1, 2, 24000, 0, 'NONE', ''))
            out.writeframes(pcm[pad:])
        if hashlib.sha256(clip.getvalue()).hexdigest() != expected[name]:
            raise ValueError('Different serial reference audio')
    for name in ('BenchProbe', 'virtual-board'):
        hashes[name] = hashlib.sha256((folder/name).read_bytes()).hexdigest()
    return hashes, durations


def read(project, client, archive):
    folder = project/'warm'
    if not (folder/'events').is_file():
        return {'setup_error': 'missing_events'}
    if not all((folder/name).is_file() for name in ('comparison', 'continuation', 'paced', 'overlap')):
        return {'setup_error': 'missing_flags'}
    try:
        hashes, durations = inputs(folder)
    except (OSError, EOFError, wave.Error, ValueError):
        return {'setup_error': 'invalid_inputs'}
    if hashes != archive.setdefault('sha256', hashes):
        return {'setup_error': 'mixed_build_or_audio'}
    archive.setdefault('durations_s', durations)
    try:
        data = strategy_trials.read_trial(folder, client, 'prepared')
        checked = json.loads((folder/'checks.json').read_text())
        if (not isinstance(checked, list) or len(checked) != 6 or
                any(type(v) is not bool for v in checked)):
            raise ValueError('Invalid checks')
        if not all(known(data[k]) for k in ('handles', 'decisions', 'strategies')):
            return {'setup_error': 'unexpected_control_data'}
        for key in ('events', 'actions'):
            data[key] = sanitize(data[key])
    except (OSError, ValueError):
        return {'setup_error': 'unreadable_evidence'}
    record = dict(data=data, checked=''.join(str(int(v)) for v in checked))
    path = project/'rows.json'
    # A rejected attempt can leave an empty stdout file and a valid trace
    # through the failure. Keep the trace and never count a partial answer.
    try:
        expected = strategy_trials.score(data)
    except (KeyError, ValueError, TypeError, IndexError):
        return record  # rescore will classify the failed trace
    try:
        if json.loads(path.read_text()) != expected:
            record['setup_error'] = 'score_mismatch'
    except (OSError, ValueError):
        record['setup_error'] = 'missing_receipt'
    return record


def collect(root, count):
    names = rescore.plan(count)
    if any(p.name not in names and re.fullmatch(r'(?:claude|codex)-run[0-9]+', p.name)
           for p in root.iterdir()):
        raise ValueError('Extra trial outside the plan. Include every attempt.')
    archive = dict(runs_per_client=count, trials={})
    for name in names:
        archive['trials'][name] = read(root/name, name.split('-')[0], archive)
    return archive


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('--runs', type=int, required=True, help='Planned attempts per client')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    archive = collect(args.root, args.runs)
    rows = list(rescore.evaluate(archive))
    stats = rescore.summary(rows, args.runs)
    args.out.mkdir(mode=0o700, parents=True, exist_ok=True)
    (args.out/'observations.json').write_text(json.dumps(archive, indent=2, ensure_ascii=False)+'\n')
    with (args.out/'scores.csv').open('w', newline='') as out:
        rescore.write_csv(rows, out)
    (args.out/'summary.json').write_text(json.dumps(stats, indent=2)+'\n')
    print(json.dumps(stats, indent=2))
