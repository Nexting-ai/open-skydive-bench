"""Check the archived single-card protocol without importing the model or its runner."""

import json
import re
import struct
import wave
from hashlib import sha256
from math import isfinite
from statistics import median

MODES = ("text", "native", "stream")
ROUNDS = (1, 2, 3)
MODEL = "Qwen/Qwen2.5-Omni-7B"
REVISION = "ae9e1690543ffd5c0221dc27f79834d0294cba00"
MEDIA = {"frame", "voice", "draft", "final"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def load(path):
    return json.loads(path.read_bytes())


def verify_archive(root, *, audio_only=False):
    """Cover inputs only. The output tables are regenerated separately."""
    if audio_only:
        manifest = root / "SHA256SUMS.audio"
        digest = "35804a95a2e067515be5c5ec9c2102f52970b810226d1bda463849c866328dad"
    else:
        manifest = root / "SHA256SUMS"
        digest = "b9a6044998910e276666c1cbc0874e400c0f2bf4049b167f8e2c091fb10bfff9"
    require(
        sha256(manifest.read_bytes()).hexdigest() == digest, "input manifest changed"
    )
    for line in manifest.read_text(encoding="utf-8").splitlines():
        digest, name = line.split("  ")
        require(
            sha256((root / name).read_bytes()).hexdigest() == digest,
            f"changed evidence in {name}",
        )
    expected = {f"{run}-{mode}.json" for run in ROUNDS for mode in MODES}
    expected.update({"load.json", "progress.json", "guard-replay.json"})
    observed = {p.name for p in (root / "results").glob("*.json")}
    if audio_only:
        # A checkout also contains unrelated regression traces. Never score them.
        excluded = {f"{run}-text.json" for run in ROUNDS} | {"guard-replay.json"}
        expected -= excluded
        observed -= excluded
    require(
        observed == expected,
        "unexpected or missing result files",
    )
    meta = load(root / "results/load.json")
    require((meta["model"], meta["revision"]) == (MODEL, REVISION), "wrong checkpoint")
    require(
        meta["loads"] == 1
        and meta["parameters"] == 8_931_813_888
        and meta["dtype"] == "torch.bfloat16"
        and meta["gpu"] == "NVIDIA H200",
        "wrong execution environment",
    )
    require(
        len(meta["probe"]) == 4 and all(p["same_top1"] for p in meta["probe"]),
        "missing or failed model prefix check",
    )
    require(
        load(root / "results/progress.json")["phase"] == "complete", "incomplete run"
    )


def check_wave(path, digest, mask, gaps):
    require(
        sha256(path.read_bytes()).hexdigest() == digest, f"changed input {path.name}"
    )
    with wave.open(str(path), "rb") as src:
        require(
            (src.getframerate(), src.getnchannels(), src.getsampwidth())
            == (16000, 1, 2),
            "expected 16 kHz mono PCM16",
        )
        require(src.getnframes() == 320 * len(mask), "incomplete recording")
        for flag in mask:
            samples = struct.unpack("<320h", src.readframes(320))
            require(
                int(flag) == (max(map(abs, samples)) / 32768 > 0.004),
                "recording disagrees with packet activity",
            )
        for sample in gaps:
            src.setpos(sample)
            require(src.readframes(12800) == bytes(25600), "missing 800 ms of silence")


def fixtures(folder, wav_dir=None):
    cases = load(folder / "private.json")["cases"]
    clips = load(folder / "public.json")
    masks = load(folder / "activity.json")
    digests = load(folder / "sha256.json")
    require(
        len(clips) == 8 and set(cases) == set(masks) == {c["id"] for c in clips},
        "changed clip inventory",
    )
    for name, digest in digests.items():
        if not name.endswith(".wav"):
            require(
                sha256((folder / name).read_bytes()).hexdigest() == digest,
                f"changed stimulus {name}",
            )
    for clip in clips:
        case, mask = cases[clip["id"]], masks[clip["id"]]
        require(
            len(case["frames"]) == len(clip["frames"])
            and len(mask) == 50 * len(case["frames"])
            and set(mask) <= set("01"),
            "invalid clip length or activity",
        )
        gaps = []
        if case["group"] == "series":
            for left, right in zip(case["events"], case["events"][1:]):
                require(right["start"] - left["end"] == 12800, "changed speech timing")
                gaps.append(left["end"])
        if wav_dir is not None:
            check_wave(wav_dir / clip["wav"], digests[clip["wav"]], mask, gaps)
    return cases, masks


def expected_inputs(case, mask, mode):
    """These fixed clips have no within-utterance quiet packets.

    Packet numbers here refer to the END of a packet. A frame at t=1 s is
    ingested between the last packet of the first second and the next one.
    """
    schedule = []
    for i, frame in enumerate(case["frames"]):
        if i == 0 or case["frames"][i - 1] != frame:
            schedule.append((i * 16000, "frame", None))
    for speech in re.finditer("1+", mask):
        start, end = speech.span()
        schedule.append(((start + 1) * 320, "voice", None))
        used = (end + 1 - start) * 320
        if mode == "stream":
            for packet in range(start + 8, end + 1, 8):
                schedule.append((packet * 320, "draft", (packet - start) * 320))
            schedule.append(((end + 1) * 320, "draft", used))
        schedule.append(((end + 6) * 320, "final", None if mode == "text" else used))
    return sorted(schedule, key=lambda row: (row[0], row[1] == "frame"))


def clock(events):
    last = 0
    for event in events:
        ms = event["ms"]
        require(
            type(ms) in (float, int) and isfinite(ms) and ms >= last,
            "invalid or decreasing clock",
        )
        if "sample" in event:
            require(ms + 0.002 >= event["sample"] / 16, "future media read")
        last = ms


def check_track(track, case, mask, mode, counts, durations):
    events = track["events"]
    clock(events)
    require(track["packets"] == len(mask), "incomplete clip")
    require(
        events[-1]["kind"] == "end" and events[-1]["ms"] >= len(mask) * 20,
        "missing end or early termination",
    )
    observed = [
        (e["sample"], e["kind"], e.get("samples_used"))
        for e in events
        if e["kind"] in MEDIA
    ]
    require(observed == expected_inputs(case, mask, mode), "unexpected media schedule")

    counts["media_ms"] += len(mask) * 20
    epoch = segment = scene = committed_scene = 0
    causes, started, predicted, receipts, frames = {}, {}, {}, {}, {}
    final = None
    pressed = ""
    for event in events[:-1]:
        kind = event["kind"]
        revision = (event["epoch"], event["segment"], event["scene"])
        if kind in MEDIA:
            scene += int(kind == "frame")
            segment += int(kind == "voice")
            reuse = kind == "final" and mode == "stream"
            epoch += int(not reuse)
            require(revision == (epoch, segment, scene), "incorrect input revision")
            final = revision if kind == "final" else None
            if kind == "frame":
                frames[scene] = revision
            if kind in ("draft", "final"):
                require(
                    (
                        isinstance(event["text"], str)
                        if mode == "text"
                        else event["text"] is None
                    ),
                    "unexpected input type",
                )
                if kind == "draft":
                    active = mask[event["sample"] // 320 - 1] == "1"
                    cause = "periodic" if active else "first_quiet"
                else:
                    cause = "final_only"
                    counts["finals"] += 1
                    counts["quiet_reused"] += int(reuse)
                if reuse:
                    require(
                        causes[revision][0] == "first_quiet",
                        "different candidate reused",
                    )
                else:
                    causes[revision] = (cause, event["samples_used"])
        elif kind == "frame_committed":
            committed_scene += 1
            require(frames.get(committed_scene) == revision, "wrong frame commit")
        elif kind == "model_start":
            require(
                revision in causes
                and revision not in started
                and revision == (epoch, segment, committed_scene),
                "unbound decision start",
            )
            started[revision] = event["ms"]
        elif kind == "prediction":
            require(
                revision in started and revision not in predicted, "unbound prediction"
            )
            cause, samples = causes[revision]
            expected = 0 if samples is None else ((samples + 159) // 160 + 1) // 4
            require(event["audio_tokens"] == expected, "invalid audio token count")
            predicted[revision] = event
            durations[cause] += event["ms"] - started[revision]
            counts[cause] += 1
            counts["decisions"] += 1
        elif kind == "cancelled":
            require(
                revision in predicted and revision[0] < epoch, "invalid cancellation"
            )
        elif kind == "apply":
            require(
                revision == final and revision in predicted,
                "stale or unconfirmed action",
            )
            candidate = predicted[revision]
            require(
                candidate["raw"] == event["key"]
                and candidate["terminator"] == "<|im_end|>"
                and event["key"] in tuple("0123456789"),
                "unverified action",
            )
            require(
                event["action"] == len(pressed) + 1, "duplicate or skipped action ID"
            )
            pressed += event["key"]
            receipts[event["action"]] = ("readback", revision, pressed)
            final = None
        elif kind in ("readback", "receipt_committed"):
            action = event["action"]
            require(
                action in receipts and receipts[action][:2] == (kind, revision),
                "unmatched action receipt",
            )
            if kind == "readback":
                require(
                    event["keys"] == receipts[action][2],
                    "readback differs from applied keys",
                )
                receipts[action] = ("receipt_committed", revision, event["keys"])
            else:
                del receipts[action]
        else:
            raise ValueError(f"unexpected event {kind}")
    require(not receipts, "missing receipt")
    require(committed_scene == scene, "uncommitted frame")
    require(causes.keys() == predicted.keys(), "incomplete decision trace")


def check_run(trace, run, mode, cases, masks, counts, durations):
    require(
        (trace["run"], trace["mode"], trace["model"], trace["policy"])
        == (run, mode, MODEL, "closed-120ms"),
        "unexpected run, model or protection policy",
    )
    tracks = {t["id"]: t for t in trace["tracks"]}
    require(
        len(tracks) == len(trace["tracks"]) and tracks.keys() == cases.keys(),
        "missing or duplicated clip",
    )
    for label, track in tracks.items():
        check_track(track, cases[label], masks[label], mode, counts, durations)
    return tracks


def verify_guard(replay, cases, original_keys):
    """Check the separate CPU negative control against recorded streaming actions."""
    expected = {
        (run, label)
        for label, case in cases.items()
        for run in ROUNDS
        if run == 1 or case["group"] == "revise"
    }
    times = []
    for row in replay["rows"]:
        key = (row["run"], row["id"])
        require(key in expected, "unexpected or duplicate guard replay")
        expected.remove(key)
        case = cases[row["id"]]
        require(row["group"] == case["group"], "wrong guard replay group")
        source = original_keys[key]
        events = row["events"]
        clock(events)
        actions = [e["key"] for e in events if e["kind"] == "apply"]
        require(
            source == row["unprotected"] and actions == row["protected"],
            "guard mismatch",
        )
        if case["group"] == "revise":
            cue = case["events"][-1]
            onset = cue["start"] / 16
            require(
                [e["kind"] for e in events] == ["apply", "host_stop"]
                and events[0]["ms"] < onset <= events[1]["ms"]
                and source == ["7", "7"]
                and actions == ["7"],
                "unsafe stop replay",
            )
            elapsed = round(events[1]["ms"] - onset, 3)
            require(row["stop_ms"] == elapsed, "wrong guard timing")
            times.append(elapsed)
        else:
            require(
                actions == source
                and len(events) == len(actions)
                and row["stop_ms"] is None,
                "guard changed an unrelated action",
            )
    require(not expected, "missing guard replay")
    return median(times)
