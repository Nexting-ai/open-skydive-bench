"""Generate local synthetic speech. Never play it through the speakers."""
from dataclasses import dataclass
from pathlib import Path
import subprocess
import wave


@dataclass(frozen=True)
class Case:
    text: str
    board: str
    finals: tuple
    hits: tuple


def uncheck(ms):
    pause = f"[[slnc {ms}]]" if ms else ""
    return Case(f"取消{pause}勾选周报。", "checked", ("取消勾选周报",), ("周报",))


CASES = {
    "c1": Case("勾选每日新闻。", "news", ("勾选每日新闻",), ("每日新闻",)),
    "c2": Case("取消勾选天气预报。", "news", ("取消勾选天气预报",), ("天气预报",)),
    "c3": uncheck(0),
    "c4": Case("取消勾选日报和月报。", "checked", ("取消勾选日报和月报",), ("日报", "月报")),
    "c5": uncheck(120), "c6": uncheck(240), "c7": uncheck(350), "c8": uncheck(500),
    "c9": Case("停止。", "reports", (), ()),
    "c10": Case("勾选日报，[[slnc 400]]不对，改成月报。", "reports", ("勾选日报不对改成月报",), ("月报",)),
    "daily": Case("勾选日报。", "reports", ("勾选日报",), ("日报",)),
    "monthly": Case("勾选月报。", "reports", ("勾选月报",), ("月报",)),
    "pair": Case("勾选日报，[[slnc 1000]]勾选月报。", "reports", ("勾选日报", "勾选月报"), ("日报", "月报")),
    "negative": Case("取消勾选年报。", "reports", ("取消勾选年报",), ("年报",)),
    "cancel": Case("取消。", "reports", (), ()),
    "stop": Case("停。", "reports", (), ()),
    "long": Case("取消[[slnc 700]]勾选日报。", "checked", ("取消勾选日报",), ("日报",)),
}
TRIALS = [(f"{key}-{i}", key) for key in CASES for i in range(1, 5 if key == "c10" else 2)]


if __name__ == "__main__":
    voices = subprocess.check_output(["say", "-v", "?"], text=True)
    if not any(line.startswith("Tingting ") for line in voices.splitlines()):
        raise SystemExit("Tingting voice is unavailable.")
    Path("clips").mkdir()
    with wave.open("clips/silence.wav", "wb") as silence:
        silence.setparams((1, 2, 24000, 24000, "NONE", ""))
        silence.writeframes(bytes(48000))
    for name, case in CASES.items():
        base = "clips/" + name
        subprocess.run(["say", "-v", "Tingting", "-r", "178", "-o", base + ".aiff", case.text], check=True)
        subprocess.run(["afconvert", base + ".aiff", base + ".wav", "-f", "WAVE",
                        "-d", "LEI16@24000", "-c", "1"], check=True)
    Path("trials.tsv").write_text("".join(f"{trial}\t{key}\t{CASES[key].board}\n" for trial, key in TRIALS))
