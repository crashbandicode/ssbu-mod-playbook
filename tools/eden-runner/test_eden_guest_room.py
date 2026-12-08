"""Two-Eden packet contract; the older physical Join still needs the named challenger."""
import json
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import eden_guest_room as rooms
from test_ldn_admission import GUEST, KEY, block, guest, host


def target(pin):
    return {'bridge': {'commit': pin[0]}, 'bridge_sha256': pin[1]}


class TwoEdens(TestCase):
    def setUp(self):
        self.host = host()['values']
        self.target = target(('a'*40, 'b'*64))
        self.ctx = SimpleNamespace(instance={'profile': 'private'}, runner=SimpleNamespace(plan={'target': self.target}),
                                   check_stop=lambda: None)
        self.fields = {'ldn.room_list': '[1,0,[["abcdef01",1,"Own Peer"]]]', 'ldn.host.name': 'unknown',
                       'ldn.self.name': 'Guest'}

    def test_new_guest_reads_exactly_the_named_unique_row_before_handoff(self):
        first = guest(**self.fields)
        final = guest(4, **self.fields)
        with patch('routes.BridgePickerIO') as ctor:
            ctor.return_value.read.side_effect = [SimpleNamespace(block=b) for b in (first, final)]
            self.assertIs(rooms.select(self.ctx, self.host, GUEST), final)
        self.assertCountEqual(rooms.prepare_reads(self.target),
                              ['ssbu.ui:ldn.self.name', 'ssbu.ui:ldn.room_list', 'ssbu.ui:ldn.host.name'])

    def test_only_the_verified_old_binary_uses_the_old_manifest_and_key(self):
        v = guest()['values']
        del v['ldn.self.name']
        v['focus.label'] = 'unknown'
        old = target(rooms.LEGACY)
        self.assertEqual(rooms.prepare_reads(old), [])
        self.assertEqual(rooms._selected(v, old, self.host)[:2], (1, 11))
        for candidate in [self.target, target((rooms.LEGACY[0], 'b'*64))]:
            with self.assertRaises(RuntimeError):
                rooms._selected(v, candidate, self.host)
        v['ldn.room.key.count'] = '2'
        with self.assertRaises(RuntimeError):
            rooms._selected(v, old, self.host)

    def test_withheld_guard_page_walks_by_unique_key_and_rereads(self):
        from state_gate import unquote
        fields = self.fields | {'ldn.room_list': 'guard_mismatch', 'focus.label': unquote('unknown')}
        create = guest(**(fields | {'focus.id': 'ldn.create_room', 'focus.index': '0',
                                   'focus.label': 'Create Room', 'ldn.room.key': 'unknown'}))
        selected = guest(4, **fields)
        self.ctx.press = lambda button, ms: self.assertEqual((button, ms), ('down', 35))
        for changes in ({}, {'ldn.room.key.count': '2'}, {'ldn.room_list': 'unknown'},
                        {'ldn.room_list': self.fields['ldn.room_list'], 'focus.label': 'Own Peer'}):
            final = guest(5, **(fields | changes))
            with self.subTest(changes=changes), patch('routes.BridgePickerIO') as ctor:
                ctor.return_value.read.side_effect = [SimpleNamespace(block=b) for b in (create, selected, final)]
                if changes:
                    with self.assertRaises(RuntimeError):
                        rooms.select(self.ctx, self.host, GUEST)
                else:
                    self.assertIs(rooms.select(self.ctx, self.host, GUEST), final)

    def test_select_accepts_encoded_bridge_count_copy_mismatch(self):
        # Verbatim ssbu.ui from the bridge's host-side mutated writer-word test.
        # Only the reply envelope, frame and IO are supplied by this test.
        import state_gate
        from test_state_gate import block as frame_block
        payload = (Path(__file__).parent / 'fixtures/ldn-count-copy-mismatch.ui').read_text().splitlines()
        boot = '0x0000000000000001'
        response = frame_block(1, payload, name='ssbu.ui', boot=boot)
        parsed = state_gate.latest(response, 'ssbu.ui') | {'frame': 11}
        with patch('routes.BridgePickerIO') as ctor:
            ctor.return_value.read.return_value = SimpleNamespace(block=parsed)
            self.assertIs(rooms.select(self.ctx, self.host, boot), parsed)
            self.assertEqual(ctor.return_value.read.call_count, 2)

    def test_only_bare_unknown_can_stand_in_for_missing_focus_name(self):
        import state_gate
        from test_state_gate import block as frame_block
        payload = (Path(__file__).parent / 'fixtures/ldn-count-copy-mismatch.ui').read_text().splitlines()
        boot = '0x0000000000000001'
        label = payload.index('focus.label="Own Peer"')

        def reply(spelling):
            lines = payload.copy()
            lines[label] = 'focus.label=' + spelling
            return state_gate.latest(frame_block(1, lines, name='ssbu.ui', boot=boot), 'ssbu.ui') | {'frame': 11}

        bare, named = reply('unknown'), reply('"unknown"')
        for first, final, allowed in [(bare, bare, True), (named, named, False), (bare, named, False), (named, bare, False)]:
            with self.subTest(first_bare=first is bare, final_bare=final is bare), patch('routes.BridgePickerIO') as ctor:
                ctor.return_value.read.side_effect = [SimpleNamespace(block=b) for b in (first, final)]
                if allowed:
                    self.assertIs(rooms.select(self.ctx, self.host, boot), final)
                else:
                    with self.assertRaisesRegex(RuntimeError, 'focused name contradicts handoff'):
                        rooms.select(self.ctx, self.host, boot)

    def test_present_malformed_duplicate_or_mismatched_rows_cannot_fall_back(self):
        for changes in [{'ldn.room_list': s} for s in ('unknown', '{}', '[1,0,[]]', '[1,1,[]]',
                '[2,0,[["abcdef01",1,"Own Peer"],["abcdef01",1,"Own Peer"]]]',
                '[1,0,[["abcdef01",true,"Own Peer"]]]', '[1,0,[["abcdef01",1,"Other"]]]',
                '[1,0,[["abcdef02",1,"Own Peer"]]]')] + [
                {'ldn.room.key.count': '2'}, {'ldn.self.name': 'unknown'}, {'focus.label': 'Other'}]:
            with self.subTest(changes=changes), self.assertRaises(RuntimeError):
                rooms._selected(guest(**(self.fields | changes))['values'], self.target, self.host)

    def test_confirm_requires_post_approval_screen_identity_and_remote_name(self):
        v = self.host | {'ldn.room_list': 'unknown', 'ldn.host.name': 'Own Peer', 'ldn.self.name': 'unknown',
              'screen': 'css.smash', 'screen.context': 'local_wireless', 'ldn.net.nodes': '2/8'}
        joined = block(GUEST, 10, **v)
        self.assertIs(rooms.confirm(self.ctx, joined, self.host, GUEST), joined)
        for change in [{'screen': 'ldn.room_list'}, {'ldn.net.session': '0'*32}, {'ldn.host.name': 'Guest'},
                       {'ldn.room_list': self.fields['ldn.room_list']}, {'ldn.self.name': 'Guest'}]:
            with self.assertRaises(RuntimeError):
                rooms.confirm(self.ctx, block(GUEST, 11, **(v | change)), self.host, GUEST)

    def test_checked_key_cannot_authorize_an_impossible_or_wrong_seat_name(self):
        host = self.host
        for name in ('Guest', 'x' * 12, '🎮' * 6, '\ud800'):
            with self.subTest(name=name), self.assertRaises(RuntimeError):
                fields = self.fields | {'ldn.room_list': json.dumps([1, 0, [[KEY, 1, name]]]), 'focus.label': name}
                # In the first case only the local seat matches. In the others even two
                # agreeing inputs cannot attest a name the native fixed record cannot hold.
                expected = host if name == 'Guest' else host | {'ldn.host.name': name}
                rooms._selected(guest(**fields)['values'], self.target, expected)
        for change in [{'ldn.self.name': 'x' * 12}, {'ldn.host.name': 'Own Peer'}]:
            with self.subTest(change=change), self.assertRaises(RuntimeError):
                rooms._selected(guest(**(self.fields | change))['values'], self.target, host)
