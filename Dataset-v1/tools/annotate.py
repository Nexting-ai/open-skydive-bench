"""Machine-readable timing landmarks, measured on distributed audio, not inferred from text."""
import csv, json, wave, hashlib
from pathlib import Path
import numpy as np

root=Path(__file__).resolve().parents[1]
counts=json.loads((root/'results/vad.json').read_text())
labels={}
audio=json.loads((root/'audio.json').read_text())
for clips in list(audio.values())+[json.loads((root/'copy.json').read_text())]:
    if isinstance(clips,list):
        for m in clips:
            for key in ['path','noise']:
                if key in m:
                    labels[m[key]]= [m['language'],m['voice'],m['rate'],'15dB' if key=='noise' else 'clean']
with (root/'audio-index.csv').open('w',encoding='utf-8-sig',newline='') as f:
    w=csv.writer(f)
    w.writerow(['path','language','voice','rate','variant','duration_ms','first_block_ms','last_block_ms','vad_segments','sha256'])
    for path in sorted((root/'wav').glob('*.wav')):
        rel=str(path.relative_to(root))
        with wave.open(str(path),'rb') as handle:
            a=np.frombuffer(handle.readframes(handle.getnframes()),'<i2').astype(np.int32).reshape(-1,480)
        loud=np.nonzero(np.max(abs(a),axis=1)>800)[0]
        w.writerow([rel,*labels.get(rel,['-','-','-','control']),len(a)*20,
            20*loud[0] if len(loud) else '',20*loud[-1] if len(loud) else '',counts[path.name],
            hashlib.sha256(path.read_bytes()).hexdigest()])
