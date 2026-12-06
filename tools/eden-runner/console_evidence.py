"""Certify owned console evidence from finalized local files and canonical runner journals.

certify_session reads recording.jsonl, attempts.jsonl and the latest <id>.json.
It writes console-evidence.json and CONSOLE-RESULTS.md. It has no rig clients.
"""
from bisect import bisect_left, bisect_right
import hashlib
import json
import math
import re
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

GRADES = ('PASS', 'PRODUCT FAIL', 'PENDING-SETUP', 'NOT PORTED', 'EXCLUDED')
ROW_GRADES = ('PASS', 'PARTIAL', *GRADES[1:])
COUNTERS = ('outputSkippedFrames', 'outputTotalFrames', 'renderSkippedFrames', 'renderTotalFrames')
LOW_PRIORITY = ('/usr/bin/nice', '-n', '19', '/usr/bin/ionice', '-c', '3') if sys.platform == 'linux' else ()
ROW_ID = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]*$')


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _sha256(path):
    with path.open('rb') as data:
        return hashlib.file_digest(data, 'sha256').hexdigest()


def inspect_film(media):
    """Check one final 1080p60 H.264 original; the three samples check readability."""
    report = {'readable': False, 'samples': []}
    try:
        report['bytes'] = media.stat().st_size
        probe = subprocess.check_output([*LOW_PRIORITY, 'ffprobe', '-v', 'error', '-select_streams', 'v',
                                         '-count_packets', '-show_entries',
                                         'stream=codec_name,width,height,avg_frame_rate,nb_read_packets,duration',
                                         '-of', 'json', str(media)], timeout=180)
        streams = json.loads(probe)['streams']
        if len(streams) != 1:
            raise ValueError('expected one video stream')
        stream = report['stream'] = streams[0]
        if (stream['codec_name'], stream['width'], stream['height'], stream['avg_frame_rate']) != (
                'h264', 1920, 1080, '60/1'):
            raise ValueError('expected H.264 1920x1080 at 60 fps')
        seconds = report['duration_s'] = float(stream['duration'])
        packets = int(stream['nb_read_packets'])
        if not math.isfinite(seconds) or seconds < 1.2 or packets <= 0:
            raise ValueError('no usable duration or packet count')
        expected = seconds * 60
        relative_error = abs(packets - expected) / expected
        report['packets'] = {'observed': packets, 'expected': expected, 'relative_error': relative_error}
        if relative_error > .01:
            raise ValueError('packet count differs from duration at 60 fps by more than 1%')
        readable = True
        for label, start in (('start', .1), ('middle', (seconds - 1) / 2), ('end', seconds - 1.1)):
            decoded = subprocess.run(
                [*LOW_PRIORITY, 'ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-err_detect', 'explode',
                 '-threads', '2', '-ss', f'{start:.6f}', '-i', str(media), '-map', '0:v:0', '-t', '1.000',
                 '-filter_threads', '1', '-vf', 'scale=8:8', '-fps_mode', 'passthrough', '-threads', '1',
                 '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], capture_output=True, timeout=45)
            frames, remainder = divmod(len(decoded.stdout), 8 * 8 * 3)
            ok = not remainder and 59 <= frames <= 61 and decoded.returncode == 0 and not decoded.stderr
            report['samples'].append({'location': label, 'start_s': start, 'frames': frames,
                                      'exit': decoded.returncode, 'ok': ok,
                                      'decoder_error': decoded.stderr.decode(errors='replace')[:500]})
            readable &= ok
        if not readable:
            raise ValueError('one or more sample decodes failed')
        report['sha256'] = _sha256(media)
        report['readable'] = True
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as error:
        report['issue'] = str(error)[:500]
    return report


def _json_lines(path, issues):
    try:
        text = path.read_text(encoding='utf-8')
    except (OSError, UnicodeError) as error:
        issues.append(f'{path.name}: {error}')
        return []
    records = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
            if not isinstance(obj, dict):
                raise ValueError('record is not an object')
        except ValueError as error:
            issues.append(f'{path.name}:{number}: {error}')
        else:
            records.append(obj)
    return records


def _row_receipt(out, row, issues):
    path = out / f'{row}.json'
    if not path.exists():
        return {}
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(value, dict) or value.get('id') != row or not _number(value.get('started')):
            raise ValueError('row receipt lacks the expected ID and attempt timestamp')
        return value
    except (OSError, ValueError) as error:
        issues.append(f'{path.name}: {error}')
        return {}


def _recording_index(records, issues):
    spans = defaultdict(list)
    active = {}
    films = {}
    current = None
    generation = 0
    for event in records:
        kind, row = event.get('event'), event.get('row')
        path = event.get('path')
        if kind in ('start', 'recording-restarted', 'stop'):
            generation += 1
            if kind == 'stop':
                if _text(path) and path == current and event.get('finalized') is True:
                    films.setdefault(path, {}).setdefault('finalized', True)
                current = None
            elif kind == 'start' or event.get('ok') is True:
                current = path if _text(path) else None
            if current:
                films.setdefault(current, {})
        elif kind == 'clip' and _text(path):
            if path in films and 'clip_event' in films[path]:
                issues.append(f'multiple closure events for recording {path}')
                films[path] = {'conflict': True}
                continue
            films.setdefault(path, {}).update(clip_event=event, finalized=event.get('finalized') is True)
        elif kind in ('row-start', 'row-end') and _text(row):
            key = (row, event.get('attempt_started'))
            if kind == 'row-start':
                if key in active:
                    issues.append(f'{row}: another start precedes this attempt end')
                    spans[row].append(active.pop(key))
                split = event.get('split')
                if isinstance(split, dict) and split.get('ok') is True and _text(split.get('file')):
                    current = split['file']
                    films.setdefault(current, {})
                if any(span['start'].get('wall') == event.get('wall') for span in spans[row]):
                    issues.append(f'{row}: repeated recording boundary timestamp')
                active[key] = {'start': event, 'path': current, 'generation': generation}
            elif (span := active.pop(key, None)) is not None:
                span.update(end=event, uninterrupted=span['generation'] == generation and span['path'] == current)
                spans[row].append(span)
            else:
                issues.append(f'{row}: recording end without a matching start')
    for (row, _), span in active.items():
        spans[row].append(span)
    return spans, films


def _local_path(out, name):
    return out / str(name)


def marks_exceed_duration(end_s, duration_s):
    return end_s > duration_s + 1 / 60


def _media_for(out, row, span, films, cache, receipt):
    result = {'certified': False}
    if span is None or not span.get('uninterrupted') or not span['path']:
        return {**result, 'issue': 'no complete, uninterrupted row marks'}
    start, end = span['start'], span['end']
    times = [start.get('rec_ms'), end.get('rec_ms')]
    if not all(_number(x) for x in times) or not 0 <= times[0] < times[1]:
        return {**result, 'issue': 'invalid OBS row duration'}
    if start.get('active') is not True or end.get('active') is not True:
        return {**result, 'issue': 'OBS was not confirmed active at both marks'}
    if 'rec_ms' in receipt and receipt['rec_ms'] != times:
        return {**result, 'issue': 'receipt and recording mark times differ'}
    path = span['path']
    result['original'] = path
    recording = films.get(path, {})
    if recording.get('finalized') is not True or recording.get('conflict'):
        return {**result, 'issue': 'original recording has no unambiguous finalization'}
    clip = recording.get('clip_event', {})
    base = clip.get('file_rec_ms', 0)
    split = start.get('split')
    if isinstance(split, dict):
        if (split.get('ok') is not True or split.get('late_paths') or split.get('file') != path
                or split.get('file_rec_ms') != base or clip.get('row') != row):
            return {**result, 'issue': 'row split has no matching closed file'}
    if not _number(base) or base < 0 or base > times[0]:
        return {**result, 'issue': 'invalid OBS recording offset'}
    if receipt.get('clip_source') and receipt['clip_source'] != path:
        return {**result, 'issue': 'row receipt points at another clip'}
    media = _local_path(out, path)
    if not media.is_file() and _text(clip.get('clip')):
        media = _local_path(out, clip['clip'])
    if media not in cache:
        cache[media] = inspect_film(media)
    integrity = cache[media]
    result.update(media=str(media), start_s=(times[0] - base) / 1000, end_s=(times[1] - base) / 1000)
    if not integrity.get('readable'):
        return {**result, 'issue': 'original failed media inspection'}
    if marks_exceed_duration(result['end_s'], integrity['duration_s']):
        return {**result, 'issue': 'row marks exceed original duration'}
    return {**result, 'certified': True, 'sha256': integrity['sha256']}


def _obs_for(span, supplement, receipt, series):
    boundary = ({name: span[key].get('obs') for name, key in [('before', 'start'), ('after', 'end')]}
                if span and 'end' in span else {})
    fallback = supplement or receipt.get('obs') or {}
    selected = {name: boundary.get(name) or fallback.get(name) for name in ('before', 'after')}
    before, after = selected.values()
    result = {'verified': False, **selected}
    if not all(isinstance(s, dict) and _number(s.get('wall'))
               and all(type(s.get(k)) is int and s[k] >= 0 for k in COUNTERS) for s in (before, after)):
        return {**result, 'issue': 'missing OBS counter boundary'}
    if not span or not span.get('uninterrupted'):
        return {**result, 'issue': 'OBS boundaries cross an uncertified recording gap'}
    if before['wall'] >= after['wall']:
        return {**result, 'issue': 'OBS boundary times are not increasing'}
    if not all(_number(span[key].get('wall')) for key in ('start', 'end')):
        return {**result, 'issue': 'row marks have no OBS wall times'}
    if before['wall'] > span['start']['wall'] or after['wall'] < span['end']['wall']:
        return {**result, 'issue': 'OBS boundaries do not enclose the row'}
    if any(before.get(key) != after.get(key) for key in ('source', 'scene')):
        return {**result, 'issue': 'OBS capture source or program changed'}
    delta = {key: after[key] - before[key] for key in COUNTERS}
    if min(delta.values()) < 0:
        return {**result, 'issue': 'OBS counters reset'}
    if any(not 0 <= delta[f'{kind}SkippedFrames'] <= delta[f'{kind}TotalFrames']
           or delta[f'{kind}TotalFrames'] == 0 for kind in ('output', 'render')):
        return {**result, 'issue': 'OBS skip/total frame counts are inconsistent'}
    return {**result, 'verified': True, 'delta': delta,
            **_obs_windows(span, series, before)}


def _obs_windows(span, series, source):
    times, snapshots = series
    first = bisect_left(times, span['start']['wall'])
    last = bisect_right(times, span['end']['wall'])
    windows, gaps = [], []
    for start, end in zip(snapshots[first:last], snapshots[first + 1:last]):
        seconds = end['wall'] - start['wall']
        same_source = all(start.get(key) == end.get(key) == source.get(key) for key in ('scene', 'source'))
        delta = {key: end[key] - start[key] for key in COUNTERS}
        if not .75 <= seconds <= 1.35 or not same_source or min(delta.values()) < 0:
            gaps.append([start['wall'], end['wall']])
            continue
        output, render = delta['outputSkippedFrames'], delta['renderSkippedFrames']
        if max(output, render) > 5:
            windows.append({'start_wall': start['wall'], 'end_wall': end['wall'],
                            'output_skipped': output, 'render_skipped': render})
    return {'sampled_1s_windows': max(0, last - first - 1 - len(gaps)),
            'gaps_1s': gaps, 'over_5_skips': windows}


def _row_grade(clauses):
    grades = {clause['grade'] for clause in clauses}
    if 'PRODUCT FAIL' in grades:
        return 'PRODUCT FAIL'
    if len(grades) == 1:
        return next(iter(grades))
    if 'PASS' in grades:
        return 'PARTIAL'
    return 'PENDING-SETUP' if grades else None


def _pick_span(row, attempt, spans, issues):
    stamp = attempt.get('started')
    exact = [item for item in spans if item['start'].get('attempt_started') == stamp]
    if not exact and _number(attempt.get('ended')):
        exact = [item for item in spans if item['start'].get('attempt_started') is None
                 and _number(item['start'].get('wall')) and stamp <= item['start']['wall'] <= attempt['ended']]
    if len(exact) > 1:
        issues.append(f'{row}: ambiguous marks for attempt {stamp}')
    return exact[0] if len(exact) == 1 else None


def registered_film_cues(receipt):
    return [(name, item) for result in receipt.get('results', [])
            if isinstance(result, dict) and isinstance(result.get('film_cues'), dict)
            for name, item in result['film_cues'].items() if isinstance(item, dict)]


def obs_cue_intervals(receipt, names):
    """Qualify each OBS cue against its owned row split and the other cues."""
    cues = registered_film_cues(receipt)
    marks = receipt.get('rec_ms')
    base = receipt.get('clip_rec_ms_base')
    if (not isinstance(marks, list) or len(marks) != 2 or not all(_number(t) for t in marks)
            or base != marks[0]):
        raise ValueError('the OBS row has no verified recording bounds')
    intervals = {}
    for name in names:
        matches = [cue for label, cue in cues if label == name]
        if (len(matches) != 1 or matches[0].get('backend') != 'obs'
                or matches[0].get('source') != receipt.get('clip_source')):
            raise ValueError(f'missing this row’s original OBS interval for {name}')
        cue = matches[0]
        span, at = cue.get('interval_ms'), cue.get('at_ms')
        if (not isinstance(span, list) or len(span) != 2 or not all(_number(t) for t in span + [at])
                or not base <= span[0] < at < span[1] <= marks[1]):
            raise ValueError(f'invalid OBS interval or loss mark for {name}')
        intervals[name] = cue
    spans = sorted(cue['interval_ms'] for cue in intervals.values())
    if any(before[1] > after[0] for before, after in zip(spans, spans[1:])):
        raise ValueError('the registered OBS loss intervals must be distinct and non-overlapping')
    return intervals


def _obs_interval_stills(out, receipt, read):
    names = [name for name, cue in registered_film_cues(receipt) if cue.get('backend') == 'obs']
    try:
        intervals = obs_cue_intervals(receipt, names)
        reads = [item for item in (receipt.get('visual_reads') or []) + [read]
                 if isinstance(item, dict) and item.get('film_cue')]
        labels = [item['film_cue'] for item in reads]
        stills = [item['still_sha256'] for item in reads]
        if (len(names) < 2 or len(set(labels)) != len(labels)
                or len(set(stills)) != len(stills)
                or (read['verdict'] == 'PASS' and set(labels) != set(names))):
            return False
        base = receipt['clip_rec_ms_base']
        for item in reads:
            cue = intervals[item['film_cue']]
            path = _local_path(out, item['still'])
            if (item['film'] != read['film'] or item['film_sha256'] != read['film_sha256']
                    or item['film_interval_ms'] != cue['interval_ms'] or item['film_mark_ms'] != cue['at_ms']
                    or item['at_s'] != [(cue['at_ms'] - base) / 1000]
                    or _sha256(path) != item['still_sha256']):
                return False
    except (KeyError, OSError, TypeError, ValueError):
        return False
    return True


def _visual_grade(out, receipt, sample):
    read = receipt.get('visual_read') or {}
    if not (receipt.get('gates_status') == 'PASS' and read.get('state') == 'read'
            and read.get('verdict') in ('PASS', 'FAIL') and all(_text(read.get(k)) for k in ('reader', 'text'))):
        return None, 'an actual visual effect read is pending'
    if read['verdict'] == 'PASS' and any(b.get('kind') == 'visual' for b in receipt.get('blockers', [])):
        return None, 'required visual captures still await review'
    if not sample or not sample['film']['certified'] or not sample['obs']['verified']:
        return None, 'reader needs certified native film and OBS boundaries'
    grade = 'PASS' if read['verdict'] == 'PASS' else 'PRODUCT FAIL'
    if read.get('media_backend') == 'obs':
        certified = sample['film']
        times = read.get('at_s')
        clip = receipt.get('clip')
        if (_text(clip) and Path(clip).name == read.get('film')
                and certified['sha256'] == read.get('film_sha256') == receipt.get('clip_sha256')
                and isinstance(times, list) and 1 <= len(times) <= 3
                and all(_number(t) and certified['start_s'] <= t < certified['end_s'] for t in times)):
            if read.get('film_cue') and not _obs_interval_stills(out, receipt, read):
                return None, 'a registered OBS loss interval or its reviewed still is missing or invalid'
            return grade, read['text']
        return None, 'the reviewed time or film differs from the certified OBS row'
    if not _text(read.get('still')):
        return None, 'an actual visual effect read is pending'
    try:
        if _sha256(_local_path(out, read['still'])) == read.get('still_sha256'):
            return grade, read['text']
    except OSError:
        pass
    return None, 'the reviewed still is missing or differs from its receipt'


def _declaration(item, scope):
    grade = item.get('status')
    if grade is not None and (grade not in GRADES[3:] or not _text(item.get('reason'))):
        raise ValueError(f'{scope} needs a named exclusion or porting gap with a reason')
    return grade


def _score_clauses(out, item, receipt, sample):
    clauses = item.get('clauses') or [{'id': 'effect'}]
    visual = [clause for clause in clauses
              if clause.get('visual', len(clauses) == 1 and item.get('outcome') == 'visual')]
    if len(visual) > 1:
        raise ValueError(f'{item["id"]} needs a separate visual row for each independently reviewed clause')
    ids = set()
    supported = set(receipt.get('effects_passed', []))
    supported.update(result['gate'] for result in receipt.get('results', [])
                     if result.get('effect') is True and _text(result.get('gate')))
    executed = bool(receipt and not receipt.get('not_executed'))
    visual_grade, visual_reason = _visual_grade(out, receipt, sample)
    for clause in clauses:
        name = clause['id']
        if not _text(name) or name in ids:
            raise ValueError(f'{item["id"]} needs distinct named clauses')
        ids.add(name)
        grade = _declaration(clause, f'{item["id"]}/{name}') or _declaration(item, item['id'])
        if grade:
            reason = clause.get('reason') or item['reason']
        elif not executed:
            grade, reason = 'PENDING-SETUP', receipt.get('error') or 'no native attempt executed'
        elif clause in visual:
            grade, reason = visual_grade or 'PENDING-SETUP', visual_reason
        elif not sample or not sample['film']['certified']:
            grade, reason = 'PENDING-SETUP', 'certified film for this attempt is missing'
        elif _effect_covered(clause, supported, bool(item.get('clauses')), receipt):
            grade, reason = 'PASS', 'native effect observation passed'
        else:
            grade = 'PENDING-SETUP'
            reason = receipt.get('status_reason') or receipt.get('error') or 'no observation for this clause'
        yield {'id': name, 'grade': grade, 'reason': reason}


def _effect_covered(clause, supported, explicit, receipt):
    key = clause.get('effect')
    if _text(key):
        return key in supported
    return not explicit and bool(supported) and receipt.get('status') == 'PASS' and not receipt.get('blockers')


def _visual_crops(item, film):
    crops = item.get('visual_crops', [])
    if not isinstance(crops, list) or len(crops) > 3:
        raise ValueError(f'{item["id"]} may list at most three visual crops')
    for crop in crops:
        if not isinstance(crop, dict) or not _text(crop.get('label')):
            raise ValueError(f'{item["id"]} needs a label for each visual crop')
        start, end = crop.get('start_s'), crop.get('end_s')
        result = dict(crop)
        if not all(_number(t) for t in (start, end)) or not 0 <= start < end:
            raise ValueError(f'{item["id"]}/{crop["label"]} has an invalid visual interval')
        if film.get('certified') and end <= film['end_s'] - film['start_s'] + 1e-9:
            result.update(source_start_s=round(film['start_s'] + start, 6),
                          source_end_s=round(film['start_s'] + end, 6), original_sha256=film['sha256'])
        else:
            result['issue'] = 'outside a certified row interval'
        yield result


def _cell(value):
    return ' '.join(str(value).split()).replace('|', r'\|')


def _write_report(out, report):
    lines = ['# Console results', '', 'Grades count independently observed test clauses.', '',
             '| Grade | Clauses |', '| --- | ---: |']
    lines.extend(f'| {grade} | {count} |' for grade, count in report['totals'].items())
    lines.extend(['', '| Grade | Rows |', '| --- | ---: |'])
    lines.extend(f'| {grade} | {count} |' for grade, count in report['row_totals'].items())
    lines.extend(['', '| Row | Clause | Grade | Evidence or remaining work |', '| --- | --- | --- | --- |'])
    for row in report['rows']:
        for clause in row['clauses']:
            lines.append('| ' + ' | '.join(_cell(item) for item in (row['id'], clause['id'], clause['grade'],
                                                                  clause['reason'])) + ' |')
    failures = [row for row in report['rows'] if row.get('error')]
    if failures:
        lines.extend(['', '## Row failures', ''])
        lines.extend(f"- **{row['id']}** {_cell(row['error'])}" for row in failures)
    lines.extend(['', '## Attempts', '', '| Row | Start time | Runner status | Film | OBS output/render skips |',
                  '| --- | ---: | --- | --- | --- |'])
    for row in report['rows']:
        for attempt in row['attempts']:
            film, obs = attempt['film'], attempt['obs']
            media = (f"{Path(film['media']).name} {film['start_s']:.3f}–{film['end_s']:.3f} s"
                     if film['certified'] else film['issue'])
            drops = (f"{obs['delta']['outputSkippedFrames']} / {obs['delta']['renderSkippedFrames']}"
                     if obs['verified'] else obs['issue'])
            if obs['verified']:
                hot = obs['over_5_skips']
                drops += f"; {obs['sampled_1s_windows']} measured ~1 s windows"
                if hot:
                    drops += ', ' + ', '.join(
                        f"{w['output_skipped']}/{w['render_skipped']} at wall {w['start_wall']:.3f}–{w['end_wall']:.3f}"
                        for w in hot)
                if obs['gaps_1s']:
                    drops += f"; {len(obs['gaps_1s'])} sampling gap(s)"
            fields = (row['id'], attempt['started'], attempt.get('final_status', attempt.get('status')), media, drops)
            lines.append('| ' + ' | '.join(_cell(item) for item in fields) + ' |')
    if report['issues']:
        lines.extend(['', '## Evidence gaps', '', *[f'- {_cell(gap)}' for gap in report['issues']]])
    for name, data in [('console-evidence.json', json.dumps(report, indent=2, allow_nan=False)),
                       ('CONSOLE-RESULTS.md', '\n'.join(lines))]:
        temporary = out / f'.{name}.tmp'
        temporary.write_text(data + '\n', encoding='utf-8')
        temporary.replace(out / name)


def certify_session(out, *, rows, obs=None, log='recording.jsonl', stats_log=None):
    """Report actual test clauses; keep each runner attempt and its own source interval.

    Rows use runner IDs and optional clauses with id, effect (a canonical effect
    token), visual, or status/reason for a named exclusion. visual_crops holds up
    to three named start_s/end_s candidate intervals relative to the row's mark.
    obs can supplement pre/post snapshots per row ID and str(attempt_started).
    stats_log may name the rig's retained one-second cumulative OBS samples.
    The newest receipt can give a grade; older attempt and mark history is kept.
    """
    out = Path(out).resolve()
    rows = list(rows)
    issues = []
    series = []
    if stats_log is not None:
        for sample in _json_lines(Path(stats_log), issues):
            if not (_number(sample.get('wall')) and all(type(sample.get(k)) is int and sample[k] >= 0
                                                         for k in COUNTERS)):
                issues.append('OBS statistics sample is invalid')
            elif series and sample['wall'] <= series[-1]['wall']:
                issues.append('OBS statistics samples are not in increasing wall order')
            else:
                series.append(sample)
    samples = ([sample['wall'] for sample in series], series)
    spans, recordings = _recording_index(_json_lines(out / log, issues), issues)
    attempts = defaultdict(list)
    for attempt in _json_lines(out / 'attempts.jsonl', issues):
        if _text(attempt.get('id')) and _number(attempt.get('started')):
            attempts[attempt['id']].append(attempt)
        else:
            issues.append('attempts.jsonl: attempt lacks an ID or start timestamp')
    found, files = [], {}
    ids = set()
    totals = Counter(dict.fromkeys(GRADES, 0))
    row_totals = Counter(dict.fromkeys(ROW_GRADES, 0))
    for item in rows:
        row = item['id']
        if not isinstance(row, str) or not ROW_ID.fullmatch(row) or row in ids:
            raise ValueError(f'invalid or duplicate console row ID {row!r}')
        ids.add(row)
        receipt = _row_receipt(out, row, issues)
        history = attempts[row]
        if receipt and not any(attempt['started'] == receipt['started'] for attempt in history):
            history.append({k: receipt.get(k) for k in ('id', 'started', 'ended', 'status', 'not_executed')})
        latest = None
        for attempt in history:
            current = receipt if attempt['started'] == receipt.get('started') else {}
            span = _pick_span(row, attempt, spans[row], issues)
            supplement = (obs or {}).get(row, {}).get(str(attempt['started']), {})
            attempt['film'] = _media_for(out, row, span, recordings, files, current)
            attempt['obs'] = _obs_for(span, supplement, current, samples)
            if current:
                attempt['final_status'] = current['status']
                latest = attempt
        role = item.get('role', 'setup' if item.get('start') != item.get('end') else 'test')
        clauses = list(_score_clauses(out, item, receipt, latest)) if role == 'test' else []
        totals.update(clause['grade'] for clause in clauses)
        grade = _row_grade(clauses)
        if grade:
            row_totals[grade] += 1
        failure = receipt.get('error') if receipt.get('status') == 'FAILED' else None
        found.append({'id': row, 'role': role, 'status': receipt.get('status'), 'grade': grade,
                      **({'error': failure} if _text(failure) else {}),
                      'attempts': history, 'clauses': clauses,
                      'visual_crops': list(_visual_crops(item, latest['film'] if latest else {}))})
    report = {'schema': 1, 'totals': dict(totals), 'row_totals': dict(row_totals), 'rows': found,
              'films': {str(path): val for path, val in files.items()},
              'recordings': [{'original': path, 'finalized': metadata.get('finalized') is True}
                             for path, metadata in recordings.items()],
              'issues': issues}
    _write_report(out, report)
    return report

