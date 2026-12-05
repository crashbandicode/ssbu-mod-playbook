"""Portable 1080p film capture and ffmpeg-only frame analysis."""

import argparse
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import time
from contextlib import contextmanager, suppress
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import host_os

FILM_SIZE = (1920, 1080)
NATIVE_START_S = 10
FULLSCREEN_SETTLE_S = 3.0


def ffmpeg_path():
    env = os.environ.get('EDEN_FFMPEG')
    found = shutil.which('ffmpeg')
    candidates = [env, found, str(Path.home() / 'eden-runs/_eden-test/ffmpeg'),
                  str(Path.home() / '.local/bin/ffmpeg.exe')]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return str(candidate)
    raise RuntimeError(f'ffmpeg not found: EDEN_FFMPEG={env!r}, PATH={found!r}, '
                       f'{candidates[2]}, {candidates[3]}')


def _enlarged(status):
    sw, sh = status.get('source_width'), status.get('source_height')
    w, h = status.get('width'), status.get('height')
    if (w, h) != FILM_SIZE or any(type(value) is not int for value in (w, h)):
        return f'film: Eden reports a {w}x{h} recording; the request was {FILM_SIZE[0]}x{FILM_SIZE[1]}'
    if all(type(value) is int for value in (sw, sh)) and sw >= w and sh >= h:
        return None
    return f'film: Eden drew the game at {sw}x{sh}, under the {w}x{h} film: an enlarged copy'


class NativeRecorder:
    backend = 'native'
    capture_hz = None

    def __init__(self, ctx, output, seconds, fps=60):
        self.ctx = ctx
        self.output = Path(output)
        self.seconds = seconds
        self.fps = fps

    def _status(self):
        # Only used after our start was accepted. A stopped run must still release its recorder.
        try:
            return self.ctx.call('recording.status', {})
        except Exception:
            with suppress(Exception):
                self.stop_early()
            raise

    def start(self):
        self.output.unlink(missing_ok=True)
        self.ctx.call('recording.start', {'path': str(self.output), 'format': 'mp4', 'fps': self.fps,
                                          'width': FILM_SIZE[0], 'duration_ms': round(self.seconds * 1000)})
        self.film_zero = time.monotonic()
        until = self.film_zero + NATIVE_START_S
        status = {}
        while time.monotonic() < until:
            status = self._status()
            if status.get('state') != 'recording':
                break
            if status.get('source_width'):
                if error := _enlarged(status):
                    self.ctx.call('recording.stop', {})
                    raise RuntimeError(error)
                return self
            time.sleep(0.05)
        self.ctx.call('recording.stop', {})
        raise RuntimeError(f'1080p capture did not start: {status}')

    def running(self):
        return self._status().get('state') == 'recording'

    def stop_early(self):
        self.ctx.call('recording.stop', {})

    def finish(self, timeout):
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            status = self._status()
            if status.get('state') != 'recording':
                return {**status, 'returncode': 0 if status.get('state') == 'finished' and
                        not status.get('error') else 1}
            time.sleep(0.05)
        self.ctx.call('recording.stop', {})
        raise RuntimeError(f'1080p capture exceeded its limit: {self.output}')


def film_probe(path, ffmpeg=None, timeout=600):
    path = Path(path)
    command = [str(ffmpeg or ffmpeg_path()), '-nostdin', '-hide_banner', '-loglevel', 'error', '-i', str(path),
               '-map', '0:v:0', '-f', 'framemd5', '-']
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f'ffmpeg framemd5 failed: {exc}') from exc
    if result.returncode:
        raise RuntimeError(f'ffmpeg framemd5 failed: {result.stderr}')
    tb = dimensions = None
    frames = 0
    previous = None
    buckets = []
    last = None
    for line in result.stdout.splitlines():
        if match := re.match(r'#tb 0:\s*(\d+)/(\d+)', line):
            tb = tuple(map(int, match.groups()))
        elif match := re.match(r'#dimensions 0:\s*(\d+)x(\d+)', line):
            dimensions = tuple(map(int, match.groups()))
        elif line and not line.startswith('#'):
            parts = [part.strip() for part in line.split(',')]
            if len(parts) < 6 or tb is None:
                raise RuntimeError('invalid ffmpeg framemd5 output')
            pts, duration = int(parts[2]), int(parts[3])
            second = pts * tb[0] // tb[1]
            while len(buckets) <= second:
                buckets.append(0)
            if parts[5] != previous:
                buckets[second] += 1
            previous = parts[5]
            frames += 1
            last = (pts + duration) * tb[0] / tb[1]
    if not frames or not tb or not dimensions or not last or last <= 0:
        raise RuntimeError('ffmpeg framemd5 produced no frames or usable timing')
    whole = buckets[:int(last)]
    return {'duration': f'{last:.6f}', 'size': str(path.stat().st_size), 'frames': frames,
            'width': dimensions[0], 'height': dimensions[1], 'captured_fps': round(frames / last, 2),
            'distinct_per_second': buckets, 'distinct_fps_min': min(whole) if whole else None,
            'distinct_fps_median': statistics.median(whole) if whole else None, 'tool': 'ffmpeg framemd5'}


@contextmanager
def take(ctx, name, cap, before=0.8, after=1.5, stop_after_body=False, fps=60, on_started=None, backend=None):
    import routes
    if backend == 'desktop':
        raise ValueError("film: Eden takes must use Eden's built-in MP4 recorder. "
                         "Choose a host whose Eden has that recorder and runs at pace; never change the recorder.")
    if backend not in (None, 'native'):
        raise ValueError('film: backend must be native')
    run = Path(ctx.runner.out).parent
    try:
        journal = json.loads((run / 'state' / f'run-{ctx.on}' / 'run.json').read_text())
        if not journal.get('owned_pids'):
            raise ValueError('no owned pids')
    except (OSError, ValueError, AttributeError):
        raise RuntimeError('capture requires the owned run') from None
    recorder_status = ctx.call('recording.status', {})
    if not isinstance(recorder_status, dict) or 'format' not in recorder_status:
        raise RuntimeError('film: this Eden has no native MP4 recorder. '
                           'Choose a host whose Eden has that recorder and runs at pace; never change the recorder.')
    display = None
    if not host_os.WINDOWS:
        config = json.loads((run / 'config.json').read_text())
        instance = next((item for item in config.get('instances', []) if item.get('key') == ctx.on), None)
        display = instance.get('display') if instance is not None else None
    output = Path(ctx.row_dir) / f'{name}-1080p-capture.mp4'
    recorder = NativeRecorder(ctx, output, cap, fps)
    recorder.start()
    origin = recorder.film_zero
    cues = []
    completed = False
    try:
        if on_started is not None:
            on_started(display)
        def cue(label):
            cues.append({'label': label, 'seconds': round(time.monotonic() - origin, 3)})
        time.sleep(before)
        yield cue
        time.sleep(after)
        completed = True
    finally:
        ended_early = stop_after_body and not recorder.running()
        if stop_after_body and not ended_early:
            recorder.stop_early()
        status = recorder.finish(15 if stop_after_body else cap + 12)
        try:
            probe = film_probe(output)
            error = None
        except (RuntimeError, OSError, ValueError) as exc:
            probe, error = None, str(exc)
        receipt = {'display': display, 'size': list(FILM_SIZE), 'fps': fps, 'source': str(output),
                   'cues_after_first_bytes': cues, 'capture_status': status['returncode'], 'cap_s': cap,
                   'backend': recorder.backend, 'host_os': 'windows' if host_os.WINDOWS else 'linux',
                   'capture_hz': recorder.capture_hz, 'window': None, 'window_end': None,
                   'recorder': status, 'film_probe': probe,
                   'length_vs_cap': round(float(probe['duration']) / cap, 4) if probe else None}
        if error is not None:
            receipt['film_probe_error'] = error
        routes._save(ctx, f'{name}-take', receipt)
        if ended_early and completed:
            raise RuntimeError(f'1080p capture ended before the rehearsal body: {output}')
        if completed:
            if status['returncode']:
                raise RuntimeError(f"1080p capture failed: {status.get('error') or status.get('state')}")
            if enlarged := _enlarged(status):
                raise RuntimeError(enlarged)


def fullscreen(ctx):
    def read():
        nodes = ctx.call('ui.tree', {'target': 'action_Fullscreen'}) or []
        action = next((node for node in nodes if 'checked' in node.get('properties', {})), None)
        if action is None:
            raise RuntimeError('fullscreen action is not readable')
        return action['properties']['checked']['value'] is True
    was = read()
    if not was:
        ctx.call('ui.trigger', {'target': 'action_Fullscreen'})
    if not read():
        raise RuntimeError('fullscreen did not stay on')
    if not was:
        time.sleep(FULLSCREEN_SETTLE_S)
    return {'fullscreen': True, 'was': was, 'settled_s': 0 if was else FULLSCREEN_SETTLE_S}


def record(ctx, name, seconds, play=None, backend=None):
    import routes
    with take(ctx, name, seconds, backend=backend) as cue:
        if play is not None:
            cue(play)
            routes.play(ctx, play)
    receipt = json.loads((Path(ctx.row_dir) / f'{name}-take.json').read_text())
    probe = receipt['film_probe']
    if not probe or (probe['width'], probe['height']) != FILM_SIZE:
        raise RuntimeError('1080p capture has no valid 1920x1080 probe')
    return receipt


def main(argv=None):
    parser = argparse.ArgumentParser()
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in ('smoke', '_record'):
        parser.error(f"{argv[0]} desktop capture was removed. Use the film:record runner step "
                     "with Eden's built-in MP4 recorder.")
    sub = parser.add_subparsers(dest='action', required=True)
    probe = sub.add_parser('probe')
    probe.add_argument('films', nargs='+')
    args = parser.parse_args(argv)
    for path in args.films:
        print(json.dumps(film_probe(path)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
