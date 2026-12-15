"""Judge actual PolicyBoard inputs, independently of the voice parser."""
from collections import Counter
import csv
import math
from pathlib import Path
import sys

from fixtures import CASES, TRIALS


BOARDS = {
    "news": ("000100", ("体育新闻", "每日新闻", "电影推荐", "天气预报", "财经新闻", "科技新闻")),
    "reports": ("001000", ("日报", "周报", "年报", "月报", "内部报告", "自动扣费")),
    "checked": ("111100", ("日报", "周报", "年报", "月报", "内部报告", "自动扣费")),
}
EVENTS = {"begin", "onset", "began", "partial", "earlier", "final", "stop",
          "issued", "verified", "failed", "unmatched", "end"}


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def events(log):
    lines = iter(log.splitlines())
    for trial, key in TRIALS:
        check(next(lines, None) == "prepare " + trial, "Missing or reordered trial " + trial)
        setup = 3 if CASES[key].board == "checked" else 0
        batch = []
        for line in lines:
            fields = line.split(maxsplit=2)
            name, stamp = fields[:2]
            stamp = float(stamp)
            check(name in EVENTS and math.isfinite(stamp) and stamp > 0, "Invalid event " + line)
            if setup:
                check(name == "issued", "Invalid board setup")
                setup -= 1
                continue
            check((not batch) == (name == "begin"), "Missing or repeated start")
            check(not batch or stamp >= batch[-1][1], "Nonmonotonic event " + line)
            batch.append((name, stamp, fields[2] if len(fields) > 2 else ""))
            if name == "end":
                break
        check(batch and batch[-1][0] == "end", "Incomplete trial " + trial)
        yield trial, key, batch
    check(next(lines, None) is None, "Trailing data")


def split_command(text):
    value = text.translate(str.maketrans("", "", "，。,.！! "))
    for verb in ("取消勾选", "勾选"):
        if value.startswith(verb):
            return verb, value[len(verb):]
    return "", value


def score(trial, key, batch):
    case = CASES[key]
    initial, labels = BOARDS[case.board]
    check(batch[0][2] == initial, "Wrong starting board " + trial)
    words = [text for event, _, text in batch if event == "final"]
    verbs = [split_command(w) for w in words]
    expected = [split_command(w) for w in case.finals]
    onsets = [time for event, time, _ in batch if event == "onset"]
    stops = sum(event == "stop" for event, _, _ in batch)
    errors = sum(event in {"failed", "unmatched"} for event, _, _ in batch)
    grouped = (len(words) == len(expected) and stops == int(not expected)
               and not any(event == "earlier" for event, _, _ in batch))
    verb = [v for v, _ in verbs] == [v for v, _ in expected]
    target = [t for _, t in verbs] == [t for _, t in expected]

    state = list(initial)
    hits, times = [], []
    finals = verified = 0
    ordered = True
    seen = 0
    for event, time, text in batch:
        if event == "onset":
            seen += 1
        elif event == "final":
            finals += 1
            ordered &= finals == verified + 1 and seen >= 1
            if key == "c10":
                ordered &= seen == 2
            if key == "pair":
                ordered &= seen == finals
        elif event == "stop":
            ordered &= seen >= 1
        elif event == "issued":
            x, y = map(float, text.split())
            check(math.isfinite(x) and math.isfinite(y), "Invalid point")
            row = round((y * 512 - 64) / 72)
            check(0 <= row < 6 and abs(x * 512 - 64) < 16 and abs(y * 512 - 64 - row * 72) < 16,
                  "Point outside checkbox")
            shift = 0 if case.board == "news" else 2 * len(hits)
            index = (row - shift) % len(labels)
            state[index] = "0" if state[index] == "1" else "1"
            hits.append(labels[index])
            times.append(time)
            ordered &= finals == verified + 1
        elif event == "verified":
            verified += 1
            ordered &= finals == verified and len(hits) == (len(case.hits) if verified == len(expected) else verified)
    check("".join(state) == batch[-1][2], "Inputs do not match device state " + trial)
    stale = [time for hit, time in zip(hits, times) if key == "c10" and hit == "日报"]
    if key in {"c10", "pair"}:
        ordered &= len(onsets) == 2 and bool(times) and times[-1] >= onsets[1]
    else:
        ordered &= bool(onsets)
    valid = sum((Counter(hits) & Counter(case.hits)).values())
    passed = (grouped and verb and target and ordered and tuple(hits) == case.hits
              and verified == len(expected) and not errors)
    return dict(trial=trial, transcript="|".join(words), onsets=len(onsets), stops=stops,
                grouped=int(grouped), verb=int(verb) if expected else "", target=int(target) if expected else "",
                hits="|".join(hits), valid_hits=valid, expected_hits=len(case.hits), stale_hits=len(stale),
                stale_after_second=sum(t >= onsets[1] for t in stale) if len(onsets) >= 2 and key == "c10" else "",
                verified=verified, errors=errors, ordered=int(ordered), passed=int(passed))


if __name__ == "__main__":
    rows = [score(*record) for record in events(Path(sys.argv[1]).read_text())]
    writer = csv.DictWriter(sys.stdout, fieldnames=rows[0].keys(), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    good = sum(r["passed"] for r in rows)
    print(f"{good}/{len(rows)} trials passed", file=sys.stderr)
    sys.exit(int(good != len(rows)))
