"""Shared online-pair route blocks (docs/ROUTES.md, "Online pairs"). Runner step hooks over two instances of one plan.

  start_both        Start in BOTH windows until each shows the main menu (AGENTS.md 2026-10-26; HARNESS-LESSONS)
  lan_leader        LAN (Eden broker): the leader's console shows one `[coord] leading`, one `[auto] ready pid=P`
                    and `member joined pid=P ... members=1`, before the joiner's game.load
  lan_pair          after the joiner's load: the leader's last `members=2`, its joined pid equal to the joiner's ready
                    pid, and no `leading` on the joiner (a second room fails closed; runtime-calibration-4)
  ldn_join          Local Wireless Join release gate
  ldn_pick_fighter  Local Wireless: select and verify the local controller's token

Order for a LAN pair in one boot (lifecycle "defer_load": true): {"call": "game.load", "on": "a"},
{"run": "routes_online:lan_leader", "on": "a"}, {"call": "game.load", "on": "b"},
{"run": "routes_online:lan_pair", "args": {"leader": "a", "joiner": "b"}}, then routes:to_main on each, promptly.
Proven by runtime-calibration-4 (XPS A, Yoga B, 2026-11-15 23:22Z) and eden-ldn-coexistence runtime-12/13; these
blocks re-state those checks and were not booted again by harness-lib.
"""
import re
import time
from pathlib import Path

LEADING = r'\[coord\] leading epoch=(\d+)'
READY = r'\[auto\] ready pid=(\d+)'
JOINED = r'\[coord\] member joined pid=(\d+)[^\n]*members=(\d+)'
BROKER = r'\[auto\] broker started title=01006A800016E000 lan=(\S+) local_only=(\w+)'


def parse_room(text):
    return {'leading': re.findall(LEADING, text), 'ready': re.findall(READY, text),
            'members': re.findall(r'members=(\d+)', text), 'joined': re.findall(JOINED, text),
            'broker': re.findall(BROKER, text)}


def leader_ok(text, lan=None):
    """ordered_start.py leader_ok: one broker (on `lan` when given, not local-only), one leading, one ready pid that
    joined as member 1, and the last member count 1."""
    p = parse_room(text)
    brokers = [b for b in p['broker'] if b[1] == 'false' and (lan is None or b[0] == lan)]
    return bool(brokers and len(p['leading']) == 1 and len(p['ready']) == 1 and p['members']
                and p['members'][-1] == '1' and (p['ready'][0], '1') in p['joined'])


def pair_joined(leader_text, joiner_text):
    """ordered_start.py joined: the leader leads alone, the joiner leads nothing, and the leader saw the joiner's
    ready pid join as member 2 (its last member count)."""
    pa, pb = parse_room(leader_text), parse_room(joiner_text)
    return bool(len(pa['leading']) == 1 and not pb['leading'] and len(pb['ready']) == 1 and pa['members']
                and pa['members'][-1] == '2' and (pb['ready'][0], '2') in pa['joined'])


def _console(runner, on):
    path = Path(runner.instances[on]['console_log'])
    return path.read_text(errors='replace') if path.is_file() else ''


def lan_leader(ctx, lan=None, cap=180):
    until = time.monotonic() + cap
    while True:
        ctx.check_stop()
        text = _console(ctx.runner, ctx.on)
        if leader_ok(text, lan):
            room = parse_room(text)
            return {'leader': ctx.on, 'ready': room['ready'], 'leading': room['leading']}
        if time.monotonic() > until:
            raise RuntimeError(f'{ctx.on} did not lead a LAN room within {cap} s: {parse_room(text)}')
        time.sleep(1.0)


def lan_pair(ctx, leader='a', joiner='b', cap=180):
    until = time.monotonic() + cap
    while True:
        ctx.check_stop()
        a, b = _console(ctx.runner, leader), _console(ctx.runner, joiner)
        if parse_room(b)['leading']:
            raise RuntimeError(f'{joiner} led its own room; the pair is two rooms. Down both before Quickplay.')
        if pair_joined(a, b):
            return {'leader': parse_room(a)['joined'][-1], 'joiner_ready': parse_room(b)['ready']}
        if time.monotonic() > until:
            raise RuntimeError(f'no members=2 room within {cap} s: leader {parse_room(a)} joiner {parse_room(b)}')
        time.sleep(1.0)


def start_both(ctx, instances=('a', 'b')):
    """routes.to_main on each instance in turn (Start promptly in BOTH windows)."""
    import routes  # noqa: PLC0415 - sibling module next to runner.py
    out = {}
    for on in instances:
        out[on] = routes.to_main(type(ctx)(ctx.runner, on))
    return out


def ldn_join(ctx, host="peer", guest="sw", cap=25, guest_fighter=None, native_film=False):
    """Send one shared Join only to a verified own peer using fresh native bridge reads."""
    if native_film:
        import film

        if ctx.on != guest or film.physical_instance(ctx):
            raise ValueError("Eden Join film needs the local guest's native recorder")
        with film.take(ctx, "owned-guest-native-join", cap + 15, stop_after_body=True, backend="native") as cue:
            cue("Native Rooms List before the only guest request")
            result = _ldn_join(ctx, host, guest, cap, guest_fighter)
            cue("Both native Waiting roles confirmed after approval")
        return result
    return _ldn_join(ctx, host, guest, cap, guest_fighter)


def _ldn_join(ctx, host, guest, cap, guest_fighter):
    import ldn_admission

    if (not callable(getattr(getattr(ctx, 'runner', None), 'verify_ldn_peer', None))
            or host == guest):
        raise RuntimeError("Local Wireless Join is disabled without a separate verified owned peer")
    if type(cap) not in (int, float) or not 1 <= cap <= 60:
        raise ValueError("Local Wireless Join cap must be 1 to 60 seconds")
    if guest_fighter is not None and (type(guest_fighter) is not int or guest_fighter < 0):
        raise ValueError("Local Wireless guest fighter must be an exact native kind")
    io = ldn_admission.BridgeJoin(ctx, host, guest)
    ready_guest = None
    if guest_fighter is not None:
        io.routes.fighter_entry(guest_fighter)
        def ready_guest(before, approved_host):
            return io.ready_guest(guest_fighter, before, approved_host)
    start = io.now()
    try:
        result = ldn_admission.run(io, cap=cap, ready_guest=ready_guest)
    except RuntimeError as error:
        reason = str(error)
        io.save("stopped", {"reason": reason, "elapsed_s": round(io.now() - start, 3)})
        try:
            recovery = io.close_known_guest_dialog(reason)
        except RuntimeError as cleanup_error:
            recovery = {"error": str(cleanup_error), "evidence": getattr(cleanup_error, "evidence", None)}
        if recovery is not None:
            io.save("known-dialog-recovery", recovery)
        raise
    result["elapsed_s"] = round(io.now() - start, 3)
    io.save("completed", result)
    if measure := getattr(ctx.runner, "measure_joined_guest", None):
        measure(result)
    return result


def ldn_pick_fighter(ctx, fighter, *, topology=None, form='default'):
    """Place the local fighter after the native route reaches CSS."""
    from routes import pick_local_fighter

    return pick_local_fighter(ctx, fighter, topology=topology, form=form)
