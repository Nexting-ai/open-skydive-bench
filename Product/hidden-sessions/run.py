"""Resume only the sessions made by seed.py, with a fresh process and no working MCP tools."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import uuid

HERE = Path(__file__).resolve().parent


def run(probe, root):
    rows = [json.loads((root/f'{i}.private').read_text()) for i in range(2)]
    client = rows[0]['client']
    if client not in ('claude', 'codex') or client != rows[1]['client']:
        raise ValueError('Expected one client pair')
    ids = [str(uuid.UUID(row['session'])) for row in rows]
    if ids[0] == ids[1]:
        raise ValueError('Duplicate test session')
    bridge = HERE.parent/'virtual-board'
    if (probe.parent/'virtual-board').read_bytes() != bridge.read_bytes():
        raise ValueError('Rebuild with the current virtual board')
    for lane in range(2):
        project = root/str(lane)
        if project.is_symlink() or not project.is_dir():
            raise ValueError('Missing private project')
        board = project/'inert'
        board.mkdir(mode=0o700)
        shutil.copy2(bridge, board/'virtual-board')
        for flag in ('stream-turns', 'no-tools'):
            (board/flag).touch()
    # No key, rule, alias, target or answer is sent here.
    with (root/'events.log').open('xb') as output:
        subprocess.run([probe, '--use-account', client], cwd=root, input=json.dumps(ids).encode()+b'\n',
                       stdout=output, stderr=subprocess.STDOUT, timeout=405, check=True)
    if any((root/str(i)/'inert/actions').exists() for i in range(2)):
        raise ValueError('Unexpected tool call')
    prefix = 'hidden '
    events = [json.loads(line[len(prefix):]) for line in (root/'events.log').read_text().splitlines()
              if line.startswith(prefix)]
    with (root/'results.json').open('x') as output:
        json.dump(dict(client=client, events=events, rules=[row['rule'] for row in rows]), output,
                  ensure_ascii=False, indent=2)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('probe', type=Path)
    p.add_argument('root', type=Path)
    p.add_argument('--use-account', action='store_true', required=True)
    args = p.parse_args()
    os.umask(0o077)
    run(args.probe.resolve(), args.root.resolve())
