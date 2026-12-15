"""Offline fixtures. Only child processes created by this run are queried."""
import contextlib
import json
import os
from pathlib import Path
import re
import select
import subprocess
import sys
import time

SERVER, PROBE = sys.argv[1:]
OUT = Path(os.environ["BENCH_OUT"])
TOOLS = {"opensky_" + k for k in ("status", "start", "observe", "act", "stop", "demo", "listen")}
FIXTURES = [
    ("codex", "Codex"), ("codex", "Codex"), ("claude-code", "Claude Code"),
    ("gemini-cli", "Gemini CLI"), ("cursor-agent", "Cursor Agent"),
    ("opencode", "OpenCode"), ("StudioAgent", "StudioAgent")
]


class Client:
    def __init__(self):
        self.p = subprocess.Popen([SERVER, "--mcp"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
        self.seq = 0

    def close(self):
        self.p.stdin.close()
        try:
            self.p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.p.terminate()
            self.p.wait(timeout=3)
            raise
        finally:
            self.p.stdout.close()
        if self.p.returncode:
            raise RuntimeError("MCP child failed to shut down")

    def call(self, method, params, notify=False):
        obj = dict(jsonrpc="2.0", method=method, params=params)
        if not notify:
            self.seq += 1
            obj["id"] = self.seq
        self.p.stdin.write(json.dumps(obj).encode() + b"\n")
        if notify:
            return
        if not select.select([self.p.stdout], [], [], 10)[0]:
            raise TimeoutError(method)
        msg = json.loads(self.p.stdout.readline())
        if msg.get("id") != self.seq or msg.get("jsonrpc") != "2.0" or "result" not in msg:
            raise ValueError(method)
        return msg["result"]

    def tool(self, name, **args):
        return self.call("tools/call", dict(name="opensky_" + name, arguments=args))

    def status(self):
        result = self.tool("status")
        assert not result.get("isError")
        blocks = result["content"]
        assert all(b["type"] == "text" for b in blocks) and blocks[0]["text"] == "idle"
        ids = re.findall(r"#[0-9A-Fa-f]{8}\b", " ".join(b["text"] for b in blocks))
        assert len(ids) == 1
        return ids[0]

    def handshake(self, name):
        init = self.call("initialize", dict(protocolVersion="2025-11-25", capabilities={},
                                            clientInfo=dict(name=name, version="fixture")))
        assert "tools" in init["capabilities"]
        self.call("notifications/initialized", {}, notify=True)
        tools = self.call("tools/list", {})["tools"]
        assert TOOLS == {item["name"] for item in tools} and len(tools) == len(TOOLS)
        code = self.status()
        for bad in (self.tool("observe"), self.tool("act", action="click", frame_id="stale", x=.5, y=.5),
                    self.tool("start", mode="control", task="")):
            assert bad["isError"] and all(b["type"] == "text" for b in bad["content"])
        assert self.tool("stop")["content"][0]["text"] == "stopped"
        assert self.status() == code
        return code


def run():
    if not __debug__:
        raise RuntimeError("Enable checks when running the suite")
    rows = []
    with contextlib.ExitStack() as stack:
        clients = []
        for n, (label, expected) in enumerate(FIXTURES):
            t = time.monotonic()
            client = Client()
            stack.callback(client.close)
            clients.append(client)
            code = client.handshake(label)
            rows.append(dict(pid=client.p.pid, expected=expected, code=code))
            print("PASS", f"mcp-{n}", expected, round((time.monotonic()-t)*1000), "ms", flush=True)
        assert len(set(r["code"] for r in rows)) == len(rows)
        assert "Sky42" in clients[0].tool("demo")["content"][0]["text"]
        assert clients[0].status() == rows[0]["code"] and clients[1].status() == rows[1]["code"]
        print("PASS offline-demo", flush=True)
        subprocess.run([PROBE, "--bar"], input=json.dumps(rows).encode(), timeout=25, check=True)
    with contextlib.closing(Client()) as retry:
        assert retry.handshake("codex") not in {r["code"] for r in rows}
    print("PASS fresh-connection-after-restart")
    (OUT / "agents.json").write_text(json.dumps(dict(clients=[r["expected"] for r in rows],
        tools=sorted(TOOLS), unique_connections=len(rows), result="pass", source="simulated MCP clients"),indent=2))


if __name__ == "__main__":
    run()
