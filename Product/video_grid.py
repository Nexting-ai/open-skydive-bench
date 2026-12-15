"""Read visible changes from the public 1280x720 60 fps grid demo, without storing video.
Pass a local 60 fps copy or the public 720p video stream to ffmpeg. Differences
between changes include redraw time. They are not mouse or voice event times.
"""
import argparse
import csv
import statistics
import subprocess
import sys

LANES = ('chatgpt', 'default', 'fastest')
WIDTH, HEIGHT = 1280, 720
FPS = 60


def detect(rgb, x):
    """Check four interior points to tolerate the cursor covering a cell."""
    found = []
    for cell in range(256):
        center = ((156 + 11 + cell // 16 * 23) * WIDTH + x + 11 + cell % 16 * 23) * 3
        votes = 0
        for offset in (-6*WIDTH-6, -6*WIDTH+6, 6*WIDTH-6, 6*WIDTH+6):
            pos = center + offset*3
            r, g, b = rgb[pos:pos+3]
            votes += b > 180 and b > r+80 and g > 85
        if votes >= 2:
            found.append(cell)
    return found[0] if len(found) == 1 else None


def extract(source, dest):
    history = {name: [] for name in LANES}
    process = subprocess.Popen(['ffmpeg', '-loglevel', 'error', '-i', source, '-an',
                                '-vf', 'scale=1280:720,fps=60', '-frames:v', '3600',
                                '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], stdout=subprocess.PIPE)
    size = WIDTH * HEIGHT * 3
    with process, process.stdout:
        for n in range(3600):
            rgb = process.stdout.read(size)
            if len(rgb) != size:
                raise ValueError('Short video')
            for lane, x in zip(LANES, (48, 456, 864)):
                cell = detect(rgb, x)
                series = history[lane]
                if cell is not None and (not series or series[-1][1] != cell):
                    series.append((n, cell))
    if process.returncode:
        raise ValueError('Decode failed')
    writer = csv.writer(dest, lineterminator='\n')
    writer.writerow(['lane','frame','cell_0_based','gap_ms'])
    for lane, changes in history.items():
        prev = None
        gaps = []
        for n, cell in changes:
            if prev is not None:
                gaps.append((n-prev)*1000/FPS)
            writer.writerow([lane,n,cell,'' if prev is None else round(gaps[-1],2)])
            prev = n
        print(lane, 'changes', len(gaps), 'first visible frame', changes[0][0], 'first gap', gaps[0],
              'mean', statistics.mean(gaps), 'median', statistics.median(gaps),file=sys.stderr)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source')
    extract(parser.parse_args().source, sys.stdout)
