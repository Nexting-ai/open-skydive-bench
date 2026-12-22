"""Resume one dedicated, idle strategy test conversation using an inert MCP server."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import uuid

HERE = Path(__file__).resolve().parent


def check_corrections(probe):
    # An old executable must not run the legacy experiment under a new label.
    marker = probe.parent / "corrections.sha256"
    if not marker.is_file():
        raise ValueError("Rebuild with VoiceCorrection and its production bridge")
    expected = [f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}"
                for path in (probe, probe.parent / "sources.sha256")]
    if marker.read_text().splitlines() != expected:
        raise ValueError("Correction probe or source manifest changed")


def run(probe, project, client, session, clips, frame, corrections=False, overlap=False):
    if project.is_symlink() or not project.is_dir() or not probe.is_file():
        raise ValueError("Expected an isolated test project and a compiled probe")
    if overlap and not corrections:
        raise ValueError("Overlap requires --corrections")
    if corrections and frame != 60:
        raise ValueError("Correction trials require 60 ms frames")
    if corrections:
        check_corrections(probe)
    folder = "strategy-60" if frame else "strategy"
    if corrections:
        folder = "strategy-combined" if overlap else "strategy-revision"
    output = project / folder
    output.mkdir(mode=0o700)
    bridge = HERE.parent / "virtual-board"
    if (probe.parent / "virtual-board").read_bytes() != bridge.read_bytes():
        raise ValueError("Rebuild with the current virtual board")
    shutil.copy2(bridge, output / "virtual-board")
    for flag in ("stream-turns", "no-tools"):
        (output / flag).touch()
    manifest = json.loads((clips / "clips.json").read_text())
    if set(manifest) != {"silence", "daily", "monthly", "revision", "pause100", "pause250", "pause400"}:
        raise ValueError("Missing test clips")
    for key, meta in manifest.items():
        src = clips / f"{key}.wav"
        if hashlib.sha256(src.read_bytes()).hexdigest() != meta["sha256"]:
            raise ValueError("Recording changed")
        shutil.copy2(src, output / src.name)
    with (output / "events").open("xb") as f:
        command = [probe, "--use-account", client, str(frame)]
        if corrections:
            command.append("--corrections")
        if overlap:
            command.append("--overlap")
        subprocess.run(command, cwd=project, input=(str(session) + "\n").encode(),
                       stdout=f, stderr=subprocess.STDOUT, timeout=185, check=True)
    if (output / "actions").exists():
        raise ValueError("Unexpected tool call")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("probe", type=Path)
    p.add_argument("project", type=Path)
    p.add_argument("client", choices=("claude", "codex"))
    p.add_argument("clips", type=Path)
    p.add_argument("--frame-ms", type=int, choices=(0, 60), required=True)
    p.add_argument("--corrections", action="store_true", help="Ask for reversible options and test natural corrections")
    p.add_argument("--overlap", action="store_true", help="Include real frame prefetch during dictation")
    p.add_argument("--session", type=uuid.UUID, required=True)
    p.add_argument("--use-account", action="store_true", required=True)
    a = p.parse_args()
    os.umask(0o077)
    run(a.probe.resolve(), a.project.absolute(), a.client, a.session, a.clips.resolve(), a.frame_ms, a.corrections, a.overlap)
