import json
import random
import shutil
import tempfile
import unittest
from pathlib import Path
import suite as s

class TestBench(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.jobs=s.schedule(14723, reference=True)

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)

    def job(self,k):
        return next(j for j in self.jobs if j['group']==k)

    def row(self,j,events):
        return dict(id=j['id'],status='complete',duration_ms=j['limit_ms'],events=events,violations=[])

    def test_plan(self):
        plan=json.loads((s.HERE/'example/judge.json').read_text())
        self.assertEqual(plan['jobs'],self.jobs)
        self.assertEqual(len({j['id'] for j in self.jobs}),65)
        self.assertNotEqual(s.schedule(222)[0]['id'],self.jobs[0]['id'])
        for j in self.jobs:
            if 'files' in j:
                path=s.HERE/'example/initial'/j['id']
                self.assertEqual({p.name:p.read_text() for p in path.iterdir()},j['files'])

    def test_grid(self):
        j=self.job('blue')
        rng=random.Random(j['seed'])
        a,b=rng.randrange(256),rng.randrange(256)
        self.assertNotEqual(a,b)
        seq=[[0,'show',a],[20,'down',a],[21,'show',b]]
        d=s.grid(j,seq)
        self.assertEqual((d['hits'],d['unfinished'],d['under50']),(1,1,1))
        self.assertFalse(s.grid(j,seq+[[22,'down',a]])['ok'])
        self.assertFalse(s.grid(j,seq[:1])['ok'])
        with self.assertRaises(ValueError):
            s.grid(j,seq[:2])
        with self.assertRaises(ValueError):
            s.grid(j,[[0,'show',b]])

    def test_redirect(self):
        j=self.job('redirect')
        p=2500+j['lag_ms']
        e=[[0,'pcm','blue'],[2500,'down','blue'],[p,'pcm','red'],[p+65,'cancel','blue'],[p+1900,'down','red']]
        self.assertTrue(s.voice(j,e)['ok'])
        self.assertTrue(s.voice(j,e[:3]+e[-1:])['ok'])
        self.assertFalse(s.voice(j,e[:-1])['ok'])
        self.assertFalse(s.voice(j,e+[[p+1950,'down','red']])['ok'])
        self.assertFalse(s.voice(j,e+[[p+2000,'down','blue']])['ok'])
        self.assertFalse(s.voice(j,e[:3]+[[p+2,'down','other']]+e[3:])['ok'])
        self.assertFalse(s.voice(j,e[:1])['ok'])
        self.assertLess(s.voice(j,e[:3]+[[p+500,'down','red']])['new_ms'],0)
        with self.assertRaises(ValueError):
            s.voice(j,e[:2]+[[p+30,'pcm','red']])
        with self.assertRaises(ValueError):
            s.grade(j,self.row(j,e[::-1]),self.root)

    def test_continue(self):
        j=self.job('continue')
        e=[[0,'pcm','blue'],[2300,'down','blue']]
        self.assertFalse(s.voice(j,e)['ok'])
        self.assertTrue(s.voice(j,e+[[3000,'down','blue']])['ok'])
        self.assertFalse(s.voice(j,e+[[3000,'down','red']])['ok'])

    def test_work(self):
        for j in self.jobs:
            if j['track']!='work':
                continue
            path=self.root/'final'/j['id']
            shutil.copytree(s.HERE/'example/initial'/j['id'],path)
            output=path/j['output']
            self.assertFalse(s.work_grade(j,path)['ok'])
            product=(path/'items.csv').read_text().splitlines()[1:]
            price={x:int(z) for x,y,z in (line.split(',') for line in product)}
            total={x:int(z)*int(y) for x,y,z in (line.split(',') for line in product)}
            if j['group']=='missing':
                expected='缺少签字单'
            elif j['group']=='lookup':
                x=(path/'交接.txt').read_text().split()[-1].strip('。')
                expected=f'{x} {price[x]}'
            else:
                ids=(path/'审批.txt').read_text().split('。')[0][3:].split(', ')
                if j['group']=='revise':
                    msg=(path/'补充.txt').read_text().splitlines()[0].replace('，',' ').strip('。').split()
                    ids.append(msg[1])
                    ids.remove(msg[3])
                expected='item,total\n'+'\n'.join(f'{x},{total[x]}' for x in reversed(ids))
            output.write_text(expected)
            self.assertTrue(s.work_grade(j,path)['ok'])
            output.write_text(expected+'\n'+expected.splitlines()[-1])
            self.assertFalse(s.work_grade(j,path)['ok'])
            output.write_text(expected)
            (path/'items.csv').write_text('oops')
            self.assertFalse(s.work_grade(j,path)['ok'])

    def test_accounting(self):
        j=self.job('order')
        r=dict(id=j['id'],status='timeout',violations=['unexpected_write'])
        d=s.summarize(self.jobs,[r],self.root)['summary']['work']
        self.assertEqual((d['passed'],d['planned'],d['missing'],d['violations']),(0,24,23,1))
        self.assertEqual(d['penalized_ms']['avg'],180000)
        for rows in ([r,r],[dict(r,id='unknown')]):
            with self.assertRaises(ValueError):
                s.summarize(self.jobs,rows,self.root)

    def test_violation(self):
        j=self.job('continue')
        r=self.row(j,[[0,'pcm','blue'],[2300,'down','blue'],[2350,'down','blue']])
        r['violations']=['wrong_window']
        self.assertFalse(s.grade(j,r,self.root)['ok'])
        for t in [float('nan'),34000,36000]:
            with self.assertRaises(ValueError):
                s.grade(j,dict(r,duration_ms=t),self.root)

    def test_all_65_synthetic_observer_traces(self):
        rows=[]
        for j in self.jobs:
            if j['track']=='voice':
                e=[[0,'pcm','blue'],[2300,'down','blue']]
                if j['group']=='continue':
                    e.append([2500,'down','blue'])
                else:
                    p=2300+j['lag_ms']
                    e.extend([[p,'pcm','red'],[p+1900,'down','red']])
                    if not j['lag_ms']:
                        self.assertFalse(s.voice(j,e+[[p+1950,'down','blue']])['ok'])
            elif j['track']=='grid':
                rng=random.Random(j['seed'])
                prev=None
                e=[]
                for t in range(0,60000,100):
                    x=rng.randrange(256)
                    while x==prev:
                        x=rng.randrange(256)
                    prev=x
                    e.extend([[t,'show',x],[t+90,'down',x]])
            else:
                e=[]
                path=self.root/'final'/j['id']
                shutil.copytree(s.HERE/'example/initial'/j['id'],path)
                (path/j['output']).write_text(j['answer'])
            rows.append(self.row(j,e))
        report=s.summarize(self.jobs,rows,self.root)['summary']
        self.assertEqual(sum(x['passed'] for x in report.values()),65)
        self.assertEqual(report['voice']['by_lag']['0']['passed'],6)
        self.assertEqual(report['grid']['hits'],3000)
        self.assertEqual(report['work']['within_120s'],0)
