"""Generate local-only speech stimuli on macOS in a new directory."""
import argparse
import hashlib
import json
import struct
from pathlib import Path
import subprocess
import tempfile
import wave

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--reference", action="store_true",
                        help="Trim at the last active sample and verify the published corpus")
    args = parser.parse_args()
    dest = args.destination
    manifest = json.loads(Path(__file__).with_name("manifest.json").read_text()) if args.reference else None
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
                    filename = name + ".pcm"
                    if manifest is not None:
                        # The archived PCM ends at the last active sample, not at
                        # the end of the containing 20 ms reporting block.
                        end = len(raw)
                        while end and abs(struct.unpack_from("<h", raw, end-2)[0]) <= 800:
                            end -= 2
                        raw = raw[:end]
                        if not raw or hashlib.sha256(raw).hexdigest() != manifest[filename]["sha256"]:
                            raise ValueError("Reference voice differs on this Mac: " + filename)
                    else:
                        raw += bytes(-len(raw) % 960)
                    (dest / filename).write_bytes(raw)
    print(dest.resolve())

if __name__ == "__main__":
    main()
