"""Create exactly two otherwise empty, independent histories. Never use a user's existing chat."""
import argparse
import json
import os
from pathlib import Path
import secrets
import subprocess
import uuid

CODES = ('青藤', '红叶', '白云', '松树', '海风', '金鱼', '银杏', '山峰')


def secret_rules():
    first = secrets.SystemRandom().sample(range(1, 9), 8)
    return first, [9 - i for i in first]


def instruction(rule):
    pairs = '、'.join(f'{word}是第{n}位' for word, n in zip(CODES, rule))
    return (f'这是独立的 OpenSkydive 文字测试。仅在当前聊天里保留这张私有码表。{pairs}。'
            '之后会给出按位置从 1 到 8 排列的新清单，请用这张码表查找所问代号对应的当次编号。'
            '遇到改口请遵从最新代号。不要调用工具，不要写入文件、偏好或共享记忆。现在只回复 READY。')


def seed(client, project, rule):
    project.mkdir(mode=0o700)
    message = instruction(rule)
    if client == 'claude':
        session = str(uuid.uuid4())
        cmd = ['/bin/zsh', '-ilc', 'claude "$@"', 'OpenSkydiveSeed', '-p', '--session-id', session,
               '--output-format', 'json', '--effort', 'low', '--strict-mcp-config',
               '--mcp-config', '{"mcpServers":{}}', '--tools', '', '--disable-slash-commands',
               '--setting-sources', '', '--permission-mode', 'default', '--max-turns', '1']
    else:
        cmd = ['codex', 'exec', '--skip-git-repo-check', '--ignore-user-config',
               '--ignore-rules', '--sandbox', 'read-only', '--json', '--enable', 'skip_host_skill_discovery',
               '-c', 'web_search="disabled"', '-c', 'model_reasoning_effort="low"']
        for feature in ('shell_tool', 'apps', 'plugins', 'hooks', 'multi_agent', 'multi_agent_v2',
                        'computer_use', 'browser_use', 'image_generation', 'skill_search', 'view_image'):
            cmd.extend(['--disable', feature])
        cmd.append('-')
    # Retain diagnostics privately. Neither prompts nor IDs appear in CLI arguments except
    # for the new Claude session's UUID, required by that client.
    with (project.parent / f'{project.name}.err').open('xb') as err:
        result = subprocess.run(cmd, cwd=project, input=message.encode(), stdout=subprocess.PIPE,
                                stderr=err, timeout=120)
    (project.parent / f'{project.name}.wire').write_bytes(result.stdout)
    if result.returncode:
        raise RuntimeError(f'{client} seed exited {result.returncode}')
    if client == 'claude':
        response = json.loads(result.stdout.splitlines()[-1])
        if response['session_id'] != session or response.get('is_error') or response['result'].strip() not in ('READY', '<failover>READY</failover>'):
            raise RuntimeError('Claude seed identity or acknowledgement mismatch')
    else:
        events = [json.loads(line) for line in result.stdout.splitlines()]
        session, = [e['thread_id'] for e in events if e['type'] == 'thread.started']
        completed = [e['item'] for e in events if e['type'] == 'item.completed'
                     and not (e['item']['type'] == 'error' and e['item'].get('message', '').startswith(
                         'Under-development features enabled: skip_host_skill_discovery.'))]
        if (sum(e['type'] == 'turn.completed' for e in events) != 1 or
                any(e['type'] not in ('agent_message', 'reasoning') for e in completed) or
                [e['text'].strip() for e in completed if e['type'] == 'agent_message'] != ['READY']):
            raise RuntimeError('Codex seed tool or acknowledgement mismatch')
    return str(uuid.UUID(session))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('client', choices=('codex', 'claude'))
    p.add_argument('root', type=Path)
    p.add_argument('--use-account', action='store_true', required=True)
    args = p.parse_args()
    os.umask(0o077)
    root = args.root.resolve()
    root.mkdir(mode=0o700)
    for lane, rule in enumerate(secret_rules()):
        session = seed(args.client, root / str(lane), rule)
        with (root / f'{lane}.private').open('x') as f:
            json.dump(dict(session=session, rule=rule, client=args.client), f)
        print(args.client, 'seed', lane, 'confirmed', flush=True)


if __name__ == '__main__':
    main()
