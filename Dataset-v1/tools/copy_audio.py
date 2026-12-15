import tempfile,json
from pathlib import Path
from audio import ROOT,make,write,RATES

def main():
    entries=[]
    with tempfile.TemporaryDirectory() as td:
        for j in range(6):
            voice=['Tingting','Meijia'][j%2]
            rate=RATES[j//2]
            phrase="请把画面上的编号原样输入，区分大小写"
            x=make(voice,rate,phrase,Path(td))
            entries.append(dict(path=write(x),language='zh',voice=voice,rate=rate,phrase=phrase,variant=1))
    (ROOT/'copy.json').write_text(json.dumps(entries,indent=2,ensure_ascii=False)+'\n')

if __name__=='__main__':
    main()
