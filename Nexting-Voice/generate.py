"""Generate local-only speech stimuli on macOS in a new directory."""
import argparse
from pathlib import Path
import subprocess
import tempfile
import wave

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    dest = parser.parse_args().destination
    dest.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory() as tmp:
        for speaker in ("Meijia", "Tingting"):
            for rate in (155, 185, 215):
                for color, phrase in (("blue", "连续点击蓝色方块"), ("red", "点击红色方块")):
                    name = f"{speaker}{rate}-{color}"
                    src = Path(tmp, name + ".aiff")
                    wav = src.with_suffix(".wav")
                    subprocess.run(["say","-v",speaker,"-r",str(rate),"-o",src,phrase],check=True,timeout=30)
                    subprocess.run(["afconvert","-f","WAVE","-d","LEI16@24000","-c","1",src,wav],check=True,timeout=30)
                    with wave.open(str(wav)) as audio:
                        if audio.getparams()[:3] != (1,2,24000):
                            raise ValueError("unexpected audio format")
                        raw = audio.readframes(audio.getnframes())
                    if not raw:
                        raise ValueError("empty stimulus")
                    (dest / (name + ".pcm")).write_bytes(raw + bytes(-len(raw) % 960))
    print(dest.resolve())

if __name__ == "__main__":
    main()
