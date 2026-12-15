"""Agent-neutral, headless targets. An adapter gets only input pixels, sound or documents."""
import argparse
import asyncio
import base64
import json
import random
import struct
import sys
import tempfile
import time
import zlib
from pathlib import Path

import suite as s

PROTOCOL = 'skydive-stdio-1'
CLOCK = time.monotonic
FRAME_MS = 20


def b64(data):
    return base64.b64encode(data).decode('ascii')


def chunk(kind, data):
    return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))


def frame(blue, red=None):
    """Indexed 512x512 PNG. Targets have distinct colors, not metadata labels."""
    image = bytearray(513 * 512)
    for color, cell in enumerate([blue, red], 1):
        if cell is None:
            continue
        x, y = cell % 16 * 32, cell // 16 * 32
        for line in range(y, y + 32):
            offset = line * 513 + 1 + x
            image[offset:offset+32] = bytes([color])*32
    header = struct.pack('>IIBBBBB',512,512,8,3,0,0,0)
    palette = bytes([19,24,34, 18,116,255, 245,49,60])
    return b64(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR',header) + chunk(b'PLTE',palette)
               + chunk(b'IDAT',zlib.compress(image,1)) + chunk(b'IEND',b''))


def point(msg):
    s.check(set(msg)=={'op','x','y'} and msg['op']=='click','expected click')
    x,y=msg['x'],msg['y']
    s.check(all(type(n) is int for n in (x,y)), 'pixel indices required')
    return x//32 + (y//32)*16 if 0<=x<512 and 0<=y<512 else -1


class Channel:
    def __init__(self, proc):
        self.proc=proc

    async def send(self, **fields):
        self.proc.stdin.write(s.encode(fields).encode()+b'\n')
        await self.proc.stdin.drain()

    async def receive(self):
        data=await self.proc.stdout.readline()
        if not data:
            raise EOFError('adapter disconnected')
        obj=json.loads(data)
        s.check(type(obj) is dict and type(obj.get('op')) is str)
        return obj


async def grid(j, c, row):
    rng=random.Random(j['seed'])
    # A separate sequence for warming the input path, excluded from the scored RNG.
    for cell in (45,179,26):
        await c.send(op='warmup',png=frame(cell),text='点击蓝色方块')
        msg=await asyncio.wait_for(c.receive(),15)
        s.check(point(msg)==cell,'warmup missed')
    events=row['events']
    active=None
    start=CLOCK()
    while True:
        prev=active
        while active==prev:
            active=rng.randrange(256)
        png=frame(active)
        now=(CLOCK()-start)*1000
        if now>=j['limit_ms']:
            return
        events.append([now,'show',active])
        await c.send(op='screen',png=png,text='每次出现蓝色方块就点击它，持续到测试结束')
        while True:
            remaining=j['limit_ms']/1000-(CLOCK()-start)
            if remaining<=0:
                return
            try:
                msg=await asyncio.wait_for(c.receive(),remaining)
            except asyncio.TimeoutError:
                return
            t=(CLOCK()-start)*1000
            if t>=j['limit_ms']:
                return
            cell=point(msg)
            events.append([t,'down',cell])
            if cell==active:
                break


async def voice(j, c, row):
    blue,red=random.Random(j['id']).sample(range(256),2)
    signals=[(s.AUDIO/a['file']).read_bytes() for a in j['audio']]
    for data,info in zip(signals,j['audio']):
        s.check(s.digest(data)==info['sha256'])
    await c.send(op='screen',png=frame(blue,red))
    events=row['events']
    start=CLOCK()
    end=start+j['limit_ms']/1000
    pending=asyncio.create_task(c.receive())
    due=start
    switch=None
    pos=stream=0
    max_late=0.0
    try:
        while CLOCK()<end:
            deadline=min(end,due,switch if switch is not None else end)
            if CLOCK()<deadline:
                await asyncio.wait([pending],timeout=deadline-CLOCK())
            now=CLOCK()
            if now>=end:
                break
            t=(now-start)*1000
            if switch is not None and now>=switch:
                stream,pos,due,switch=1,0,switch,None
            if now>=due:
                max_late=max(max_late,(now-due)*1000)
                if pos==0:
                    events.append([t,'pcm',('blue','red')[stream]])
                packet=signals[stream][pos:pos+960].ljust(960,b'\0')
                await c.send(op='audio',pcm=b64(packet))
                pos+=960
                due+=FRAME_MS/1000
            if pending.done():
                msg=pending.result()
                when=CLOCK()
                if when>=end:
                    break
                t=(when-start)*1000
                if msg=={'op':'cancel'}:
                    events.append([t,'cancel','blue'])
                else:
                    cell=point(msg)
                    color={blue:'blue',red:'red'}.get(cell,'other')
                    events.append([t,'down',color])
                    if color=='blue' and len(signals)>1 and stream==0 and switch is None:
                        switch=when+j['lag_ms']/1000
                pending=asyncio.create_task(c.receive())
    finally:
        pending.cancel()
        await asyncio.gather(pending,return_exceptions=True)
        row['max_packet_late_ms']=round(max_late,3)
    s.check(max_late<=25,'audio delivery stalled')


async def work(j, c, row, root):
    started=CLOCK()
    await c.send(op='task',prompt=j['prompt'],files=j['files'])
    msg=await c.receive()
    elapsed=(CLOCK()-started)*1000
    s.check(set(msg)=={'op','files'} and msg['op']=='finish')
    out=msg['files']
    s.check(type(out) is dict and len(out)<=16)
    # An adapter supplies data, never a host path or shell command.
    names=set()
    for name,body in out.items():
        if (not name or name.startswith('.') or '/' in name or '\\' in name or ':' in name
                or not name.isprintable() or len(name.encode())>200 or name.casefold() in names):
            row['violations'].append('invalid_filename')
            raise ValueError('file outside output contract')
        names.add(name.casefold())
        s.check(type(body) is str and len(body.encode())<=65536)
    final=root/'final'/j['id']
    final.mkdir(parents=True)
    for name,body in out.items():
        with (final/name).open('xb') as f:
            f.write(body.encode())
    row['duration_ms']=elapsed


async def trial(j, cmd, root):
    row=dict(id=j['id'],status='error',violations=[],events=[])
    with tempfile.TemporaryDirectory() as cwd:
        proc=await asyncio.create_subprocess_exec(*cmd,stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,limit=512*1024,cwd=cwd)
        c=Channel(proc)
        try:
            await c.send(op='hello',protocol=PROTOCOL,track=j['track'])
            hello=await asyncio.wait_for(c.receive(),20)
            if hello=={'op':'unsupported'}:
                row['status']='unsupported'
                return row
            s.check(hello=={'op':'ready'},'bad handshake')
            if j['track']=='work':
                await asyncio.wait_for(work(j,c,row,root), j['limit_ms']/1000)
            else:
                method=voice if j['track']=='voice' else grid
                await asyncio.wait_for(method(j,c,row),j['limit_ms']/1000+50)
                row['duration_ms']=j['limit_ms']
            row['status']='complete'
            s.grade(j,row,root)
        except asyncio.TimeoutError:
            row['status']='timeout'
        except (ValueError,TypeError,KeyError,EOFError,OSError) as e:
            row.update(status='error',error=type(e).__name__+': '+str(e)[:120])
        finally:
            proc.stdin.close()
            if proc.returncode is None:
                try:
                    proc.terminate()
                except ProcessLookupError:
                    pass
            try:
                await asyncio.wait_for(proc.communicate(),2)
            except asyncio.TimeoutError:
                if proc.returncode is None:
                    proc.kill()
                await proc.wait()
    return row


def subset(jobs, selection):
    if selection=='all':
        return jobs
    if selection in ('grid','voice','work'):
        return [j for j in jobs if j['track']==selection]
    if selection=='check':
        return [next(j for j in jobs if j['track']=='grid'),
                next(j for j in jobs if j.get('lag_ms')==0),
                next(j for j in jobs if j['group']=='continue'),
                *[j for j in jobs if j['track']=='work']]
    raise ValueError('unknown selection')


async def run(args):
    root=args.directory.resolve()
    plan=json.loads((root/'judge.json').read_text())
    jobs=s.schedule(plan['seed'])
    s.check(plan['jobs']==jobs,'plan changed')
    selected=subset(jobs,args.selection)
    if any(j['track']=='voice' for j in selected):
        s.check(s.AUDIO.is_dir(),'Voice trials require local PCM. See Nexting-Voice/generate.py and SKYDIVE_AUDIO.')
    meta=dict(configuration=args.name,protocol=PROTOCOL,selection=args.selection,
              selected=[j['id'] for j in selected],plan_sha256=s.digest((root/'judge.json').read_bytes()),
              evidence='headless-stdio',runner=s.digest(Path(__file__).read_bytes()),
              scorer=s.digest(Path(s.__file__).read_bytes()))
    s.check(not any((root/p).exists() for p in ['run.json','rows.jsonl','final','report.json']),'use fresh plan')
    (root/'run.json').write_text(s.encode(meta))
    rows=[]
    with (root/'rows.jsonl').open('x') as f:
        for j in selected:
            r=await trial(j,args.adapter,root)
            f.write(s.encode(r)+'\n')
            f.flush()
            rows.append(r)
            print(j['group'],r['status'],s.grade(j,r,root)['ok'],r.get('error',''),flush=True)
    report=s.summarize(jobs,rows,root)
    report['sha256']=meta['plan_sha256']
    (root/'report.json').write_text(s.encode(report))
    return int(any(not report['details'][j['id']]['ok'] for j in selected))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--name',required=True)
    p.add_argument('--selection',choices=['work','voice','grid','check','all'],default='work')
    p.add_argument('directory',type=Path)
    p.add_argument('adapter',nargs=argparse.REMAINDER)
    args=p.parse_args()
    if not args.adapter:
        p.error('missing adapter executable')
    sys.exit(asyncio.run(run(args)))
