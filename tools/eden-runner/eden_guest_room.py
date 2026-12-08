"""Select and confirm an owned room in a two-Eden packet. No Join or approval input here."""
import json
import time

from ldn_admission import _block, _cursor, _focus_target, _hex, _identity, _require, _selection, _text
from state_gate import BARE_UNKNOWN

LEGACY = ('45d142daaabc51596fdac8402fca1baed774867b',
          '82a50521abd3d5178158d5c162234c13c23350b0938c7f44cf083cabbbfcc00b')
NAMES = ('ldn.room_list', 'ldn.host.name', 'ldn.self.name')
WITHHELD = 'guard_mismatch'  # Installation verdict, never an unreadable/empty page.


def prepare_reads(target):
    """Declare these reads in the guest manifest before the first G2 prepare."""
    pin = target['bridge']['commit'], target['bridge_sha256']
    return [] if pin == LEGACY else ['ssbu.ui:' + key for key in NAMES]


def _legacy(target, values):
    pin = target['bridge']['commit'], target['bridge_sha256']
    if pin == LEGACY:
        _require(not any(k in values for k in NAMES), 'legacy pin has unexpected name fields')
        return True
    _require(all(k in values for k in NAMES), 'pinned provider lacks native name facts')
    return False


def _native_name(value):
    # Twelve UTF-16 units including the native NUL, even for a distinct
    # peer whose name otherwise agrees in the handoff, focus and page.
    if not isinstance(value, str) or not 1 <= len(value) <= 11:
        return False
    try:
        return len(value.encode('utf-16-le')) <= 22 and _text(value)
    except UnicodeEncodeError:
        return False


def _page(values):
    index, rows, _ = _cursor(values)
    try:
        total, offset, entries = json.loads(values['ldn.room_list'])
    except (KeyError, TypeError, ValueError, RecursionError) as error:
        raise RuntimeError('Local Wireless Join: unreadable native room list') from error
    _require(type(total) is int and 0 <= total <= 50 and index <= total
             and (rows is None or rows == total) and type(offset) is int and offset == max(0, index-1)//4*4
             and type(entries) is list and len(entries) == min(4, total-offset), 'incomplete native room page')
    for entry in entries:
        _require(isinstance(entry, list) and len(entry) == 3 and _hex(entry[0], 8)
                 and type(entry[1]) is int and 0 <= entry[1] <= 8 and _native_name(entry[2]), 'invalid native room entry')
    return total, offset, entries


def _check_page(values, target, host):
    if _legacy(target, values):
        return
    _require(_native_name(host.get('ldn.host.name')) and _native_name(values.get('ldn.self.name'))
             and values['ldn.host.name'] == 'unknown', 'inconsistent Rooms List name facts')
    if values['ldn.room_list'] == WITHHELD:
        return
    page = _page(values)
    _, _, entries = page
    hits = [name for key, _, name in entries if key == host['ldn.net.key']]
    _require(not hits or hits == [host['ldn.host.name']], 'page disagrees with the named host or repeats its key')
    return page


def _selected(values, target, host):
    index, _, generation = _cursor(values)
    key = host['ldn.net.key']
    _require(index and values.get('ldn.room.key') == key and values.get('ldn.room.key.count') == '1',
             'selection lacks the unique owned native key')
    page = _check_page(values, target, host)
    if page is None:
        if values.get('ldn.room_list') == WITHHELD:
            label = values.get('focus.label')
            _require(label is BARE_UNKNOWN or label == host['ldn.host.name'], 'focused name contradicts handoff')
        return index, generation, None
    _, offset, entries = page
    entry = entries[index-1-offset]
    _require((entry[0], entry[2]) == (key, host['ldn.host.name']), 'selected page entry differs from handoff')
    return _selection(values, key, host['ldn.host.name'])


def _eden_target(ctx):
    _require(not ctx.instance.get('hardware') and not ctx.instance.get('managed_peer') and ctx.instance.get('profile'),
             'two-Eden guest packet requires a local emulator profile')
    return ctx.runner.plan['target']


def select(ctx, host, boot, cap=30):
    """Start at a ready Rooms List. Walk using only verified Down steps; re-read before returning."""
    import routes

    target = _eden_target(ctx)
    key = _identity(host)[0]
    reader = routes.BridgePickerIO(ctx)
    deadline = time.monotonic() + cap

    class IO:
        now = staticmethod(time.monotonic)
        check = staticmethod(ctx.check_stop)

        @staticmethod
        def read(role):
            left = deadline - time.monotonic()
            _require(left > 0, 'room selection timed out')
            return reader.read('ssbu.ui', min(5, left)).block

        @staticmethod
        def send(role, button, ms):
            ctx.press(button, ms)

        @staticmethod
        def delay():
            time.sleep(.05)

    IO.check()
    first = IO.read('guest')
    withheld = _block(first, boot).get('ldn.room_list') == WITHHELD

    def check_guard(values):
        _require((values.get('ldn.room_list') == WITHHELD) == withheld, 'installation guard changed during selection')

    def inspect(values):
        check_guard(values)
        _check_page(values, target, host)

    while True:
        values = _block(first, boot)
        check_guard(values)
        if _legacy(target, values) or withheld or _page(values)[0] != 0:
            break
        IO.delay()
        IO.check()
        first = IO.read('guest')
    selected, values, signature = _focus_target(IO, first, key, host.get('ldn.host.name'), deadline,
        inspect_list=inspect, selection=lambda v, k, n: _selected(v, target, host))
    final = IO.read('guest')
    v = _block(final, boot)
    check_guard(v)
    _require(final['frame'] >= selected['frame'] and int(v['observation']) >= int(values['observation'])
             and _selected(v, target, host) == signature, 'guest selection changed before handoff')
    return final


def confirm(ctx, block, host, boot):
    """Check a fenced guest block after the approved pair sequence, including all three room identifiers."""
    values = _block(block, boot)
    _require((values.get('screen'), values.get('screen.context'), values.get('ldn.net.nodes')) ==
             ('css.smash', 'local_wireless', '2/8') and _identity(values) == _identity(host),
             'guest has not reached the owned local-wireless CSS')
    if not _legacy(_eden_target(ctx), values):
        _require(values['ldn.room_list'] == values['ldn.self.name'] == 'unknown', 'joined guest carries Rooms List facts')
        _require(_native_name(host.get('ldn.host.name')) and values.get('ldn.host.name') == host['ldn.host.name'],
                 'joined host name differs from owned host')
    return block
