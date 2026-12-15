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


def score(row):
    scenario = row['scenario']
    replaced = scenario in ('redirect', 'partial')
    events = defaultdict(list)
    last = -1
    for item in row['events']:
        key, value, us = item['name'], item['value'], item['us']
        if type(us) is not int or us < 0 or us < last or key not in (
                'device', 'pending', 'receipt', 'input', 'effect', 'deadline', 'cancel',
                'released', 'end', 'resolved', 'callback', 'blocked', 'verified', 'rejected'):
            raise ValueError('Unknown event or invalid clock')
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
    valid = (values('receipt') == receipts and len(events['pending']) == len(receipts)
             and len(events['verified']) == receipts.count('verified')
             and (not refused or (scenario == 'disabled' and len(events['rejected']) == 1))
             and [label for _, label in points] == expected_points and actual == desired
             and sorted(row['checked']) == sorted(desired) and values('end') == ['idle']
             and len(events['resolved']) == int(scenario == 'bindings'))
    finished = stamp('end')
    if finished != last or row['events'][-1]['name'] != 'end':
        raise ValueError('Incomplete trace')
    for (start, _), (stop, _) in zip(events['pending'], events['receipt']):
        valid &= start <= stop <= finished
    if events['verified']:
        valid &= bool(events['receipt'] and events['effect'])
        if events['receipt'] and events['effect']:
            valid &= events['effect'][-1][0] <= stamp('verified') <= events['receipt'][-1][0]
    if events['receipt']:
        for (issue, _), (effect, _) in zip(points, events['effect']):
            valid &= issue <= effect <= events['receipt'][-1][0]

    if replaced or scenario == 'control':
        scheduled, = (t for t, label in events['device'] if label == OLD)
        valid &= (650 <= ms(stamp('deadline'), scheduled) < 660 and events['pending'][0][0] <= scheduled)
    else:
        valid &= all(not events[name] for name in ('deadline', 'callback', 'blocked'))
    if not replaced:
        valid &= not events['cancel'] and not events['released']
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
        valid &= (scheduled <= cancel and 0 < lead <= row['leadMS'] + 1 and values('blocked') == [OLD]
                  and 0 <= cancel_ack <= released and hit != '' and released <= hit <= verified
                  and old_input == old_effect == 0 and due <= stamp('callback') <= stamp('blocked')
                  and stamp('blocked') <= finished and cancel < events['pending'][-1][0]
                  and events['pending'][-1][0] >= stamp('released'))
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
    return [score(row) for row in rows]


if __name__ == '__main__':
    with open(sys.argv[1], encoding='utf8') as source:
        results = read(source)
    writer = csv.DictWriter(sys.stdout, fieldnames=results[0], lineterminator='\n')
    writer.writeheader()
    writer.writerows(results)
    sys.exit(0 if all(r['passed'] for r in results) else 1)
