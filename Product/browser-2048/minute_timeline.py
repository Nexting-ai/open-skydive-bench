"""Generate a static page keydown timeline from validated headless trials."""
from pathlib import Path

import score
import score_minute


def timeline(root):
    report = score_minute.report(root)
    good = [(n, r) for n, r in {**report['trials'], **report['extra_trials']}.items() if r['ok']]
    good.sort(key=lambda item: (item[0].split('-')[1].startswith('overlap'),
                                item[0].split('-')[1] if '-overlap' in item[0] else '', item[0]))
    h = 167 + 45 * len(good)
    yield f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1140 {h}" width="1140" height="{h}">'
    yield '<title>2048 in a headless browser. Each vertical mark is one trusted arrow key.</title>'
    yield '<rect width="100%" height="100%" fill="#fff"/>'
    yield '<g font-family="Helvetica, Arial, sans-serif" fill="#182439" font-size="15">'
    yield '<text x="24" y="36" font-size="23" font-weight="600">60 seconds of keyboard input in 2048</text>'
    yield '<text x="24" y="63">Each mark is a key received by the page. White gaps between bursts are waits for the next plan.</text>'
    yield '<g fill="#52627a" font-size="13">'
    for x, label in [(24, 'Client'), (142, 'Frame timing'), (990, 'Keys'), (1045, 'Median gap')]:
        yield f'<text x="{x}" y="98">{label}</text>'
    for second in range(0, 61, 10):
        x = 255 + 12*second
        yield f'<text x="{x}" y="98" text-anchor="middle">{second}s</text>'
        yield f'<path stroke="#d3dce5" d="M{x} 110 V{h-56}"/>'
    yield '</g>'
    for index, (name, result) in enumerate(good):
        client = 'Claude Code' if name.startswith('claude-') else 'Codex'
        timing = 'Settled'
        if '-overlap' in name:
            timing = 'Early ' + str(int(name.split('-overlap')[1]))
        y = 133 + index*45
        delay = result['browser_between_ms']
        gap = f"{delay['median']/1000:.2f} s" if delay['n'] else '–'
        for x, label in [(24, client), (142, timing), (990, result['trusted']), (1045, gap)]:
            yield f'<text x="{x}" y="{y}">{label}</text>'
        rows = score.read(root/name/'bridge.jsonl')
        keys = [r['browser_key_ms'] for r in rows if r['event'] == 'keydown']
        marks = ' '.join(f'M{255+(t-keys[0])*.012:.2f} {y-18}v26' for t in keys)
        color = '#2153bc' if timing == 'Settled' else '#007467'
        yield f'<path stroke="{color}" stroke-width="1" d="{marks}"/>'
    yield f'<text x="24" y="{h-20}" font-size="13" fill="#52627a">Rows start at the first page keydown. Median gap measures keys 6 to 7, 12 to 13, and so on. Keys can leave the board unchanged.</text>'
    yield '</g></svg>'


if __name__ == '__main__':
    print('\n'.join(timeline(Path('minute-results'))))
