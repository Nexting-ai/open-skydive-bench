import asyncio
import base64
import csv
import http.server
import json
import struct
import sys
import tempfile
import threading
import unittest
import zlib
from pathlib import Path

import arena
import chat_adapter
import compare
import recheck
import suite as s


class ProtocolTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.jobs=s.schedule(317)
        cls.file=next(j for j in cls.jobs if j['group']=='revise')

    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.base=Path(d.name)

    def test_png(self):
        raw=base64.b64decode(arena.frame(0,255))
        self.assertEqual(raw[:8],b'\x89PNG\r\n\x1a\n')
        i=raw.index(b'IDAT')
        n,=struct.unpack('>I',raw[i-4:i])
        pix=zlib.decompress(raw[i+4:i+4+n])
        self.assertEqual((pix[1],pix[33],pix[-1]),(1,0,2))
        self.assertEqual(pix.count(1),1024)
        self.assertEqual(pix.count(2),1024)
        self.assertEqual(arena.point(dict(op='click',x=511,y=511)),255)
        self.assertEqual(arena.point(dict(op='click',x=-1,y=33)),-1)
        with self.assertRaises(ValueError):
            arena.point(dict(op='click',x=True,y=12))

    def call(self,code,j=None):
        return asyncio.run(arena.trial(j or self.file,[sys.executable,'-B','-c',code],self.base))

    def test_unknown_and_bad_client(self):
        self.assertEqual(self.call('print("oops")')['status'],'error')
        self.assertEqual(self.call('pass')['status'],'error')
        self.assertEqual(self.call('input();print(\'{"op":"unsupported"}\')')['status'],'unsupported')

    def test_stalled_client(self):
        row=self.call('import time;input();print(\'{"op":"ready"}\',flush=True);time.sleep(4)',
                      dict(self.file,limit_ms=50))
        self.assertEqual(row['status'],'timeout')

    def test_path_injection(self):
        row=self.call('''import json
input()
print('{"op":"ready"}',flush=True)
msg=json.loads(input())
assert set(msg)=={'op','files','prompt'}
print('{"op":"finish","files":{"../outside":"bad"}}')
''')
        self.assertEqual(row['violations'],['invalid_filename'])
        self.assertFalse((self.base/'final/outside').exists())

    def test_explicit_chat_endpoint(self):
        with self.assertRaises(ValueError):
            chat_adapter.connect('http://example.com/chat/completions')
        with self.assertRaises(ValueError):
            chat_adapter.connect('https://name:token@example.com/v1/chat/completions')
        payloads=[]
        class Mock(http.server.BaseHTTPRequestHandler):
            def log_message(self,*a):
                pass

            def do_POST(self):
                payloads.append(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({'choices':[{'message':{'content':'{"result.txt":"缺少签字单"}'}}]}).encode())
        with http.server.HTTPServer(('127.0.0.1',0),Mock) as server:
            server.timeout=3
            worker=threading.Thread(target=server.handle_request)
            worker.start()
            j=next(j for j in self.jobs if j['group']=='missing')
            cmd=[sys.executable,'-B',str(s.HERE/'chat_adapter.py'),'--model','test','--endpoint',
                 'http://127.0.0.1:%d/v1/chat/completions'%server.server_port]
            row=asyncio.run(arena.trial(j,cmd,self.base))
            worker.join()
        self.assertTrue(s.grade(j,row,self.base)['ok'])
        self.assertEqual(json.loads(payloads[0]['messages'][1]['content']),dict(task=j['prompt'],documents=j['files']))

    def test_selection(self):
        self.assertEqual(len(arena.subset(self.jobs,'check')),27)
        self.assertEqual(len(arena.subset(self.jobs,'voice')),36)
        self.assertEqual(len(arena.subset(self.jobs,'grid')),5)

    def test_pair_integrity(self):
        runs=[self.base/'A',self.base/'B']
        for r in runs:
            r.mkdir()
            plan=s.encode(dict(seed=317,jobs=self.jobs))
            (r/'judge.json').write_text(plan)
            ids=[j['id'] for j in self.jobs if j['track']=='grid']
            meta=dict(configuration=r.name,selection='grid',protocol=arena.PROTOCOL,runner='same',
                      selected=ids,evidence='headless-stdio',plan_sha256=s.digest(plan.encode()),
                      scorer=s.digest(Path(s.__file__).read_bytes()))
            (r/'run.json').write_text(s.encode(meta))
            (r/'rows.jsonl').write_text('\n'.join(s.encode(dict(id=k,status='error',violations=[])) for k in ids))
        d=compare.compare(*runs)
        self.assertEqual(d['tracks']['grid']['outcomes']['neither'],5)
        self.assertFalse(d['tracks']['grid']['B_minus_A'])
        (runs[1]/'rows.jsonl').write_text('')
        with self.assertRaises(ValueError):
            compare.compare(*runs)

    def test_archive(self):
        with (s.HERE.parent/'BlueGrid-Comparison/model-actions.csv').open() as f:
            rows=list(csv.DictReader(f))
        result=recheck.replay(rows)
        self.assertEqual(result['G01']['cloud']['status']['ok'],23)
        self.assertEqual(result['V01']['local']['success_ms'],{'n':0})
        with self.assertRaises(ValueError):
            recheck.replay(rows[:-1])
        with self.assertRaises(ValueError):
            recheck.replay(rows+[rows[-1]])
