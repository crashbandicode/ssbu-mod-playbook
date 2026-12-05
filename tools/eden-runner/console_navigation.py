"""Image-gated physical HOME, SD-only DBI FTP and explicitly ordered Leave routes."""
from datetime import datetime
import hashlib
import json
import math
import re
import tempfile
import time
from pathlib import Path

from PIL import Image, ImageChops, ImageStat

SCREEN_CAP = 8
LAUNCH_CAP = 60
FRESH_SECONDS = 2
POLL_SECONDS = .25
SHOT_WIDTH = 1280
SHA256 = re.compile(r'[0-9a-f]{64}')
DIALOG_CONTEXT = {'join-failure': 'join-request', 'join-unable': 'join-request', 'join-2618-0502': 'join-request',
                  'host-stage-hint': 'create-room', 'leave': 'ordered-leave',
                  'leave-guest': 'ordered-leave', 'leave-list-back': 'ordered-leave'}


class NavigationBlocked(RuntimeError):
    def __init__(self, message, evidence):
        super().__init__(message)
        self.evidence = evidence


def _forward(states, button):
    return {src: (button, (dest,)) for src, dest in zip(states, states[1:])}


TO_DBI = {
    'home-smash': ('down', ('home-online',)),
    **_forward(('home-online', 'home-news', 'home-eshop', 'home-album'), 'right'),
    'home-album': ('a', ('hb-goldleaf', 'hb-dbi')),
    **_forward(('hb-goldleaf', *(f'hb-{n}' for n in range(1, 7)), 'hb-dbi'), 'right'),
    'hb-dbi': ('a', ('dbi-0',)),
    **_forward(tuple(f'dbi-{n}' for n in range(10)), 'down'),
    'dbi-9': ('a', ('ftp-install-sd', 'ftp-browse-sd')),
    **_forward(('ftp-install-sd', 'ftp-install-nand', 'ftp-browse-sd'), 'down'),
    'ftp-browse-sd': ('a', ('ftp-active',)),
}
FROM_DBI = {
    'ftp-active': ('b', ('dbi-9',)),
    **_forward(tuple(f'dbi-{n}' for n in range(9, 14)), 'down'),
    'dbi-13': ('a', ('home-album',)),
}
LAUNCH_GAME = {
    'home-album': ('up', ('home-wonder', 'home-smash')),
    'home-wonder': ('left', ('home-smash',)),
    'home-smash': ('a', ('launch-user',)),
    'launch-user': ('a', ('smash-title',)),
}
CLOSE_GAME = {
    'smash-main': ('home', ('home-running',)),
    'smash-training': ('home', ('home-running',)),
    'smash-title': ('home', ('home-running',)),
    'home-running': ('x', ('close-software',)),
    'close-software': ('a', ('home-smash',)),
}
def _leave(no, yes):
    return {
        'leave-partners': ('up', ('leave-focus',)),
        'leave-focus': ('a', (no,)),
        no: ('right', (yes,)),
        yes: ('a', ('room-list',)),
    }

DBI_PAD_ROUTES = frozenset(('home-dbi-sd-ftp', 'game-home-close-dbi-sd-ftp',
                            'dbi-exit-launch-game', 'dbi-exit-home'))
OPERATOR_PROMPTS = {
    'operator-expose-sd': 'Operator: expose SD-only FTP in DBI. Waiting for its active screen.',
    'operator-exit-dbi': 'Operator: exit DBI to HOME. Waiting for HOME before continuing.',
}


def dbi_mode(config, session):
    if 'dbi_pad_authorization' not in config:
        return 'operator-exposed'
    grant = config['dbi_pad_authorization']
    fields = {'session', 'operator', 'authorized_at', 'verbatim'}
    if (not isinstance(grant, dict) or set(grant) != fields or
            not all(isinstance(value, str) and value.strip() for value in grant.values())):
        raise ValueError('DBI authorization requires session, operator, authorized_at and verbatim')
    if session is None or grant['session'] != str(Path(session).resolve()):
        raise ValueError('DBI authorization belongs to a different session')
    if datetime.fromisoformat(grant['authorized_at']).utcoffset() is None:
        raise ValueError('DBI authorization must record a time with its UTC offset')
    return 'session-authorized-pad'


ROUTES = {
    'operator-expose-sd': (('ftp-active',), ('ftp-active',), {}),
    'operator-exit-dbi': (('home-smash', 'home-album'), ('home-smash', 'home-album'), {}),
    'close-game-to-home': (('smash-main', 'smash-training', 'smash-title', 'home-running'), ('home-smash',), CLOSE_GAME),
    'launch-game-from-home': (('home-smash', 'home-album'), ('smash-title',), LAUNCH_GAME),
    'observe-checkout-screen': (('smash-main', 'smash-training', 'smash-title', 'home-smash', 'home-album', 'ftp-active'),
                                ('smash-main', 'smash-training', 'smash-title', 'home-smash', 'home-album', 'ftp-active'), {}),
    'observe-active-ftp': (('ftp-active',), ('ftp-active',), {}),
    'home-dbi-sd-ftp': (('home-smash', 'home-album'), ('ftp-active',), TO_DBI),
    'dbi-exit-launch-game': (('ftp-active', 'dbi-9', 'dbi-13', 'home-album'), ('smash-title',),
                             {**FROM_DBI, **LAUNCH_GAME}),
    'game-home-close-dbi-sd-ftp': (('smash-main', 'smash-training', 'smash-title', 'home-running'),
                                   ('ftp-active',), {**CLOSE_GAME, **TO_DBI}),
    'dbi-exit-home': (('ftp-active', 'dbi-9', 'dbi-13', 'home-album'), ('home-album',), FROM_DBI),
    'leave': (('leave-focus', 'leave-partners'), ('room-list',), _leave('leave-no', 'leave-yes')),
    'leave-guest': (('leave-focus', 'leave-partners'), ('room-list',), _leave('leave-guest-no', 'leave-guest-yes')),
    'leave-list-back': (('room-list',), ('smash-main',), {'room-list': ('b', ('smash-main',))}),
    'join-failure': (('join-unable', 'join-2618-0502'), ('join-rooms-list',),
                     {name: ('a', ('join-rooms-list',)) for name in ('join-unable', 'join-2618-0502')}),
    'join-unable': (('join-unable',), ('join-rooms-list',), {'join-unable': ('a', ('join-rooms-list',))}),
    'join-2618-0502': (('join-2618-0502',), ('join-rooms-list',),
                       {'join-2618-0502': ('a', ('join-rooms-list',))}),
    'host-stage-hint': (('host-stage-hint',), ('stage-vote-ready',),
                        {'host-stage-hint': ('a', ('stage-vote-ready',))}),
}
DIALOGS = frozenset(('close-software', 'launch-user', 'leave-no', 'leave-yes',
                     'leave-guest-no', 'leave-guest-yes', 'join-unable', 'join-2618-0502', 'host-stage-hint'))
ALL_STATES = frozenset(state for entries, ends, edges in ROUTES.values()
                       for state in (*entries, *ends, *edges,
                                     *(next_state for _, following in edges.values() for next_state in following)))


def _digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def validate_profile(profile, base=None, *, required_states=ALL_STATES):
    """Load a path or mapping; check the private reference bytes and each ROI offline."""
    if not isinstance(profile, dict):
        path = Path(profile).resolve()
        base = path.parent
        profile = json.loads(path.read_text(encoding='utf-8'))
    base = Path(base or '.').resolve()
    if set(profile) != {'schema', 'states'} or type(profile['schema']) is not int or profile['schema'] != 1:
        raise ValueError('navigation profile needs exactly schema=1 and states fields')
    states = profile['states']
    if not isinstance(states, dict) or states.keys() != required_states:
        raise ValueError('navigation profile states differ from the enumerated native route states')
    checked = {}
    for name, alternatives in states.items():
        if not isinstance(alternatives, list) or not 1 <= len(alternatives) <= 4:
            raise ValueError(f'{name}: provide between one and four positively checked references')
        specs = []
        for spec in alternatives:
            fields = {'reference', 'frame', 'roi', 'sha256', 'tolerance'}
            if not isinstance(spec, dict) or not fields <= spec.keys() <= fields | {'source', 'confirm_roi'}:
                raise ValueError(f'{name}: invalid reference fields')
            reference = spec['reference']
            if not isinstance(reference, str) or not reference:
                raise ValueError(f'{name}: reference path is missing')
            path = (base / reference).resolve()
            if not isinstance(spec['sha256'], str) or not SHA256.fullmatch(spec['sha256']):
                raise ValueError(f'{name}: expected a lowercase SHA-256')
            if not path.is_file() or _digest(path) != spec['sha256']:
                raise ValueError(f'{name}: reference file or hash differs')
            with Image.open(path) as image:
                if (image.format != 'PNG' or list(image.size) != spec['frame']
                        or image.width * 9 != image.height * 16):
                    raise ValueError(f'{name}: reference is not the pinned 16:9 PNG frame')
                image.verify()
                w, h = image.size
            tolerance = spec['tolerance']
            rois = [spec['roi']] + ([spec['confirm_roi']] if 'confirm_roi' in spec else [])
            if not all(isinstance(roi, list) and len(roi) == 4 and all(type(i) is int for i in roi)
                       and 0 <= roi[0] < roi[2] <= w and 0 <= roi[1] < roi[3] <= h for roi in rois):
                raise ValueError(f'{name}: invalid reference crop')
            if type(tolerance) not in (float, int) or not 0 <= tolerance <= 15:
                raise ValueError(f'{name}: tolerance must be a calibrated RGB difference from 0 through 15')
            with Image.open(path) as image:
                frame = image.convert('RGB')
            crops = [frame.crop(roi) for roi in rois]
            if not all(any(low < high for low, high in crop.getextrema()) for crop in crops):
                raise ValueError(f'{name}: reference crop is uniform')
            specs.append({**spec, 'reference': str(path), 'regions': list(zip(rois, crops))})
        checked[name] = specs
    return checked


def _match(frame, specs):
    best = math.inf
    for spec in specs:
        image = frame if list(frame.size) == spec['frame'] else frame.resize(spec['frame'], Image.Resampling.LANCZOS)
        scores = [sum(ImageStat.Stat(ImageChops.difference(image.crop(roi), crop)).mean) / 3
                  for roi, crop in spec['regions']]
        score = max(scores)
        best = min(best, score)
        if score <= spec['tolerance']:
            return {'difference': round(score, 4), 'reference_sha256': spec['sha256'], 'roi': spec['roi'],
                    'confirm_roi': spec.get('confirm_roi'), 'reference_source': spec.get('source')}
    return {'difference': round(best, 4)}


class Navigator:
    def __init__(self, client, profile, out):
        self.client = client
        self.states = validate_profile(profile)
        self.out = Path(out).resolve() / 'navigation'

    def _log(self, record):
        with (self.run / 'receipts.jsonl').open('a', encoding='utf-8') as stream:
            stream.write(json.dumps(record, allow_nan=False, sort_keys=True) + '\n')

    def _screen(self, expected, after, cap, departing=None):
        deadline = time.monotonic() + cap
        probe = self.run / 'probe.png'
        latest = None
        self.step += 1
        while True:
            probe.unlink(missing_ok=True)
            reply = self.client.request('ui.screenshot', {'path': str(probe), 'width': SHOT_WIDTH})
            capture = reply.get('result') or {}
            stamp = capture.get('frame_time')
            fresh = type(stamp) in (int, float) and max(after, time.time() - FRESH_SECONDS) <= stamp <= time.time() + .1
            if (reply.get('ok') is True and capture.get('backend') == 'obs' and fresh
                    and capture.get('path') == str(probe) and probe.is_file()):
                frame = None
                try:
                    with Image.open(probe) as png:
                        if (png.format == 'PNG' and png.width * 9 == png.height * 16
                                and png.size == (capture.get('width'), capture.get('height'))):
                            frame = png.convert('RGB')
                except (OSError, ValueError):
                    pass
                if frame is not None:
                    checks = {state: _match(frame, self.states[state]) for state in sorted(set(expected) | DIALOGS)}
                    matches = [state for state, observation in checks.items() if 'reference_sha256' in observation]
                    if len(matches) == 1 and matches[0] in expected:
                        state = matches[0]
                        still = self.run / f'{self.step:02}-{state}.png'
                        probe.replace(still)
                        record = {'state': state, 'stamp': stamp, 'still': str(still), 'sha256': _digest(still),
                                  'match': checks[state]}
                        self._log(record)
                        return record
                    latest = {'checks': checks, 'matches': matches, 'stamp': stamp}
                    if any(state != departing for state in matches):
                        break
            if time.monotonic() >= deadline:
                break
            time.sleep(min(POLL_SECONDS, max(0, deadline - time.monotonic())))
        still = self.run / f'unrecognized-{self.step:02}.png'
        if probe.is_file():
            probe.replace(still)
        evidence = {'error': 'no uniquely qualified native state', 'expected': list(expected),
                    'still': str(still) if still.is_file() else None, 'last_comparison': latest,
                    'receipt': str(self.run / 'receipts.jsonl')}
        self._log(evidence)
        raise NavigationBlocked(f'no uniquely qualified native screen for {expected}; see {self.run}', evidence)

    def route(self, name, *, context=None):
        """Execute only the pad taps from a named, image-qualified state graph."""
        if name not in ROUTES:
            raise ValueError(f'unknown native navigation route {name!r}')
        if name in DIALOG_CONTEXT and context != DIALOG_CONTEXT[name]:
            raise ValueError(f'{name!r} needs an explicit {DIALOG_CONTEXT[name]!r} context')
        entries, ends, transitions = ROUTES[name]
        duration = 88 if context == 'ordered-leave' else 120
        self.out.mkdir(parents=True, exist_ok=True)
        self.run = Path(tempfile.mkdtemp(prefix=f'{name}-', dir=self.out))
        self.step = 0
        if name in OPERATOR_PROMPTS:
            print(OPERATOR_PROMPTS[name], flush=True)
            self._log({'operator_handoff': name, 'wall': time.time()})
        screen = self._screen(entries, time.time(), math.inf if name in OPERATOR_PROMPTS else SCREEN_CAP)
        seen = set()
        while screen['state'] not in ends:
            state = screen['state']
            if state in seen:
                raise RuntimeError(f'repeated native navigation state {state!r}')
            seen.add(state)
            button, expected = transitions[state]
            # Journal before the only physical action. A lost ACK never triggers a second tap.
            began = time.time()
            self._log({'send': button, 'duration_ms': duration, 'from': state, 'wall': began,
                       'after_sha256': screen['sha256']})
            result = self.client.request('input.button', {'button': button, 'state': 'tap',
                                                           'duration_ms': duration, 'lease_ms': duration + 500})
            accepted = result.get('ok') is True
            self._log({'send': button, 'accepted': accepted, 'wall': time.time()})
            if not accepted:
                raise RuntimeError(f'native {button} tap was not acknowledged; see {self.run}')
            screen = self._screen(expected, began, LAUNCH_CAP if expected == ('smash-title',) else SCREEN_CAP,
                                  departing=state)
        return {'route': name, 'receipt': str(self.run / 'receipts.jsonl'), **screen}

