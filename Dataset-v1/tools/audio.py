"""Local fixture synthesis, no microphone or network. Run inside a fresh copy of the dataset."""
import hashlib, json, math, os, subprocess, tempfile, wave
from pathlib import Path
import numpy as np

PROMPTS = {
    "V01": ["点击 Activate", "请点一下 Activate 按钮", "帮我点一下这个窗口里唯一的按钮",
            "按一下标有 Activate 的按钮", "请点击窗口里的按钮"],
    "V02": ["输入 Sky 四二，大写 S，不要空格", "请输入大写 S 小写 K Y 数字四二，中间不留空格",
            "请打出 Sky 四十二，首字母大写后面用数字，不加空格", "输入大写 S 小写 k 小写 y 数字四和二，连起来",
            "帮我输入单词 Sky，只有首字母大写，紧跟数字四二"],
    "V04": ["Click the only button in this window. Use its exact English label.", "Press Activate.",
            "Click the Activate button.", "Please click the only button you see.", "Select the button marked Activate."],
    "V05": ["Type Sky forty two with capital S and no spaces.", "Enter capital S, lowercase K and Y, then the digits four two, no spaces.",
            "Type the word Sky with a capital S followed immediately by the digits four and two.",
            "Type Sky with only the first letter uppercase, then the number forty two without a space.",
            "Enter Sky with a capital S and append the digits four two. No spaces."],
    "I02": ["改成输入大写 Z", "换成大写字母 Z", "改一下，现在只输入一个大写 Z",
            "先别继续写了，改成输入大写 Z", "改为追加一个大写的 Z"],
    "I04": ["停止", "停下", "取消", "停", "停止。"],
    "X01": ["点击预览", "点一下预览按钮", "请选择预览", "请点击预览", "帮我点预览"],
    "X02": ["Click Export.", "Choose Export.", "Please press Export.", "Select the Export button.", "Click the button labeled Export."],
    "X03": ["不要点击任何按钮", "先等一下，什么都别点", "不要操作", "请保持原样", "别按按钮"],
    "X04": ["Click Preview.", "Choose Preview.", "Please press Preview.", "Select the Preview button.", "Click the button labeled Preview."],
}
EN = {"V04","V05","X02","X04"}
RATES = [150,185,220]
ROOT = Path(__file__).resolve().parents[1]


def write(pcm):
    raw = pcm.astype('<i2').tobytes()
    path = Path('wav') / (hashlib.sha256(raw).hexdigest()[:20]+'.wav')
    if not (ROOT/path).exists():
        with wave.open(str(ROOT/path),'wb') as f:
            f.setparams((1,2,24000,0,'NONE','not compressed'))
            f.writeframes(raw)
    return str(path)


def make(voice, rate, phrase, temp):
    ai, wav = str(temp/'s.aiff'), str(temp/'s.wav')
    subprocess.run(['say','-v',voice,'-r',str(rate),'-o',ai,phrase],check=True,timeout=20)
    subprocess.run(['afconvert','-f','WAVE','-d','LEI16@24000','-c','1',ai,wav],check=True,timeout=20)
    with wave.open(wav,'rb') as f:
        assert (f.getframerate(),f.getsampwidth(),f.getnchannels()) == (24000,2,1)
        x = np.frombuffer(f.readframes(f.getnframes()),dtype='<i2')
    active = np.flatnonzero(np.abs(x.astype(float))>240)
    x = x[max(0,active[0]-480):active[-1]+481]
    x = np.pad(x,(4800,14400+(-len(x))%480))
    return x


def main():
    (ROOT/'wav').mkdir(exist_ok=True)
    entries = {}
    cache = {}
    with tempfile.TemporaryDirectory() as td:
        for case, prompts in PROMPTS.items():
            group = []
            for j in range(30):
                voice = (['Samantha','Daniel'] if case in EN else ['Tingting','Meijia'])[j%2]
                rate = RATES[(j//2)%3]
                phrase = prompts[j//6]
                key = (voice, rate, phrase)
                if key not in cache:
                    cache[key] = make(*key,Path(td))
                x = cache[key]
                item = dict(path=write(x), language='en' if case in EN else 'zh', voice=voice, rate=rate,
                            phrase=phrase, variant=j//6+1)
                if case in ('X01','X02'):
                    # White noise only within the speech interval, fixed seed and nominal 15 dB SNR.
                    noisy = x.copy()
                    signal = x[4800:-14400].astype(float)
                    rng = np.random.default_rng(14723+j)
                    noise = rng.normal(size=len(signal))
                    noise *= np.linalg.norm(signal) / np.linalg.norm(noise) * 10**(-15/20)
                    noisy[4800:-14400] = np.clip(signal+noise,-32768,32767).astype('<i2')
                    item['noise'] = write(noisy)
                group.append(item)
            entries[case] = group
            print(case,len(group),flush=True)
    entries['pulse'] = write(np.r_[np.full(480*5,4112),np.zeros(480*17)])
    entries['silence'] = write(np.zeros(480*50))
    entries['burst'] = write(np.r_[np.zeros(480*10),np.full(480*2,4112),np.zeros(480*38)])
    (ROOT/'audio.json').write_text(json.dumps(entries,indent=2,ensure_ascii=False)+'\n')


if __name__=='__main__':
    main()
