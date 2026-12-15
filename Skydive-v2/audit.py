"""Recompute historical measurements only. No agent, microphone, or desktop access."""
from pathlib import Path
import csv, math, statistics as st
from collections import Counter
root = Path(__file__).resolve().parents[1]
def read(p):
    with (root / p).open(encoding='utf-8-sig') as f:
        return list(csv.DictReader(f))

def audit():
    for route in ('nexting-60s', 'cua-60s', 'mcp-partial'):
        rows = read('BlueGrid-Comparison/' + route + '.csv')
        def times(a,b):
            return [float(x[b])-float(x[a]) for x in rows if x[a] and x[b]]
        xs = times('submit_ms','hit_ms')
        assert all(abs(v-float(r['reaction_ms']))<0.01 and v>=0 for v,r in zip(xs,rows))
        segments = [times(a,b) for a,b in zip(('submit_ms','observed_ms','request_ms'),
                                               ('observed_ms','request_ms','hit_ms'))]
        pres = times('present_ms_if_available','hit_ms')
        print(route, 'hits', len(xs), 'under50',sum(t<50 for t in xs),
              'avg/p95', round(st.mean(xs),2), round(sorted(xs)[math.ceil(.95*len(xs))-1],2),
              'stages', [round(st.mean(s),2) for s in segments],
              'present timestamps',len(pres),'negative',sum(x<0 for x in pres))
    rows = read('Nexting-Voice/results.csv')
    assert len(rows)==6
    for r in rows:
        log=(root/'Nexting-Voice/events'/(r['sample']+'.log')).read_text().splitlines()
        assert log[-1]=='PASS'
        def t(k,i=0):
            return [float(line.split()[1])*1000 for line in log if line.startswith(k+' ')][i]
        for k,d in zip(('speech_end_to_blue_ms','speech_end_to_gate_ms','new_speech_to_cancel_ms','new_end_to_red_ms'),
                       [t('blue')-t('end'),t('gate')-t('end'),t('interrupt',1)-t('onset',1),t('red')-t('end',1)]):
            assert abs(float(r[k])-d)<0.01
    print('scripted speech n=',len(rows))
    for k in list(rows[0])[1:]:
        print(k,round(st.mean(float(r[k]) for r in rows),2))
    rows = read('BlueGrid-Comparison/model-actions.csv')
    print('model-only status (before deadline adjustment)',Counter((r['provider'],r['group'],r['status']) for r in rows))
if __name__=='__main__':
    audit()
