"""Judge a four-turn disconnected control using the emitted input and readback."""
import math

if __package__:
    from .warm_turns import TARGETS
else:
    from warm_turns import TARGETS


def score(events: str, frame_ms: int, paced: bool) -> list[dict]:
    """Only a complete local trace can score. The caller retains failed attempts."""
    if frame_ms not in (0, 60, 250):
        raise ValueError("Invalid frame delay")
    lines = iter(line.split() for line in events.splitlines() if line.strip())
    current = next(lines, [])
    previous = 0.0

    def take(tag):
        nonlocal current
        if not current or current[0] != tag:
            raise ValueError(f"Expected {tag}, got {current[:1]}")
        fields = current[1:]
        current = next(lines, [])
        return fields

    def clock(value):
        nonlocal previous
        tick = float(value)
        if not math.isfinite(tick) or tick < previous:
            raise ValueError("Invalid offline timestamp")
        previous = tick
        return tick

    def stamp(tag):
        value, = take(tag)
        return clock(value)

    def optional(tag):
        return stamp(tag) if current[:1] == [tag] else None

    start = stamp("offline")
    stamp("end0")
    rows = []
    state = ["0"] * 6
    for turn, (title, expected) in enumerate(TARGETS, 1):
        candidate = optional(f"candidate{turn}")
        end = stamp(f"end{turn}")
        if paced and turn in (2, 3):
            if stamp(f"advance{turn}") - end > 0.020:
                raise ValueError("Not a paced replay")
        if candidate is None:
            candidate = optional(f"candidate{turn}")
        stable = stamp(f"stable{turn}")
        number, *words = take("transcript")
        if number != str(turn) or "".join(words).rstrip("。.!！") != "勾选" + title:
            raise ValueError(f"Wrong transcript for turn {turn}")
        stamp(f"local{turn}")
        opening = stamp(f"opening{turn}")
        if optional(f"prescan{turn}") is not None and candidate is None:
            raise ValueError("Missing precursor to prescan")
        frame = stamp(f"frame{turn}")
        grant = stamp(f"granted{turn}")
        tick, x, y = take("issued")
        hit = clock(tick)
        if not (48 <= float(x)*512 < 80 and 48 <= float(y)*512 - expected*72 < 80):
            raise ValueError(f"Wrong issued coordinates for turn {turn}")
        state[expected] = "1"
        if take("state") != [str(turn), "".join(state)]:
            raise ValueError(f"Incorrect device state after turn {turn}")
        verified = stamp(f"localVerified{turn}")
        done = stamp(f"done{turn}")
        # Same minimums and one microsecond clock tolerance as warm_turns.score.
        if (frame - opening < frame_ms / 1000 - 1e-6 or hit - grant < 0.030 - 1e-6
                or verified - hit < 0.017 - 1e-6 or done - end >= 55 or hit - start >= 45):
            raise ValueError(f"Invalid device timing or expired index on turn {turn}")
        rows.append(dict(turn=turn, target=title, route="local",
                         audio_end_to_transcript_ms=round((stable-end)*1000, 2),
                         audio_end_to_hit_ms=round((hit-end)*1000, 2),
                         input_end_to_completion_ms=round((done-end)*1000, 2)))
    stamp("offlineComplete")
    if current:
        raise ValueError("Unexpected event after offline replay")
    return rows
