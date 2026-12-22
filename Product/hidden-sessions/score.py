"""Strict scoring of paired plan replies. This is not a click or acoustic latency metric."""
import argparse
import json
import math
from pathlib import Path

from seed import CODES


def require(value, why):
    if not value:
        raise ValueError(why)


def score(data):
    require(data['client'] in ('codex', 'claude'), 'unknown client')
    rules = data['rules']
    require(len(rules) == 2 and all(len(r) == 8 and all(type(i) is int for i in r)
                                  and sorted(r) == list(range(1, 9)) for r in rules), 'invalid private map')
    require(rules[1] == [9-i for i in rules[0]], 'need opposite histories')
    events = data['events']
    require(all(math.isfinite(e['at']) and e['at'] >= 0 for e in events)
            and all(a['at'] < b['at'] for a, b in zip(events, events[1:])), 'bad clock')
    pending = list(events)

    def consume(name, number=None, lane=None):
        require(pending and pending[0]['event'] == name, f'missing or out-of-order {name}')
        e = pending.pop(0)
        if number is not None:
            require(e.get('turn') == number, 'wrong round')
        if lane is not None:
            require(e.get('lane') == lane, 'wrong lane')
        return e

    start = consume('connect')['at']
    ready = consume('ready')['at']
    seen = set()
    rows = []
    for number in range(1, 5):
        board = consume('board', number)
        word, revision, labels = board['word'], board['revision'], board['labels']
        if number == 1:
            require(not labels and not word and not revision, 'warm-up leak')
        else:
            require(len(labels) == len(set(labels)) == 8 and
                    all(type(n) is int and 1000 <= n <= 9999 for n in labels), 'invalid board')
            require((number == 4) == bool(revision), 'missing or premature correction')
            for code in ([word, revision] if revision else [word]):
                require(code in CODES and code not in seen, 'duplicate alias or stale question')
                seen.add(code)
        requests = [consume('submit', number, i) for i in range(2)]
        require(all(board['at'] < r['start'] <= r['at'] for r in requests), 'invalid request time')
        if revision:
            changes = [consume('correction', lane=i) for i in range(2)]
            require(all(c['inFlight'] is True for c in changes), 'correction after idle')
            updates = [consume('update', number, i) for i in range(2)]
            for i, update in enumerate(updates):
                require(changes[i]['at'] < update['start'] <= update['at'], 'invalid correction time')
                require(changes[i]['at']-requests[i]['start'] >= .245 and
                        update['start']-changes[i]['at'] >= .295, 'early correction')
            requests = updates
        answers = [consume('answer', number) for _ in range(2)]
        require({a['lane'] for a in answers} == {0, 1}, 'duplicate answer')
        for a in sorted(answers, key=lambda a: a['lane']):
            i = a['lane']
            require(a['updates'] == int(bool(revision)) and a['completed'] == number,
                    'not a single in-flight update')
            answer = a['value']
            if number == 1:
                require(answer in ('READY', '<failover>READY</failover>'), 'not warmed')
                continue
            slot = rules[i][CODES.index(revision or word)] - 1
            target = str(labels[slot])
            # Simulate executing one plan on a fresh opaque board. Extra words and unknown
            # IDs never change its state. An exact answer is required on both lanes.
            selected = [n for n in labels if str(n) == answer]
            correct = selected == [int(target)]
            rows.append(dict(turn=number, lane=i, expected=target, actual=answer, correct=correct,
                             followed_old=bool(revision) and answer == str(labels[rules[i][CODES.index(word)]-1]),
                             plan_ms=round(1000*(a['at']-requests[i]['start']), 2)))
    consume('finished')
    require(not pending, 'extra events')
    return dict(client=data['client'], connect_ms=round((ready-start)*1000, 2),
                correct=sum(row['correct'] for row in rows), total=len(rows),
                paired_turns=sum(rows[i]['correct'] and rows[i+1]['correct'] for i in range(0, len(rows), 2)),
                plans=rows)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('result', type=Path)
    report = score(json.loads(p.parse_args().result.read_text()))
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if report['paired_turns'] == 3 else 1)
