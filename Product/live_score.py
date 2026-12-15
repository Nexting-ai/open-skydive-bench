"""Score only events from the real-agent runner. All event clocks use Mac uptime."""
from collections import defaultdict
import argparse
import csv
import json
from pathlib import Path
import sys

from live_cases import CASES, HERE

CLIENTS = ('codex','claude','cursor-agent','opencode','gemini')
MANIFEST = json.loads((HERE.parent/'Nexting-Voice/manifest.json').read_text())
FIELDS = ('client','case','status','connect_ms','start_tool_ms','first_action_ms','blue_ms','voice_gate_ms','cancel_request_ms','cancel_observed_ms',
          'red_ms','extra_blue','misses','rejected','blue_text_ms','red_text_ms','active_at_revision')


def score(client, case, events, actions, local=False):
    values = defaultdict(list)
    for line in (events+'\n'+actions).splitlines():
        fields = line.split()
        if len(fields) == 2 and fields[0] in {
                'connect','start','ready','opensky_start','opensky_act','posted','stable','activity','revision','cancel','ack','activeAtRevision',
                'idleAtRevision','blue','red','miss','rejected','done'}:
            values[fields[0]].append(float(fields[1]))
    def first(key):
        return next(iter(values[key]), None)
    def delta(end, begin):
        if end is None or begin is None:
            return None
        if not 0 <= end-begin < 180:
            raise ValueError(f'Inconsistent timestamp for {client} {case}')
        return round((end-begin)*1000, 2)
    start, rev = first('start'), first('revision')
    blue, red = first('blue'), first('red')
    status = 'not_run'
    row = {'client':client,'case':case}
    if events:
        row['connect_ms'] = delta(first('ready'),first('connect'))
        status = 'no_connection' if not first('ready') else 'no_speech'
    if start is not None:
        status = 'no_blue'
        blue_end = start + MANIFEST[case+'-blue.pcm']['end_ms']/1000
        row.update(start_tool_ms=delta(first('opensky_start'),blue_end),
                   first_action_ms=None if local else delta(first('opensky_act'), blue_end),
                   blue_ms=delta(blue,blue_end),blue_text_ms=delta(first('stable'),blue_end),
                   misses=len(values['miss']), rejected=len(values['rejected']))
    if rev is not None:
        if blue is None or blue > rev:
            raise ValueError('no verified first hit')
        active = bool(values['activeAtRevision'])
        red_end = rev + MANIFEST[case+'-red.pcm']['end_ms']/1000
        gate = next((v for v in values['activity'] if v >= rev), None)
        revised = next((v for v in values['stable'] if v >= rev), None)
        extras = sum(v >= rev for v in values['blue'])
        row.update(voice_gate_ms=delta(gate,rev), active_at_revision=None if local else int(active),
                   cancel_request_ms=delta(first('cancel'),rev),cancel_observed_ms=delta(first('ack'),rev),
                   extra_blue=extras,red_text_ms=delta(revised,red_end))
        status = 'no_red'
        if red is not None and red >= red_end:
            row['red_ms'] = delta(red,red_end)
            status = 'incomplete'
            if (first('done') and first('done') >= red and len(values['stable']) == 2
                    and len(values['red']) == len(values['blue']) == 1
                    and first('ready') is not None and first('ready') <= start
                    and first('stable') <= blue and revised is not None and revised <= red
                    and gate and gate <= revised and not row['misses'] and not row['rejected']):
                if local:
                    if 'PASS' in events.splitlines() and gate and gate <= revised and not actions:
                        status = 'pass'
                elif (active and first('cancel') and first('ack') and first('cancel') <= first('ack') <= red
                      and len(values['opensky_act']) == 2 and first('opensky_act') <= blue):
                    status = 'pass'
                else:
                    status = 'no_active_cancel'
        if extras:
            status = 'extra_blue'
        if row['misses'] or row['rejected']:
            status = 'wrong_action'
    row['status'] = status
    return row


def rows(root, local=False):
    for client in CLIENTS:
        for case in CASES:
            folder = root/client/(('local-' if local else '') + case)
            def read(name):
                path = folder/name
                return path.read_text() if path.exists() else ''
            yield score(client,case,read('events'),read('actions'),local)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('--local', action='store_true')
    args = parser.parse_args()
    writer = csv.DictWriter(sys.stdout,fieldnames=FIELDS,lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows(args.root, args.local))
