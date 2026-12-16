"""Rebuild the public table solely from sanitized observations, without clients."""
import csv
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import strategy_trials


def validate(trial, frame_ms):
    if trial['frame_ms'] != frame_ms or trial['between_ms'] != 800:
        raise ValueError('Non-matching device or speech interval')
    try:
        rows = strategy_trials.score(trial)
    except ValueError:
        if not trial['passed'] and (any(line.startswith('FAIL ') for line in trial['events'].splitlines())
                                    or any(line.startswith('rejected ') for line in trial['actions'].splitlines())):
            return []
        raise
    if not trial['passed']:
        raise ValueError('Failed trial falsely labeled')
    return rows


def table(data):
    for run, trial in data.items():
        rows = validate(trial, 0 if run in ('none-zeroEnd', 'codex-zeroEnd', 'claude-zeroEnd', 'claude-zeroRetry') else 60)
        meta = [run, trial['build'], trial['client'], trial['arm'], int(trial['paced']), trial['frame_ms']]
        if not rows:
            yield meta + ['failed'] + ['']*8
        for row in rows:
            hit = row['audio_end_to_hit_ms']
            yield meta + ['complete', row['turn'], row['target'], row['route'],
                          row['audio_end_to_transcript_ms'], row.get('pipe_to_tool_ms', ''),
                          hit, int(hit <= 170), row['input_end_to_completion_ms']]


def write(out):
    writer = csv.writer(out, lineterminator='\n')
    writer.writerow(['trial', 'build', 'client', 'arm', 'paced', 'frame_ms', 'status', 'turn', 'target',
                     'route', 'speech_ms', 'pipe_to_tool_ms', 'hit_ms', 'within_170', 'completion_ms'])
    writer.writerows(table(json.loads((HERE/'observations.json').read_text())))


if __name__ == '__main__':
    write(sys.stdout)
