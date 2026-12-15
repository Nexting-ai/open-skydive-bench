"""Audit raw in-memory device events. No product modules, external services or screen."""
from collections import defaultdict
import csv
import json
import sys

NAMES = ['日报', '周报', '月报', '天气预报', '电影推荐', '体育新闻']
OLD, NEW = NAMES[3:5]
LEADS = [500, 200, 100, 50]
SCENARIOS = ['control', 'partial', 'reorder', 'reuse_position', 'unchanged', 'disabled', 'bindings']
EXPECTED = {(name, 1, 100 if name == 'partial' else 0) for name in SCENARIOS} | {
    ('redirect', trial, lead) for trial in range(1, 6) for lead in LEADS}
# Bound scheduler slippage without letting adjacent bands (50 ms apart)
# overlap. The historical run without zero timer tolerance slipped by up to 39.08 ms.
MAX_WAKE_LAG_MS = 40


def device_sequence(row, expected_points):
    """Match PlanProbe's physical path in log order, including same-tick events."""
    scenario = row['scenario']
    replaced = scenario in ('redirect', 'partial')
    trace = row['events']
    if replaced:
        # The cancelled callback can wake up during the new job, even between
        # its effect and verification. It is checked separately against its deadline.
        delayed = [e['name'] for e in trace if e['name'] in ('callback', 'blocked')]
        if delayed != ['callback', 'blocked']:
            return False
        trace = [e for e in trace if e['name'] not in ('callback', 'blocked')]
    if scenario == 'disabled':
        return [e['name'] for e in trace] in (['pending', 'receipt', 'end'], ['rejected', 'end'])

    expected = ['resolved'] if scenario == 'bindings' else []
    expected.append('pending')
    devices = []
    for label in expected_points:
        if replaced and label == NEW:
            devices.append(OLD)
            expected.extend(['device', 'deadline', 'cancel', 'receipt', 'released', 'pending'])
        devices.append(label)
        expected.append('device')
        if scenario == 'control':
            expected.extend(['deadline', 'callback'])
        expected.append('input')
        if scenario != 'unchanged':
            expected.append('effect')
    if scenario != 'unchanged':
        expected.append('verified')
    expected.extend(['receipt', 'end'])
    if ([e['name'] for e in trace] != expected or
            [e['value'] for e in trace if e['name'] == 'device'] != devices):
        return False
    # The fixture sleeps before ordinary input and before exposing feedback.
    # Do not let a fabricated near-zero duration count as a fast correct hit.
    for event, following in zip(trace, trace[1:]):
        delay = following['us'] - event['us']
        if event['name'] == 'device' and following['name'] == 'input' and delay < 30_000:
            return False
        if (event['name'] == 'effect' or (scenario == 'unchanged' and event['name'] == 'input')) and delay < 17_000:
            return False
    return True


def score(row):
    scenario = row['scenario']
    if (type(row['trial']) is not int or type(row['leadMS']) is not int
            or (scenario, row['trial'], row['leadMS']) not in EXPECTED):
        raise ValueError('Invalid trial')
    replaced = scenario in ('redirect', 'partial')
    events = defaultdict(list)
    last = -1
    for item in row['events']:
        key, value, us = item['name'], item['value'], item['us']
        if type(us) is not int or us < 0 or us < last or key not in (
                'device', 'pending', 'receipt', 'input', 'effect', 'deadline', 'cancel',
                'released', 'end', 'resolved', 'callback', 'blocked', 'verified', 'rejected'):
            raise ValueError('Unknown event or invalid clock')
        if not isinstance(value, str) or (value and key not in (
                'device', 'receipt', 'input', 'effect', 'blocked', 'end')):
            raise ValueError('Unexpected event payload')
        if key != 'deadline':  # planned instant, recorded before it happens
            last = us
        events[key].append((us, value))

    def stamp(key):
        event, = events[key]
        return event[0]

    def values(key):
        return [value for _, value in events[key]]

    def ms(end, start):
        return (end-start)/1000

    # Reconstruct hit identities from coordinates and row order. The collision
    # case deliberately puts the third checkbox on the first one's old spot.
    shift = 1 if scenario in ('reorder', 'bindings') else 2
    points = []
    for ordinal, (when, point) in enumerate(events['input']):
        x, y = map(int, point.split(','))
        slot = (y-48)//72
        if not (48 <= x < 80 and 0 <= slot < len(NAMES) and (y-48) % 72 < 32):
            raise ValueError('Missed input')
        points.append((when, NAMES[(slot-shift*ordinal) % len(NAMES)]))

    desired = {'control': [OLD], 'partial': [NAMES[0], NEW], 'redirect': [NEW],
               'unchanged': [], 'disabled': []}.get(scenario, NAMES[:3])
    expected_points = [NAMES[0]] if scenario == 'unchanged' else desired
    receipts = ['cancelled', 'verified'] if replaced else [
        'failed' if scenario in ('disabled', 'unchanged') else 'verified']
    refused = bool(events['rejected'])
    if refused and scenario == 'disabled':
        receipts = []
    if receipts and (not events['receipt'] or not events['pending']):
        raise ValueError('Incomplete job')
    actual = values('effect')
    valid = (device_sequence(row, expected_points) and values('receipt') == receipts
             and [label for _, label in points] == expected_points and actual == desired
             and sorted(row['checked']) == sorted(desired) and values('end') == ['idle'])
    finished = stamp('end')
    if finished != last or row['events'][-1]['name'] != 'end':
        raise ValueError('Incomplete trace')
    if replaced or scenario == 'control':
        scheduled = [t for t, label in events['device'] if label == OLD]
        valid &= len(scheduled) == 1 and 650 <= ms(stamp('deadline'), scheduled[0]) < 660
    lead = cancel_ack = released = hit = verified = old_input = old_effect = ''
    if replaced:
        cancel, due = stamp('cancel'), stamp('deadline')
        lead = ms(due, cancel)
        cancel_ack = ms(events['receipt'][0][0], cancel)
        released = ms(stamp('released'), cancel)
        verified = ms(events['receipt'][-1][0], cancel)
        old_input = sum(t >= cancel and name == OLD for t, name in points)
        old_effect = sum(t >= cancel and name == OLD for t, name in events['effect'])
        new = [when for when, name in events['effect'] if name == NEW]
        if new:
            hit = ms(new[0], cancel)
        valid &= (row['leadMS'] - MAX_WAKE_LAG_MS <= lead <= row['leadMS'] + 1
                  and values('blocked') == [OLD] and len(events['callback']) == 1
                  and 0 <= cancel_ack <= released and hit != '' and released <= hit <= verified
                  and old_input == old_effect == 0 and due <= stamp('callback') <= stamp('blocked')
                  and finished >= due + 100_000 and cancel < events['pending'][-1][0])
        if scenario == 'partial':
            valid &= bool(events['effect']) and events['effect'][0][0] < cancel
    elif scenario == 'control':
        valid &= (not events['blocked'] and len(points) == 1
                  and stamp('deadline') <= stamp('callback') <= points[0][0])
    return dict(scenario=scenario, trial=row['trial'], planned_lead_ms=row['leadMS'], actual_lead_ms=lead,
                cancel_receipt_ms=cancel_ack, writer_free_ms=released,
                old_input_after_cancel=old_input, old_effect_after_cancel=old_effect,
                new_effect_ms=hit, new_verified_ms=verified, receipts='rejected' if refused else '|'.join(values('receipt')),
                inputs='|'.join(label for _, label in points), effects='|'.join(actual),
                checked='|'.join(row['checked']), passed=int(valid))


def read(stream):
    rows = [json.loads(line) for line in stream]
    keys = [(r['scenario'], r['trial'], r['leadMS']) for r in rows]
    if len(keys) != len(EXPECTED) or set(keys) != EXPECTED:
        raise ValueError('Missing, extra or duplicate trial')
    results = [score(row) for row in rows]
    # Renumbering a trace or shifting the trial origin cannot turn it into
    # independent evidence. Keep the denominator and fail every replayed copy.
    trials = defaultdict(list)
    for row, result in zip(rows, results):
        if row['scenario'] == 'redirect':
            origin = row['events'][0]['us']
            trace = tuple((e['name'], e['value'], e['us'] - origin) for e in row['events'])
            trials[trace].append(result)
    for copies in trials.values():
        if len(copies) > 1:
            for result in copies:
                result['passed'] = 0
    return results


if __name__ == '__main__':
    with open(sys.argv[1], encoding='utf8') as source:
        results = read(source)
    writer = csv.DictWriter(sys.stdout, fieldnames=results[0], lineterminator='\n')
    writer.writeheader()
    writer.writerows(results)
    sys.exit(0 if all(r['passed'] for r in results) else 1)
