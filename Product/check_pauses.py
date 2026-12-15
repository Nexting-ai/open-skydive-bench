"""Check for a premature hit before a spoken correction. No desktop input."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import wave


def wav(root, name, data):
    path = root/(name+'.wav')
    with wave.open(str(path),'wb') as f:
        f.setparams((1,2,24000,0,'NONE',''))
        f.writeframes(data)
    return path


def run(probe, root, blue, correction, gap):
    mixed = blue + bytes(48*gap) + correction + bytes(48000)
    silence = wav(root, 'silence', bytes(48000))
    # Feed the correction in the SAME clip. Never wait for a click to trigger it.
    cmd = [probe, '--simulate-session', 'codex', silence, wav(root, 'mixed', mixed), silence]
    try:
        log = subprocess.run(cmd, capture_output=True, text=True, timeout=9).stdout
    except subprocess.TimeoutExpired as error:
        # The two-hit harness can wait for a missing click. Lack of a
        # complete trace must not count as a successful safety check.
        log = (error.stdout or b'').decode()
    events = {}
    for line in log.splitlines():
        key, _, data = line.partition(' ')
        if key in {'start', 'blue', 'stable', 'red', 'miss'}:
            events.setdefault(key, []).append(float(data))
    if not events.get('start') or not events.get('stable'):
        return 'inconclusive', ''
    if events.get('blue'):
        offset = (events['blue'][0]-events['start'][0])*1000 - len(blue)/48 - gap
        return ('early_blue' if offset < 0 else 'late_blue'), round(offset, 2)
    if events.get('miss'):
        return 'miss', ''
    return 'no_blue_observed', ''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stock', type=Path)
    parser.add_argument('fast', type=Path)
    parser.add_argument('samples', type=Path)
    args = parser.parse_args()
    manifest = json.loads((Path(__file__).resolve().parents[1]/'Nexting-Voice/manifest.json').read_text())
    writer = csv.writer(sys.stdout,lineterminator='\n')
    writer.writerow(['voice','gap_ms','endpoint_ms','result','blue_relative_to_correction_ms'])
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for voice in ('Tingting185','Meijia185'):
            clips = []
            for color in ('blue','red'):
                key = voice+'-'+color+'.pcm'
                pcm = (args.samples/key).read_bytes()
                if hashlib.sha256(pcm).hexdigest() != manifest[key]['sha256']:
                    raise ValueError(key)
                clips.append(pcm)
            for gap in (100,220,300):
                for threshold, probe in [(340,args.stock),(120,args.fast)]:
                    writer.writerow([voice,gap,threshold,*run(probe.resolve(),root,*clips,gap)])
                    sys.stdout.flush()


if __name__ == '__main__':
    main()
