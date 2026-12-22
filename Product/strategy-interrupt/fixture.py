"""Synthetic 24 kHz recordings and exact silence gaps. No audio output."""
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import wave


def generate(root):
    root.mkdir(mode=0o700)
    samples = {"silence": bytes(48000), **{f"pause{n}": bytes(n * 48) for n in (100, 250, 400)}}
    for key, phrase in [("daily", "勾选日报。"), ("monthly", "勾选月报。"), ("revision", "不对，改成月报。")]:
        path = root / key
        subprocess.run(["say", "-v", "Tingting", "-r", "178", "-o", path.with_suffix(".aiff"), phrase], check=True)
        subprocess.run(["afconvert", path.with_suffix(".aiff"), path.with_suffix(".full.wav"),
                        "-f", "WAVE", "-d", "LEI16@24000", "-c", "1"], check=True)
        with wave.open(str(path.with_suffix(".full.wav"))) as f:
            if f.getparams()[:3] != (1, 2, 24000):
                raise ValueError("Bad audio format")
            raw = f.readframes(f.getnframes())
        indices = [i for i, (v,) in enumerate(struct.iter_unpack("<h", raw)) if abs(v) > 800]
        samples[key] = raw[2 * min(indices):2 * (max(indices) + 1)]
    hashes = {}
    for key, raw in samples.items():
        path = root / f"{key}.wav"
        with wave.open(str(path), "wb") as f:
            f.setparams((1, 2, 24000, 0, "NONE", ""))
            f.writeframes(raw)
        hashes[key] = {"sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "samples": len(raw) // 2}
    (root / "clips.json").write_text(json.dumps(hashes, indent=2) + "\n")


if __name__ == "__main__":
    generate(Path(sys.argv[1]))
