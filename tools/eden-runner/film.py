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

from console_fixtures import session_root

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import host_os

FILM_SIZE = (1920, 1080)
NATIVE_START_S = 10
NATIVE_MP4_MAX_SECONDS = 600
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


def extract_still(path, seconds):
    """Decode the original movie at one registered cue as a PNG."""
    command = [str(ffmpeg_path()), '-nostdin', '-hide_banner', '-loglevel', 'error',
               '-ss', str(seconds), '-i', str(path), '-map', '0:v:0', '-frames:v', '1',
               '-threads', '1', '-c:v', 'png', '-f', 'image2pipe', 'pipe:1']
    try:
        result = subprocess.run(command, capture_output=True, check=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as error:
        raise RuntimeError(f'ffmpeg could not decode the film cue: {error}') from error
    if not result.stdout.startswith(b'\x89PNG\r\n\x1a\n'):
        raise RuntimeError('ffmpeg produced no PNG at the registered film cue')
    return result.stdout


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


def physical_instance(ctx):
    return bool(getattr(ctx, 'instance', {}).get('hardware'))


def obs_stats():
    # Only the physical dock host needs switch-remote and its configured OBS connection.
    import runner
    directory = runner.switch_remote_dir()
    if directory not in sys.path:
        sys.path.insert(0, directory)
    from obsws import ObsClient, V4L2_KINDS
    client = ObsClient()
    try:
        scene = client.request('GetCurrentProgramScene')['currentProgramSceneName']
        inputs = client.request('GetSceneItemList', {'sceneName': scene})['sceneItems']
        names = [i['sourceName'] for i in inputs if i.get('sceneItemEnabled') and i.get('inputKind') in V4L2_KINDS]
        if len(names) != 1:
            raise RuntimeError('expected one enabled capture input in the OBS program scene')
        stats = client.request('GetStats')
        return {'scene': scene, 'source': names[0], 'render_skipped': stats['renderSkippedFrames'],
                'output_skipped': stats['outputSkippedFrames'], 'active_fps': stats['activeFps']}
    finally:
        client.close()


def confirmed_split(ctx, label):
    result = ctx.call('recording.session_split', {'label': label, 'cap_s': 10})
    if (not result.get('active') or not result.get('split_ok') or result.get('late_paths')
            or not result.get('new_path') or type(result.get('file_rec_ms')) not in (int, float)):
        raise RuntimeError(f'OBS split did not establish a file boundary: {result}')
    return result


def session_row_receipt(ctx, receipt):
    """This take belongs to the live runner row. Certification follows OBS file close."""
    current = getattr(ctx.runner, 'current_row', None) or {}
    file = getattr(ctx.runner, 'session_file', None) or {}
    return bool(physical_instance(ctx) and file.get('path') and file.get('row') == current.get('id')
                and receipt.get('session_row') == current.get('id') and receipt.get('source') == file['path']
                and receipt.get('pending_finalization') is True and isinstance(receipt.get('started_ms'), (float, int))
                and receipt.get('ended_ms', -1) >= receipt['started_ms'])


@contextmanager
def obs_row_marks(ctx, name, cap, before, after, stop_after_body, on_started):
    import routes
    file = ctx.runner.session_file or {}
    row = ctx.runner.current_row['id']
    if file.get('row') != row or not file.get('path') or not isinstance(file.get('file_rec_ms'), (int, float)):
        raise RuntimeError('missing confirmed OBS split before row input')
    marks = []
    def cue(label):
        result = ctx.call('recording.session_mark', {'label': f'{row}:{name}:{label}'})
        ms = result.get('rec_ms')
        if not result.get('active') or not isinstance(ms, (int, float)) or ms < file['file_rec_ms']:
            raise RuntimeError('OBS failed to mark the active row file')
        marks.append({'label': label, 'rec_ms': ms, 'seconds': (ms-file['file_rec_ms'])/1000})
    cue('take-start')
    until = time.monotonic() + cap
    if on_started:
        on_started(None)
    time.sleep(before)
    yield cue
    time.sleep(after)
    if time.monotonic() > until:
        raise RuntimeError('OBS row take exceeded its cap')
    while not stop_after_body and (remaining := until-time.monotonic()) > 0:
        ctx.check_stop()
        time.sleep(min(.25, remaining))
    cue('take-end')
    routes._save(ctx, name + '-take', {'backend': 'obs', 'source': file['path'], 'session_row': row,
                 'pending_finalization': True, 'started_ms': marks[0]['rec_ms'], 'ended_ms': marks[-1]['rec_ms'],
                 'marks': marks})


@contextmanager
def obs_take(ctx, name, cap, before, after, stop_after_body, on_started):
    import routes
    if (getattr(ctx.runner, 'session', None) or {}).get('on') != ctx.on:
        raise RuntimeError('physical film needs a recording session owned by this runner and instance')
    receipt = {'backend': 'obs', 'source': None, 'film_probe': None, 'film_complete': False, 'capture_status': 1, 'marks': []}
    started = None
    try:
        stats = obs_stats()
        started = confirmed_split(ctx, name + ':start')
        receipt['start'] = started
        start_ms = started['file_rec_ms']
        body_start = time.monotonic()
        def cue(label):
            mark = ctx.call('recording.session_mark', {'label': label})
            if not mark.get('active') or not isinstance(mark.get('rec_ms'), (int, float)) or mark['rec_ms'] < start_ms:
                raise RuntimeError(f'OBS row mark failed: {mark}')
            receipt['marks'].append({'label': label, 'rec_ms': mark['rec_ms'], 'seconds': (mark['rec_ms']-start_ms)/1000})
        if on_started:
            on_started(None)
        try:
            time.sleep(before)
            yield cue
            time.sleep(after)
            if time.monotonic() > body_start + cap:
                raise RuntimeError('physical film body exceeded its recording cap')
            if not stop_after_body:
                while (remaining := body_start + cap - time.monotonic()) > 0:
                    ctx.check_stop()
                    time.sleep(min(remaining, .25))
        finally:
            ended = confirmed_split(ctx, name + ':end')
            receipt['end'] = ended
            source = started['new_path']
            if (ended.get('prev_path') != source or ended.get('new_path') == source
                    or not any(row.get('path') == source and row.get('finalized') is True
                               for row in ended.get('closed', []))):
                raise RuntimeError('OBS did not finalize the file opened for this take')
            end_stats = obs_stats()
            if any(stats[k] != end_stats[k] for k in ('scene', 'source')):
                raise RuntimeError('OBS source changed during the take')
            drops = {k: end_stats[k] - stats[k] for k in ('render_skipped', 'output_skipped')}
            if any(v < 0 for v in drops.values()):
                raise RuntimeError('OBS counters reset during take')
            probe = film_probe(source)
            duration = (ended['file_rec_ms'] - start_ms) / 1000
            if duration <= 0 or abs(float(probe['duration']) - duration) > max(1, duration * .02):
                raise RuntimeError('decoded clip duration does not agree with OBS recording boundaries')
            original = Path(source)
            clip = Path(ctx.row_dir) / (name + '-capture' + original.suffix)
            try:
                os.link(original, clip)
            except FileExistsError:
                raise RuntimeError(f'physical film clip already exists: {clip}') from None
            except OSError:
                with original.open('rb') as src, clip.open('xb') as dest:
                    shutil.copyfileobj(src, dest)
            receipt.update(source=str(clip), recording_source=source, capture_source=stats['source'], scene=stats['scene'],
                           drops=drops, frame_count=probe['frames'], capture_fps=probe['captured_fps'],
                           film_probe=probe, film_complete=True, capture_status=0)
    except BaseException as error:
        receipt['error'] = str(error)
        raise
    finally:
        routes._save(ctx, f'{name}-take', receipt)


@contextmanager
def take(ctx, name, cap, before=0.8, after=1.5, stop_after_body=False, fps=60, on_started=None, backend=None,
         *, sample_game=False, end_at_cap=False):
    import routes
    if physical_instance(ctx):
        if end_at_cap:
            raise ValueError('film: end_at_cap requires the native Eden recorder')
        if backend not in (None, 'obs', 'native'):
            raise ValueError('physical film backend must be obs')
        capture = obs_row_marks if getattr(ctx.runner, 'session_checks', None) else obs_take
        with capture(ctx, name, cap, before, after, stop_after_body, on_started) as cue:
            yield cue
        return
    if backend == 'desktop':
        raise ValueError("film: Eden takes must use Eden's built-in MP4 recorder. "
                         "Choose a host whose Eden has that recorder and runs at pace; never change the recorder.")
    if backend not in (None, 'native'):
        raise ValueError('film: backend must be native')
    run = session_root(ctx.runner)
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
            mark = {'label': label, 'seconds': round(time.monotonic() - origin, 3)}
            cues.append(mark)
            if sample_game:
                mark['utc_ns'] = time.time_ns()
                live = ctx.call('status', {})
                mark.update(game_fps=live['game_fps'], system_fps=live.get('system_fps'),
                            emulation_speed=live.get('emulation_speed'), stats_age_ms=live.get('stats_age_ms'),
                            frame_time_ms=live.get('frame_time_ms'))
        cue.remaining = lambda: max(0, origin + cap - time.monotonic())
        if sample_game:
            cue('take-start')
        time.sleep(before)
        yield cue
        time.sleep(after)
        if sample_game:
            cue('take-end')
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
        cap_reached = end_at_cap and status.get('elapsed_ms', -1) >= round(cap * 1000)
        if ended_early and completed and not cap_reached:
            raise RuntimeError(f'1080p capture ended before the rehearsal body: {output}')
        if completed:
            if status['returncode']:
                raise RuntimeError(f"1080p capture failed: {status.get('error') or status.get('state')}")
            if enlarged := _enlarged(status):
                raise RuntimeError(enlarged)
            if error is not None:
                raise RuntimeError(f'1080p capture could not be verified: {error}')


def fullscreen(ctx):
    if physical_instance(ctx):
        return {'backend': 'obs', 'capture': 'program', 'source': obs_stats()['source']}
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
