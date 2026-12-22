import json
from pathlib import Path
import unittest

from score import score
from seed import CODES, instruction, secret_rules


def event_fixture():
    data = {'client': 'codex', 'rules': [list(range(1, 9)), list(range(8, 0, -1))], 'events': []}

    def emit(name, **fields):
        data['events'].append(dict(event=name, at=1+len(data['events']), **fields))

    emit('connect')
    emit('ready')
    for t in range(1, 5):
        labels = [1000*t+k for k in range(8)] if t > 1 else []
        emit('board', turn=t, labels=labels, word=CODES[t-2] if t > 1 else '', revision=CODES[3] if t == 4 else '')
        for i in range(2):
            emit('submit', turn=t, lane=i, start=len(data['events'])+.99)
        if t == 4:
            for i in range(2):
                emit('correction', lane=i, inFlight=True)
            for i in range(2):
                emit('update', turn=t, lane=i, start=len(data['events'])+.99)
        for i in (1, 0):
            pos = {2: 0, 3: 1, 4: 3}.get(t)
            value = 'READY' if t == 1 else str(labels[7-pos if i else pos])
            emit('answer', turn=t, lane=i, completed=t, updates=int(t == 4), value=value)
    emit('finished')
    return data


class HiddenTests(unittest.TestCase):
    def test_recorded_experiment(self):
        folder = Path(__file__).with_name('results')
        for client in ('codex', 'claude'):
            data = json.loads((folder / f'{client}.json').read_text())
            self.assertEqual(data['client'], client)
            report = score(data)
            self.assertEqual(report['paired_turns'], 3)
            self.assertEqual(report['correct'], 6)
            data['rules'].reverse()
            self.assertEqual(score(data)['correct'], 0)
            data['rules'].reverse()
            for turn in range(2, 5):
                a, b = [e for e in data['events'] if e['event'] == 'answer' and e['turn'] == turn]
                a['value'] = b['value']
            self.assertEqual(score(data)['paired_turns'], 0)

    def test_opposite_private_rules(self):
        a, b = secret_rules()
        self.assertEqual(sorted(a), list(range(1, 9)))
        self.assertEqual(b, [9-i for i in a])
        for code, i in zip(CODES, a):
            self.assertIn(code + f'是第{i}位', instruction(a))

    def test_correct(self):
        report = score(event_fixture())
        self.assertEqual(report['correct'], 6)
        self.assertEqual(report['paired_turns'], 3)
        self.assertEqual(report['plans'][-1]['plan_ms'], 1010)

    def test_shared_frontend_without_session_cannot_pass(self):
        data = event_fixture()
        for t in range(2, 5):
            a, b = [e for e in data['events'] if e['event'] == 'answer' and e['turn'] == t]
            b['value'] = a['value']
        report = score(data)
        self.assertEqual(report['correct'], 3)
        self.assertEqual(report['paired_turns'], 0)

    def test_wrong_context_and_unverified_answer(self):
        data = event_fixture()
        data['rules'].reverse()
        self.assertEqual(score(data)['correct'], 0)
        data = event_fixture()
        data['events'][-2]['value'] = '4002'
        data['events'][-3]['value'] = '<failover>4004</failover>'
        report = score(data)
        self.assertEqual(report['correct'], 4)
        self.assertTrue(report['plans'][-2]['followed_old'])
        self.assertFalse(report['plans'][-1]['correct'])

    def test_invalid_data_rejected(self):
        for field, value in [('updates', 0), ('completed', 5), ('at', float('nan')), ('lane', 1)]:
            data = event_fixture()
            data['events'][-2][field] = value
            with self.assertRaises(ValueError):
                score(data)
        for event in ('submit', 'answer', 'finished', 'board', 'ready', 'update', 'correction'):
            data = event_fixture()
            ev = next(e for e in data['events'] if e['event'] == event)
            data['events'].remove(ev)
            with self.assertRaises(ValueError):
                score(data)

    def test_disconnected_old_or_invalid_rule(self):
        data = event_fixture()
        event = next(e for e in data['events'] if e['event'] == 'correction')
        event['inFlight'] = False
        with self.assertRaises(ValueError):
            score(data)
        data = event_fixture()
        data['rules'][0] = data['rules'][1].copy()
        with self.assertRaises(ValueError):
            score(data)


if __name__ == '__main__':
    unittest.main()
