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


def run(probe, project, client, session, clips, frame):
    if project.is_symlink() or not project.is_dir() or not probe.is_file():
        raise ValueError("Expected an isolated test project and a compiled probe")
    output = project / ("strategy-60" if frame else "strategy")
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
        subprocess.run([probe, "--use-account", client, str(frame)], cwd=project, input=(str(session) + "\n").encode(),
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
    p.add_argument("--session", type=uuid.UUID, required=True)
    p.add_argument("--use-account", action="store_true", required=True)
    a = p.parse_args()
    os.umask(0o077)
    run(a.probe.resolve(), a.project.absolute(), a.client, a.session, a.clips.resolve(), a.frame_ms)
