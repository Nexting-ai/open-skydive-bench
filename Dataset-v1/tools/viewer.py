from pathlib import Path
import json,csv
root=Path(__file__).resolve().parents[1]
def rows(k):
    return [json.loads(l) for l in (root/(k+'.jsonl')).read_text().splitlines()]
def index(k):
    return {r['id']:r for r in rows(k)}
x,y,s=index('inputs'),index('answers'),index('scripts')
audio=json.loads((root/'audio.json').read_text())
speech={}
for group in list(audio.values())+[json.loads((root/'copy.json').read_text())]:
    if isinstance(group,list):
        for m in group:
            for k in ['path','noise']:
                if k in m:speech[m[k]]=[m['phrase'],m['voice'],m['rate'],k=='noise']
vad=json.loads((root/'results/vad.json').read_text()) if (root/'results/vad.json').exists() else {}
data={}
for r in rows('schedule'):
    key=r['id']
    data.setdefault(r['group'],[]).append([x[key]['turns'],y[key]['expected'],r['attempt'],s.get(key,{}).get('trigger','')])
labels={a[0]:a[4:] for a in list(csv.reader((root/'catalog.csv').open(encoding='utf-8-sig')))[1:]}
html="""<!DOCTYPE html><html lang="zh-CN"><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>OpenSkydive · 测试集浏览</title>
<style>
*{box-sizing:border-box}body{background:#f2f4f6;color:#142532;margin:0;font:16px/1.6 system-ui}main{margin:auto;max-width:1060px;padding:4vw}
small,footer{color:#586871}header{font:600 13px monospace;letter-spacing:.08em;color:#146752}
h1{font-size:clamp(24px,3vw,36px);margin:10px 0 20px}
select,button{padding:10px 14px;border-radius:9px;border:1px solid #cbd3d8;color:inherit;background:white;font:inherit;cursor:pointer}select{flex:1;min-width:0;max-width:100%}nav{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
#cards{display:grid;grid-template-columns:1.65fr 1fr;gap:20px;margin-top:24px}section{background:white;border:1px solid #dfe4e9;padding:20px;border-radius:16px}
#frame{position:relative;margin:12px auto 0;max-width:540px}img{display:block;width:100%;border-radius:5px}#box{position:absolute;border:3px solid #03966d;box-shadow:0 0 0 3px #a1ffe980;pointer-events:none}
audio{width:100%;margin:14px 0 0}button#reveal{background:#105949;color:white;border:none;width:100%}#answer{background:#ecfaf3;padding:12px;border-radius:8px;overflow-wrap:anywhere}footer{margin-top:26px;font-size:14px}#idx{font-size:14px;min-width:72px;text-align:center}#step{margin-left:15px;font-size:14px}#desc{margin-top:12px}#meta{display:block}
@media(max-width:730px){#cards{grid-template-columns:1fr}select{flex-basis:100%}section{padding:15px}}
</style>
<main><header>OPENSKYDIVE / CORPUS 01</header><h1>测试集浏览</h1>
<nav><select id="group" aria-label="测试组"></select><button id="prev">上一题</button><span id="idx"></span><button id="next">下一题</button></nav>
<div id="cards"><section><small id="caption"></small><button id="step">切换步骤</button><div id="frame"><img id="pic" alt="当前测试画面"><div id="box" hidden></div></div></section>
<section><small>本轮输入</small><p id="desc"></p><audio id="player" controls preload="metadata"></audio><small id="meta"></small><p id="extra"></p><button id="reveal">查看预期结果</button><p id="answer" hidden></p></section></div>
<footer>1,070 个计分样本 · 3 次蓝块预热 · 30 个分组。合成语音仅在点播放后发声。此页供人工检查，包含答案；模型测试只喂当前步骤的画面和音频或指令。分段数来自本机声音检测器。所有操作都留在页面内。</footer>
</main>
<script>
const [data,names,clips,vad]=PAYLOAD;
const $=s=>document.getElementById(s),g=$('group');
for(const k of Object.keys(data))g.add(new Option(k+' · '+names[k][0],k));
let idx=0,part=0;
function update(){
 const list=data[g.value], [turns,y,n,trigger]=list[idx],t=turns[part],a=y[part];
 $('idx').textContent=(idx+1)+' / '+list.length;
 $('caption').textContent=(n<=0?'预热 '+(n+3):'第 '+n+' 题')+' · 步骤 '+(part+1)+' / '+turns.length;
 $('step').hidden=turns.length===1;
 $('answer').hidden=$('box').hidden=true;
 $('reveal').textContent='查看预期结果';
 const p=$('player');p.pause();p.removeAttribute('src');p.hidden=!t.audio;
 if(t.audio)p.src=t.audio;p.load();
 $('pic').src=t.screen;
 const c=clips[t.audio];
 $('desc').textContent=c?c[0]:t.text||names[g.value][0];
 $('meta').textContent=c?c[1]+' · '+c[2]+(c[3]?' · 含噪声':''):'';
 $('extra').textContent=(trigger?'触发项 '+trigger+'  ':'')+(t.audio?'检测到 '+vad[t.audio.split('/').pop()]+' 段声音':'');
 $('reveal').onclick=()=>{
    const show=$('answer').hidden;
    $('answer').hidden=!show;
    $('reveal').textContent=show?'隐藏结果':'查看预期结果';
    $('box').hidden=!(show&&a.box);
    let desc=names[g.value][1];
    if(a.box){
      const [l,t,r,b]=a.box,w=g.value=='G01'?512:540,h=g.value=='G01'?512:310;
      Object.assign($('box').style,{left:l/w*100+'%',top:t/h*100+'%',width:(r-l)/w*100+'%',height:(b-t)/h*100+'%'});
      desc='点击绿框内的目标';
    }
    $('answer').textContent=a.action=='type'?'精确输入 '+a.text:desc;
 };
}
function move(d){const len=data[g.value].length;idx=(idx+d+len)%len;part=0;update()}
g.onchange=()=>{idx=part=0;update()};
$('next').onclick=()=>move(1);$('prev').onclick=()=>move(-1);$('step').onclick=()=>{part=1-part;update()};
g.value='X02-clean';update()
</script></html>"""
(root/'index.html').write_text(html.replace('=PAYLOAD;', '='+json.dumps([data,labels,speech,vad],ensure_ascii=False,separators=(',',':')).replace('</','<\\/')+';'))
