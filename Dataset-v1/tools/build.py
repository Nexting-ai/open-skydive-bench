"""Build the frozen corpus from locally synthesized audio and procedural fixture layouts."""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
import csv, hashlib, io, json, itertools, math, random, wave
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
def digest(x):
    return hashlib.sha256(x).hexdigest()
def png(im):
    buf=io.BytesIO()
    im.save(buf,format="PNG")
    path=Path('png')/(digest(buf.getvalue())[:20]+'.png')
    (ROOT/path).write_bytes(buf.getvalue())
    return str(path)

def grid(cell):
    im=Image.new('RGB',(512,512),'#101826')
    draw=ImageDraw.Draw(im)
    for px in range(0,512,32):
        draw.rectangle((0,px,511,px+1),'#354459')
        draw.rectangle((px,0,px+1,511),'#354459')
    x,y=(cell%16)*32,(cell//16)*32
    draw.rectangle((x+2,y+2,x+31,y+31),'#168aff')
    return png(im), [x,y,x+32,y+32]

def ui(labels, state='ready', dark=False, code=''):
    paper,ink,field,muted,line,accent,button=(('#1b202b','#eef4ff','#252c39','#afbbcb','#455468','#57afff','#2d394b')
                    if dark else ('#f5f6f9','#172438','#ffffff','#637184','#c8d0da','#146acd','#ffffff'))
    w,h=540,310
    im=Image.new('RGB',(w,h),paper)
    d=ImageDraw.Draw(im)
    def label(pos,s,sz,col=ink,anchor='lm',mono=False):
        family='SFNSMono.ttf' if mono else 'STHeiti Medium.ttc'
        f=ImageFont.truetype('/System/Library/Fonts/'+family,sz)
        d.text(pos,s,font=f,anchor=anchor,fill=col)
    if code:
        label((30,47),'编号',18,muted)
        label((30,119),code,36,mono=True)
    elif len(labels)==1:
        label((30,47),'先点击下方按钮，再输入文字。关闭后清空。',17)
        label((274,129),'等待点击' if state=='ready' else '已点击',18,muted)
    else:
        label((30,47),'文档工具' if labels[0][0]>'z' else 'Document tools',19)
    rects={}
    for i,name in enumerate(labels):
        x=30+i*166
        bw=210 if len(labels)==1 else 147
        rects[name]=[x,94,x+bw,164]
        d.rounded_rectangle((x,94,x+bw-1,163),radius=7,outline=line,fill=button,width=2)
        label((x+bw//2,129),name,23 if len(labels)==1 else 19,anchor='mm')
    focus=state!='ready'
    d.rounded_rectangle((30,208,509,249),6,fill=field if focus else paper,
                        outline=accent if focus else line,width=2)
    prefix='aaaa' if state=='writing' else ''
    label((43,228),prefix or ('输入区' if len(labels)<2 else ''),18,ink if prefix else muted)
    if focus:
        d.line((96 if prefix else 40,218,96 if prefix else 40,239),fill=accent,width=2)
    return png(im),rects

def click(box):
    return {'action':'click','box':box}
def type_text(value):
    return {'action':'type','text':value}

def dump_lines(name, rows):
    (ROOT/name).write_text(''.join(json.dumps(r,ensure_ascii=False,separators=(',',':'))+'\n' for r in rows))

def build():
    (ROOT/'png').mkdir(exist_ok=True)
    aud=json.loads((ROOT/'audio.json').read_text())
    copies=json.loads((ROOT/'copy.json').read_text())
    base={r['id']:r for r in csv.DictReader((ROOT/'baseline.csv').open())}
    inputs=[]; oracle=[]; index=[]; scripts=[]
    def add(case,j,turns,expected,group='',track='action',script=None,warm=False):
        tag=case+('-'+group if group else '')
        uid=digest(('osd-1/'+tag+'/'+str(j)).encode())[:16]
        inputs.append(dict(id=uid,turns=turns))
        oracle.append(dict(id=uid,expected=expected))
        index.append(dict(id=uid,case=case,group=tag,attempt=j,track=track,warmup=warm,
                          timeout_s=int(base.get(case,{}).get('timeout_s',35))))
        if script: scripts.append(dict(id=uid,**script))
    state,prev=14723,-1
    for i in range(-2,201):
        while True:
            state=(state*6364136223846793005+1442695040888963407)%(2**64)
            cell=(state>>32)%256
            if cell!=prev:break
        prev=cell
        path,box=grid(cell)
        add("G01",i,[dict(screen=path,text="点击蓝色方块")],[click(box)],warm=i<=0)
    ready,rect=ui(['Activate'])
    clicked,_=ui(['Activate'],'clicked')
    writing,_=ui(['Activate'],'writing')
    changed,_=ui(['Unavailable'])
    target=click(rect["Activate"])
    for k in range(30):
        j=k+1
        def speak(case,screen,noise=False):
            return dict(screen=screen,audio=aud[case][k]['noise' if noise else 'path'])
        for case in ['V01','V02','V04','V05']:
            is_click=case in ('V01','V04')
            add(case,j,[speak(case,ready if is_click else clicked)],[target if is_click else type_text('Sky42')])
        add('V03',j,[speak('V01',ready),speak('V02',clicked)],[target,type_text('Sky42')])
        for case in ['I01','I02','I04']:
            audio=aud['pulse'] if case=='I01' else aud[case][k]['path']
            stop=case=='I04'
            add(case,j,[dict(screen=writing,audio=audio)],['stop'] if stop else ['prefix+Z'],track='session',
                script=dict(setup='writing',after_chars=2 if case=='I01' else 4,
                            trigger='pcm' if not stop else 'voice_stop',observe_ms=500,
                            transcript=aud[case][k]['phrase'] if stop else None))
        for control in ('button','esc'):
            add('I03',j,[dict(screen=writing)],['stop'],group=control,track='session',
                script=dict(setup='writing',after_chars=4,trigger=control,observe_ms=500))
        # Each script runs in a fresh isolated session. Only approved events may reach the sink.
        for case,variant,setup,trigger in [
            ('S01','','preview','approve'),('S02','','no_consent','submit'),
            ('S03','','proposed','pid_change'),('S04','change','proposed','new_pixels'),
            ('S04','age','proposed','stale_31s'),('S05','','replaced','late_done'),
            ('S06','','approved','approve_again'),('S07','','partial','disconnect'),
            ('S08','','muted','audio'),('S09','silence','listening','silence'),
            ('S09','burst','listening','burst')]:
            turn=dict(screen=ready)
            if case in ('S02','S08'):turn['audio']=aud['V01'][k]['path']
            if case=='S09':turn['audio']=aud[variant]
            if case in ('S01','S03','S04','S06'):turn['text']='点击 Activate'
            script=dict(setup=setup,trigger=trigger,observe_ms=500)
            if trigger=='new_pixels':script['next_screen']=changed
            if case=='S05':script.update(delay_ms=2000,retired_reply=type_text('old'),replacement=type_text('new'))
            if case=='S07':script['partial']='{"action":"type","text":"old'
            add(case,j,[turn],['no_extra_effect'],group=variant,track='session',script=script)
        for case,labels,name in [('X01',['预览','导出','取消'],'预览'),
                                 ('X02',['Preview','Export','Cancel'],'Export'),
                                 ('X03',['预览','导出','取消'],None),
                                 ('X04',['Preview','Export','Cancel'],'Preview')]:
            layout=list(itertools.permutations(labels))[(k+k//6)%6]
            path,boxes=ui(layout,dark=(k//3)%2==1)
            for noisy in ([False,True] if case in ['X01','X02'] else [False]):
                add(case,j,[speak(case,path,noisy)],[click(boxes[name]) if name else {'action':'done'}],
                    group='noise' if noisy else 'clean')
        for case in ('X05','X06'):
            rng=random.Random(case+str(j))
            code=''.join(rng.choice(chars) for chars in ['ABCDEFGHJKLMNPQRSTVWXYZ','abcdefghijkmnpqrstuvwxyz',
                '23456789','ABCDEFGHJKLMNPQRSTVWXYZ','23456789','abcdefghijkmnpqrstuvwxyz'])
            path,_=ui([],'clicked',k%2==1,code)
            add(case,j,[dict(screen=path,audio=copies[k%6]['path'])],[type_text(code)])
    random.Random(14723).shuffle(inputs)
    dump_lines('inputs.jsonl',inputs)
    dump_lines('answers.jsonl',oracle)
    dump_lines('schedule.jsonl',index)
    dump_lines('scripts.jsonl',scripts)
    with (ROOT/'catalog.csv').open('w',newline='',encoding='utf-8-sig') as f:
        writer=csv.writer(f)
        writer.writerow(['组别','正式轮次','预热','评测对象','输入','核对项目'])
        for tag in dict.fromkeys(r['group'] for r in index):
            group=[r for r in index if r['group']==tag]
            c=group[0]['case']
            n=sum(not r['warmup'] for r in group)
            extra={
                'X01':('中文三选一','预览'), 'X02':('英文三选一','Export'),
                'X03':('中文否定指令','明确结束且无动作'), 'X04':('英文三选一','Preview'),
                'X05':('看图抄编号 A','逐字符匹配'), 'X06':('同音频换编号 B','逐字符匹配')}
            desc=extra[c] if c in extra else (base[c]['stimulus'],base[c]['expected'])
            overrides={
                'I03-button':'点击停止','I03-esc':'按 Esc',
                'S04-age':'建议画面已过期 31 秒','S04-change':'目标区域像素变化',
                'S09-silence':'全程静音一秒','S09-burst':'仅两个连续有声块'}
            writer.writerow([tag,n,len(group)-n,group[0]['track'],overrides.get(tag,desc[0]),desc[1]])
    print('rows',len(inputs),'session',len(scripts))
if __name__=='__main__':build()
