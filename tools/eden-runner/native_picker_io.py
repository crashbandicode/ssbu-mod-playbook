"""Runner adapter for the native picker, using the shared state block parser."""

from dataclasses import dataclass
import json
from pathlib import Path
import re
import threading
import time

import closed_loop
import host_os
import native_picker
import state_gate


PROVIDERS_FENCE = re.compile(r'\[Bridge\] req providers result=ok count=\d+ boot=(0x[0-9a-f]{16})(?: |$)')
UI_PROVIDER_GEN = re.compile(r'\[Bridge\] provider name=ssbu\.ui schema_id=\d+ version=\d+ rev=\d+ dropped=\d+ toggle_gen=(\d+)')
STALE_UI_REPLY = re.compile(r'\[Bridge\] state name=ssbu\.ui result=empty reason=stale_toggle boot=(0x[0-9a-f]{16})')
STALE_UI = object()
STALE_UI_RETRY_S = .1
REPLAY = re.compile(r'\[Bridge\] since result=gap(?: |$)')
EVENT_CLOCK = re.compile(r' ev=(\d+) frame=(\d+) wall=(\d+)$')
EVENTS_ON = re.compile(r'\[Bridge\] req events result=ok on=1 latest=(\d+) frame=(\d+) wall=(\d+)$')
SINCE_END = re.compile(
    r'\[Bridge\] since result=ok cursor=(\d+) from=(\d+) oldest=\d+ latest=(\d+) count=(\d+)'
    r' boot=(0x[0-9a-f]{16}) frame=\d+ wall=\d+$'
)
STAGE_CHANGE = re.compile(r'\[Bridge\] stage id=(-?\d+)' + EVENT_CLOCK.pattern)
RING_LOSS = re.compile(r'\[Bridge\] lost lines=')


def no_reply(error, request):
    prefix = f'no fenced bridge reply for {request}'
    text = str(error)
    return text == prefix or text.startswith(prefix + ':')


def _reply_reason(asked, spool, folder, lines, fences, elapsed):
    if not asked:
        return 'not asked, the deadline had already passed'
    taken = True
    if spool is not None:
        try:
            Path(spool).stat()
        except FileNotFoundError:
            pass
        else:
            taken = False
    if not taken:
        capture = folder / 'capture.json'
        try:
            raw = capture.read_text()
        except FileNotFoundError:
            state = 'no capture.json beside the bridge log'
        else:
            pid = json.loads(raw)['pid']
            if type(pid) is not int or pid <= 0:
                raise ValueError('invalid capture pid')
            if host_os.WINDOWS:
                state = f'capture pid {pid} not checked on this host'
            else:
                active = host_os.argv_has(pid, 'capture-bridge', str(folder))
                if active is None:
                    state = f'no bridge capture is running (pid {pid} has ended)'
                elif active:
                    state = f'the capture (pid {pid}) is running'
                else:
                    state = f"no bridge capture is running (pid {pid} is not this run's capture)"
        return f'the request was never taken from the spool; {state}'
    if not lines:
        prefix = 'taken from the spool; ' if spool is not None else ''
        return f'{prefix}no bridge log lines observed in {elapsed:.1f} s'
    if not fences:
        return f'{lines} bridge log lines arrived, none a providers fence'
    noun = 'reply' if fences == 1 else 'replies'
    return f'answered ({fences} fenced {noun}), but no usable state'


class ProviderWait:
    """Describe expiry of a predicate wait. The caller owns its polling, checks and deadline."""

    def __init__(self, io, provider, deadline, expected, *, fields=(), action=None):
        self.io, self.provider, self.deadline = io, provider, deadline
        self.expected = {key: self.field_value(key, value) for key, value in expected.items()}
        self.fields = tuple(fields)
        self.action = action
        self.complete = 0
        self.last = None
        self.last_range = None
        self.poll = None
        self.previous = None

    @staticmethod
    def field_value(key, value):
        if re.search(r'(?:token|password|credential|secret|api[._-]?key)', key, re.I):
            return '[redacted]'
        return value

    def __enter__(self):
        if isinstance(self.io, BridgePickerIO):
            self.previous = self.io.wait_report
            self.io.wait_report = self
        return self

    def __exit__(self, kind, error, traceback):
        if isinstance(self.io, BridgePickerIO):
            self.io.wait_report = self.previous
        if (isinstance(error, RuntimeError) and no_reply(error, f'state {self.provider}')
                and time.monotonic() >= self.deadline):
            raise RuntimeError(self.report(final_status=str(error))) from None

    def read(self, cap):
        sample = self.io.read(self.provider, cap)
        if not isinstance(self.io, BridgePickerIO):
            self.received(sample)
        return sample

    def received(self, sample):
        self.complete += 1
        self.last = sample
        if self.poll and self.poll['reads']:
            reads = self.poll['reads']
            self.last_range = [reads[0]['start'], reads[-1]['end']]

    def capture_events(self, folder, expired_ns):
        # Rotation bounds this scan. The capture may still be appending its last line.
        events = []
        for filename in ('bridge.timing.jsonl.1', 'bridge.timing.jsonl'):
            try:
                stream = (folder / filename).open('rb')
            except FileNotFoundError:
                continue
            with stream:
                for line in stream:
                    if line.endswith(b'\n'):
                        event = json.loads(line)
                        if self.poll['publish_start_ns'] <= event['t_ns'] <= expired_ns:
                            events.append(event)
        return events

    def report(self, *, final_status=None):
        # The complete block remains in bridge.log. Show the condition fields and native
        # navigation state, without duplicating arbitrary provider payloads in diagnostics.
        last = None
        if self.last is not None:
            block = self.last.block
            values = block.get('values', getattr(self.last, 'values', {}))
            names = ('scene', 'screen', 'focus', 'action', 'ack', 'ack.result', *self.fields)
            names += tuple(self.expected)
            last = {k: block[k] for k in ('name', 'boot', 'rev', 'frame', 'wall') if k in block}
            if self.last_range is not None:
                last['bridge_log_byte_range'] = self.last_range
            last['values'] = {key: self.field_value(key, values.get(key))
                              for key in dict.fromkeys(names)
                              if key in values or key in self.fields or key in self.expected}

        detail = (f'{self.provider} did not reach {self.expected}; {self.complete} complete replies; '
                  f'last complete state: {last}')
        if self.action:
            detail = f'{self.action}: {detail}'
        if self.fields:
            detail += f'; required fields: {self.fields}'
        poll = self.poll
        if poll and poll.get('published_ns') is not None:
            detail += (f"; final poll published at host monotonic {poll['published_ns']} ns "
                       f"with {poll['remaining_ns'] / 1e6:.3f} ms remaining")
        else:
            detail += '; final poll publication unrecorded'
        if final_status:
            detail += '; final poll observation: ' + final_status.removeprefix(
                f'no fenced bridge reply for state {self.provider}: ')

        if isinstance(self.io, BridgePickerIO):
            receipt = {'provider': self.provider, 'expected': self.expected, 'fields': self.fields, 'action': self.action,
                       'complete_replies': self.complete, 'last_complete': last, 'final_poll': poll,
                       'deadline_ns': round(self.deadline * 1e9), 'expired_ns': time.monotonic_ns(),
                       'utc_epoch_ns': time.time_ns(), 'final_status': final_status}
            folder = self.io.cursor.path.parent
            try:
                receipt['log_bytes_at_expiry'] = self.io.cursor.path.stat().st_size
                if poll and poll.get('spool_id'):
                    try:
                        receipt['spool_bytes_at_expiry'] = (folder / 'bridge' / poll['spool_id']).stat().st_size
                    except FileNotFoundError:
                        receipt['spool_bytes_at_expiry'] = None
                    receipt['capture_events'] = self.capture_events(folder, receipt['expired_ns'])
                    sent = next((e for e in receipt['capture_events'] if e.get('spool_id') == poll['spool_id']
                                 and e.get('command') == 'state' and e['event'] == 'send'), None)
                    if sent:
                        left_ms = (receipt['deadline_ns'] - sent['t_ns']) / 1e6
                        detail += f"; {sent['transport']} send at {sent['t_ns']} ns with {left_ms:.3f} ms remaining"
                    else:
                        detail += '; transport send not observed at expiry'
                with (folder / 'provider-waits.jsonl').open('a', encoding='utf-8') as stream:
                    stream.write(json.dumps(receipt) + '\n')
            except (OSError, ValueError, KeyError) as error:
                detail += f'; timing receipt unavailable: {error}'
        return detail


@dataclass
class _StageWindow:
    boot: str
    cursor: int
    frame: int
    wall_ms: int
    before_press: int

    def observe_before_press(self, line):
        if RING_LOSS.search(line):
            raise RuntimeError('bridge event continuity was lost during Training launch')
        if match := EVENT_CLOCK.search(line):
            self.before_press = max(self.before_press, int(match[1]))

    def stage_from(self, events):
        for sequence, line in sorted(events.items(), reverse=True):
            if sequence <= self.before_press:
                break
            if match := STAGE_CHANGE.search(line):
                stage, _, frame, wall_ms = map(int, match.groups())
                # Replay keeps the producer clock, even if an old ring line was drained late.
                if frame >= self.frame and wall_ms > self.wall_ms:
                    if stage >= 0:
                        return stage, {'sequence': sequence, 'frame': frame, 'wall_ms': wall_ms, 'boot': self.boot}
                    return None
        return None


class BridgePickerIO:
    def __init__(self, ctx):
        import routes

        self.routes = routes
        self.ctx = ctx
        try:
            path = routes.instance_path(ctx, 'bridge_log')
        except KeyError as exc:
            raise RuntimeError('native tile selection needs a bridge_log for this instance') from exc
        self.cursor = routes.LogCursor(path, hold=False)
        self.connection = 0
        self.boot = None
        self.wait_report = None
        self.request_count = 0
        self.input_count = 0
        self.revisions = {}
        self.witness = {}
        self.in_flight = False
        self._send_generation = 0
        self._send_lock = threading.Lock()
        self.stage_window = None
        self.pending = getattr(ctx.runner, 'native_ui_pending', {})
        ctx.runner.native_ui_pending = self.pending
        self.cleared_pending = None
        if ctx.on in self.pending:
            entry = self.pending[ctx.on]
            macro, row = entry if isinstance(entry, tuple) and len(entry) == 2 else (entry, None)
            if row is not None and row != str(getattr(ctx, 'row_dir', None)):
                self.cleared_pending = macro
                self.pending.pop(ctx.on)
            else:
                raise RuntimeError(f'native input {macro!r} remains unconfirmed on {ctx.on}')

    def _receive(self):
        rotations = self.cursor.rotations
        lines = self.cursor.read()
        if self.cursor.rotations != rotations:
            raise RuntimeError('native picker bridge log rotated or truncated')
        if self.in_flight and any(state_gate.BOUNDARY.search(line) or REPLAY.search(line) for line in lines):
            raise RuntimeError('bridge connection or replay continuity changed while input was unconfirmed')
        if self.stage_window is not None and any(RING_LOSS.search(line) for line in lines):
            raise RuntimeError('bridge event continuity was lost during Training launch')
        return lines

    def _boundary(self, line):
        if state_gate.BOUNDARY.search(line) or REPLAY.search(line):
            self.connection += 1
            return True
        return False

    def _request(self, requests, cap, consume, *, until=None, connection=None, stale_replies=0):
        if self.routes.macro_gate.abandoned():
            raise closed_loop.DispatchRejected('bridge requalification was abandoned')
        # Discard observations logged before this command, but keep connection
        # changes. The in-band reply fence excludes unsolicited/replayed state.
        lines = self._receive()
        if self.routes.macro_gate.abandoned():
            raise closed_loop.DispatchRejected('bridge requalification was abandoned')
        for line in lines:
            self._boundary(line)
        if connection is not None and self.connection != connection:
            raise RuntimeError('bridge connection or replay continuity changed during native UI read')
        if until is None:
            until = time.monotonic() + cap
        asked, spool, started, count, fences = False, None, None, 0, 0
        wait = self.wait_report
        if wait and requests[-1] == f'state {wait.provider}':
            wait.poll = poll = {'reads': []}
        else:
            poll = None
        if time.monotonic() < until:
            started = time.monotonic()
            spool = self.routes.bridge_v2(self.ctx, *requests)
            if poll is not None:
                published = time.monotonic_ns()
                poll.update(published_ns=published, remaining_ns=round(wait.deadline * 1e9) - published,
                            publish_start_ns=round(started * 1e9),
                            spool_id=Path(spool).name if spool is not None else None)
            asked = True
            if self.routes.macro_gate.abandoned():
                raise closed_loop.DispatchRejected('bridge requalification was abandoned')
            self.request_count += len(requests)
            metrics = getattr(self.ctx.runner, 'setup_metrics', None)
            if metrics is not None:
                metrics['bridge_requests'] += len(requests)
        while time.monotonic() < until:
            self.ctx.check_stop()
            answer = None
            if poll is not None:
                offset = self.cursor.offset
            lines = self._receive()
            if poll is not None:
                poll['reads'].append({'t_ns': time.monotonic_ns(), 'start': offset, 'end': self.cursor.offset,
                                      'pending_bytes': len(self.cursor.pending), 'lines': len(lines)})
            count += len(lines)
            fences += sum(bool(PROVIDERS_FENCE.search(line)) for line in lines)
            if self.routes.macro_gate.abandoned():
                raise closed_loop.DispatchRejected('bridge requalification was abandoned')
            for line in lines:
                boundary = self._boundary(line)
                candidate = consume(line, boundary)
                if candidate is not None:
                    answer = candidate
                if boundary:
                    answer = None
            if answer is not None:
                return answer
            time.sleep(min(.05, max(0, until - time.monotonic())))
        try:
            reason = _reply_reason(asked, spool, self.cursor.path.parent, count, fences,
                                   time.monotonic() - started if started is not None else 0)
        except Exception:
            reason = 'capture state unknown'
        if stale_replies:
            noun = 'reply' if stale_replies == 1 else 'replies'
            reason = f'{stale_replies} fenced stale_toggle {noun}; retry: {reason}'
        raise RuntimeError(f'no fenced bridge reply for {requests[-1]}: {reason}')

    def arm(self, provider, cap):
        watch = re.compile(
            r'\[Bridge\] req state_watch name=' + re.escape(provider) + r' result=(ok|error)(?: |$)'
        )
        fence = None

        def consume(line, boundary):
            nonlocal fence
            if boundary:
                fence = None
            if matched := PROVIDERS_FENCE.search(line):
                fence = matched[1]
            if fence and (matched := watch.search(line)):
                if matched[1] == 'error':
                    raise RuntimeError(f'{provider}: {line}')
                if not re.search(r' keys=1 max=1(?: |$)', line):
                    raise RuntimeError(f'{provider}: unexpected watch limit: {line}')
                self.boot = fence
                return True
            return None

        # Route decisions use explicit full reads. Let the arming watch expire
        # after one block even if an input or its confirmation fails.
        self._request(('providers', f'state_watch {provider} keys=observation max=1'), cap, consume)

    def read(self, provider, cap):
        fence = None
        catalog_generation = fence_generation = None
        frame = []
        pending_reply = False
        retry_epoch = None
        awaiting_retry = False
        native_ui = provider == native_picker.UI

        def consume(line, boundary):
            nonlocal fence, catalog_generation, fence_generation, pending_reply, retry_epoch, awaiting_retry
            if boundary:
                if retry_epoch is not None:
                    raise RuntimeError('bridge connection or replay continuity changed during native UI read')
                fence = None
                catalog_generation = fence_generation = None
                frame.clear()
            if awaiting_retry:
                return None
            payload = state_gate.SUFFIX.sub('', line) if native_ui else line
            if native_ui and (matched := UI_PROVIDER_GEN.fullmatch(payload)):
                catalog_generation = matched[1]
            if matched := PROVIDERS_FENCE.search(line):
                if pending_reply:
                    raise RuntimeError(f'{provider}: overlapping fence for unfinished state reply')
                fence = matched[1]
                fence_generation, catalog_generation = catalog_generation, None
                if retry_epoch is not None:
                    boot, _, generation = retry_epoch
                    if fence != boot:
                        raise RuntimeError('native picker bridge boot changed during native UI read')
                    if generation is not None and fence_generation != generation:
                        raise RuntimeError('bridge toggle generation changed during native UI read')
                frame.clear()
                return None
            if not fence:
                return None
            if f'[Bridge] state name={provider} result=error ' in line:
                raise RuntimeError(f'{provider}: {line}')
            if native_ui and (matched := STALE_UI_REPLY.fullmatch(payload)):
                if pending_reply:
                    raise RuntimeError(f'{provider}: overlapping explicit state reply')
                if not frame and matched[1] == fence:
                    if self.boot is not None and fence != self.boot:
                        raise RuntimeError('native picker bridge boot changed')
                    retry_epoch = (fence, self.connection, fence_generation)
                    awaiting_retry = True
                    return STALE_UI
            begin = state_gate.BEGIN.search(line)
            if begin:
                if pending_reply:
                    raise RuntimeError(f'{provider}: overlapping explicit state reply')
                pending_reply = self.in_flight and begin[1] == provider and begin[6] == '0'
                if pending_reply and begin[4] != fence:
                    raise RuntimeError(f'{provider}: explicit state reply boot disagrees with its fence')
                frame.clear()
            if begin or frame:
                frame.append(line)
            if not state_gate.END.search(line):
                return None
            found = state_gate.latest('\n'.join(frame), provider)
            clock = re.search(r' frame=(\d+) wall=(\d+)$', frame[-1]) if frame else None
            if found and clock:
                found['frame'], found['wall'] = int(clock.group(1)), int(clock.group(2))
            frame.clear()
            if pending_reply:
                pending_reply = False
                if found is None:
                    raise RuntimeError(f'{provider}: malformed explicit state reply')
            if found and not found['filtered'] and found['boot'] == fence:
                if self.boot is not None and fence != self.boot:
                    raise RuntimeError('native picker bridge boot changed')
                self.boot = fence
                return native_picker.Sample(found, self.connection)
            return None

        requests = ('providers', f'state {provider}')
        if not native_ui:
            return self._record(self._request(requests, cap, consume))

        until = time.monotonic() + cap
        stale_replies = 0
        while True:
            connection = None if retry_epoch is None else retry_epoch[1]
            answer = self._request(requests, cap, consume, until=until, connection=connection,
                                   stale_replies=stale_replies)
            if answer is not STALE_UI:
                return self._record(answer)
            stale_replies += 1
            time.sleep(min(STALE_UI_RETRY_S, max(0, until - time.monotonic())))
            self.ctx.check_stop()
            awaiting_retry = False
            fence = None
            catalog_generation = fence_generation = None

    def _record(self, state):
        if self.routes.macro_gate.abandoned():
            raise closed_loop.DispatchRejected('bridge requalification was abandoned')
        provider, rev = state.block['name'], state.block['rev']
        if self.wait_report and self.wait_report.provider == provider:
            self.wait_report.received(state)
        self.witness[provider] = state
        self.revisions.setdefault(provider, [rev, rev])[1] = rev
        metrics = getattr(self.ctx.runner, 'setup_metrics', None)
        if metrics is not None:
            metrics['revisions'].setdefault(provider, [rev, rev])[1] = rev
            metrics['bridge_boot'] = state.block['boot']
        return state

    def mark_training_stage(self, before, cap):
        """Fence the bridge event history while the checked native CSS still owns the route."""
        fence = None
        window = None

        def consume(line, boundary):
            nonlocal fence, window
            if boundary:
                fence = window = None
            if match := PROVIDERS_FENCE.search(line):
                fence = match[1]
            if fence and (match := EVENTS_ON.search(line)):
                if fence != before.block['boot'] or self.connection != before.connection:
                    raise RuntimeError('bridge connection changed before Training launch')
                seq, frame, wall_ms = map(int, match.groups())
                window = _StageWindow(fence, seq, frame, wall_ms, seq)
                return window
            if window is not None:
                window.observe_before_press(line)
            return None

        self.stage_window = self._request(('providers', 'events on'), cap, consume)

    def training_stage(self, cap):
        """Read an exact replay through the current ring head after native Training entry."""
        window = self.stage_window
        until = time.monotonic() + cap
        while (remaining := until - time.monotonic()) > 0:
            fence = None
            events = {}

            def consume(line, _boundary):
                nonlocal fence
                if match := PROVIDERS_FENCE.search(line):
                    fence = match[1]
                    events.clear()
                if fence is None:
                    return None
                if fence != window.boot:
                    raise RuntimeError('bridge boot changed during Training stage proof')
                if match := EVENT_CLOCK.search(line):
                    sequence = int(match[1])
                    if sequence > window.cursor and events.setdefault(sequence, line) != line:
                        raise RuntimeError('conflicting stage event replay')
                if match := SINCE_END.search(line):
                    cursor, start, latest, count = map(int, match.groups()[:4])
                    if cursor != window.cursor or start != cursor + 1 or match[5] != window.boot:
                        raise RuntimeError('wrong Training stage replay fence')
                    through_reply = {seq: event for seq, event in events.items() if seq <= latest}
                    if latest < cursor or count != latest - cursor or len(through_reply) != count:
                        raise RuntimeError('incomplete stage event replay')
                    return (window.stage_from(through_reply),)
                return None

            result, = self._request(('providers', f'since {window.cursor}'), remaining, consume)
            if result is not None:
                return result
            time.sleep(min(.05, max(0, until - time.monotonic())))
        raise RuntimeError('no fresh gameplay stage event after Training launch')

    def send(self, segment, until=None):
        # Process any boundary written after the query, before the one input.
        with self._send_lock:
            self.in_flight = True
            self._send_generation += 1
            generation = self._send_generation
            old_receive = self.__dict__.get('_receive')
        lines = self._receive()
        if self.stage_window is not None:
            for line in lines:
                self.stage_window.observe_before_press(line)
        self.pending[self.ctx.on] = (segment, str(getattr(self.ctx, 'row_dir', None)))
        witness = dict(self.witness)

        def requalify(remaining):
            deadline = time.monotonic() + remaining
            with self._send_lock:
                if self._send_generation != generation or self.routes.macro_gate.abandoned():
                    raise closed_loop.DispatchRejected('bridge requalification was abandoned')
                self.in_flight = False
                receive = self._receive

                def observe_receive():
                    fresh = receive()
                    if self.stage_window is not None:
                        for line in fresh:
                            self.stage_window.observe_before_press(line)
                    return fresh

                if self.stage_window is not None:
                    self._receive = observe_receive
            try:
                for provider, previous in witness.items():
                    cap = min(2.0, deadline - time.monotonic())
                    if until is not None:
                        cap = min(cap, until - time.monotonic())
                    if cap <= 0:
                        raise closed_loop.DispatchRejected(
                            f'{segment} not sent: {provider} changed while the input channel was busy: deadline')
                    try:
                        current = self.read(provider, cap)
                    except Exception as error:
                        check = getattr(self.ctx, 'check_stop', None)
                        if self.routes.macro_gate.stop(error, check):
                            raise
                        if check is not None:
                            check()
                        raise closed_loop.DispatchRejected(
                            f'{segment} not sent: {provider} changed while the input channel was busy: {error}') from error
                    changed = []
                    if current.block['boot'] != previous.block['boot']:
                        changed.append('boot')
                    if current.connection != previous.connection:
                        changed.append('connection')
                    keys = (current.values.keys() | previous.values.keys()) - {'rev', 'observation'}
                    missing = object()
                    changed.extend(sorted(key for key in keys
                                          if current.values.get(key, missing) != previous.values.get(key, missing)))
                    if changed:
                        raise closed_loop.DispatchRejected(
                            f'{segment} not sent: {provider} changed while the input channel was busy: '
                            + ', '.join(dict.fromkeys(changed)))
                return True
            finally:
                with self._send_lock:
                    if self._send_generation == generation:
                        if old_receive is None:
                            self.__dict__.pop('_receive', None)
                        else:
                            self._receive = old_receive
                        self.in_flight = True

        try:
            if getattr(self.ctx.runner, 'closed_loop_owns_idle', False):
                self.routes.play(self.ctx, segment)
            else:
                self.routes.play(self.ctx, segment, requalify=requalify if witness else None, until=until)
        except Exception as error:
            if (isinstance(error, closed_loop.DispatchRejected)
                    or self.routes.macro_gate.stop(error, getattr(self.ctx, 'check_stop', None))):
                with self._send_lock:
                    self._send_generation += 1
                    if old_receive is None:
                        self.__dict__.pop('_receive', None)
                    else:
                        self._receive = old_receive
                    self.pending.pop(self.ctx.on, None)
                    self.in_flight = False
            raise
        self.witness.clear()
        self.input_count += 1
        metrics = getattr(self.ctx.runner, 'setup_metrics', None)
        if metrics is not None:
            metrics['inputs'] += 1

    def finish(self):
        self.pending.pop(self.ctx.on, None)
        self.in_flight = False
        self.stage_window = None
        self.witness.clear()

    def log(self, evidence):
        self.ctx.log(evidence)
