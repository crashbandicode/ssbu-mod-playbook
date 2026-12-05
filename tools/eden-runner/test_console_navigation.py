import hashlib
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from console_navigation import DIALOG_CONTEXT, NavigationBlocked, Navigator, ROUTES, validate_profile


class NavigationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / 'out'
        self.profile = {'schema': 1, 'states': {}}
        names = set()
        for entries, ends, edges in ROUTES.values():
            names.update(entries)
            names.update(ends)
            for name, (_, following) in edges.items():
                names.add(name)
                names.update(following)
        for index, name in enumerate(sorted(names)):
            path = self.make_image(name, index + 1)
            self.profile['states'][name] = [{'reference': path.name, 'roi': [4, 6, 48, 32],
                                            'frame': [64, 36], 'tolerance': 0,
                                            'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}]
        self.profile_path = self.root / 'profile.json'
        self.profile_path.write_text(json.dumps(self.profile))
        self.unknown = self.make_image('unknown', 200)

    def make_image(self, name, seed):
        path = self.root / f'{name}.png'
        img = Image.new('RGB', (64, 36), (seed * 11 % 256, seed * 3 % 256, seed * 17 % 256))
        ImageDraw.Draw(img).rectangle((3, 5, 12, 17), fill='white')
        img.save(path)
        return path

    class FakeClient:
        def __init__(self, root, path, stale=False):
            self.root, self.path = root, path
            self.actions, self.calls, self.durations = [], [], []
            self.current, self.stale = path[0], stale

        def request(self, method, params):
            self.calls.append(method)
            if method == 'input.button':
                self.actions.append(params['button'])
                self.durations.append(params['duration_ms'])
                if len(self.actions) < len(self.path):
                    self.current = self.path[len(self.actions)]
                return {'ok': True, 'result': {}}
            if method == 'ui.screenshot':
                target = Path(params['path'])
                source = self.root / f'{self.current}.png'
                target.write_bytes(source.read_bytes())
                return {'ok': True, 'result': {'path': str(target), 'backend': 'obs', 'width': 64, 'height': 36,
                                                'frame_time': time.time() - (100 if self.stale else 0)}}
            raise AssertionError(method)

    def route(self, name, states, stale=False):
        client = self.FakeClient(self.root, states, stale)
        nav = Navigator(client, self.profile_path, self.out)
        with patch('console_navigation.SCREEN_CAP', .05), patch('console_navigation.LAUNCH_CAP', .05):
            try:
                result = nav.route(name, context=DIALOG_CONTEXT.get(name))
            except RuntimeError as error:
                result = error
        return client, result

    def test_all_four_named_routes_from_actual_parameterized_state_graph(self):
        for key in ('home-dbi-sd-ftp', 'dbi-exit-launch-game',
                    'game-home-close-dbi-sd-ftp', 'dbi-exit-home'):
            entries, ends, transitions = ROUTES[key]
            state = entries[0]
            path, buttons = [state], []
            while state not in ends:
                button, next_states = transitions[state]
                buttons.append(button)
                state = next_states[0]
                path.append(state)
            with self.subTest(route=key):
                client, result = self.route(key, path)
                self.assertIsInstance(result, dict)
                self.assertEqual(result['state'], state)
                self.assertEqual(client.actions, buttons)
                self.assertTrue(Path(result['still']).is_file())

    def test_unknown_prompt_refuses_before_any_press(self):
        client, result = self.route('home-dbi-sd-ftp', ['unknown'])
        self.assertIsInstance(result, RuntimeError)
        self.assertEqual(client.actions, [])
        self.assertTrue(list(self.out.glob('**/unrecognized*.png')))

    def test_fresh_capture_gate_refuses_stale_timestamp(self):
        entry = ROUTES['home-dbi-sd-ftp'][0][0]
        client, result = self.route('home-dbi-sd-ftp', [entry], stale=True)
        self.assertIsInstance(result, RuntimeError)
        self.assertEqual(client.actions, [])

    def test_known_leave_prompt_never_falls_through_close(self):
        entry = ROUTES['game-home-close-dbi-sd-ftp'][0][0]
        leave_prompt = ROUTES['leave'][2][ROUTES['leave'][0][0]][1][0]
        client, result = self.route('game-home-close-dbi-sd-ftp', [entry, leave_prompt])
        self.assertIsInstance(result, RuntimeError)
        self.assertEqual(client.actions, ['home'])

    def test_ordered_leave_needs_exact_yes_before_a(self):
        entries, ends, transitions = ROUTES['leave']
        start = entries[0]
        no = transitions[start][1][0]
        yes = transitions[no][1][0]
        bad, result = self.route('leave', [start, no, 'unknown'])
        self.assertIsInstance(result, RuntimeError)
        self.assertEqual(bad.actions, ['a', 'right'])
        good, result = self.route('leave', [start, no, yes, ends[0]])
        self.assertEqual(good.actions, ['a', 'right', 'a'])
        self.assertEqual(result['state'], ends[0])

    def test_joined_guest_recognizes_its_own_prompt_and_stops_on_host_prompt(self):
        path = ['leave-partners', 'leave-focus', 'leave-guest-no', 'leave-guest-yes', 'room-list']
        client, result = self.route('leave-guest', path)
        self.assertEqual(result['state'], 'room-list')
        self.assertEqual(client.actions, ['up', 'a', 'right', 'a'])
        self.assertEqual(client.durations, [88] * 4)
        refused, result = self.route('leave-guest', ['leave-focus', 'leave-no'])
        self.assertIsInstance(result, NavigationBlocked)
        self.assertEqual(refused.actions, ['a'])
        self.assertTrue(Path(result.evidence['still']).is_file())

    def test_rooms_list_back_requires_positive_list_screen(self):
        client, result = self.route('leave-list-back', ['room-list', 'smash-main'])
        self.assertEqual(result['state'], 'smash-main')
        self.assertEqual(client.actions, ['b'])
        refused, result = self.route('leave-list-back', ['smash-main'])
        self.assertIsInstance(result, NavigationBlocked)
        self.assertEqual(refused.actions, [])

    def test_previous_known_dialog_can_render_during_a_real_transition(self):
        entries, ends, transitions = ROUTES['leave']
        start = entries[0]
        no = transitions[start][1][0]
        yes = transitions[no][1][0]
        client = self.FakeClient(self.root, [start, no, yes, ends[0]])
        request = client.request
        repeated = set()

        def with_one_old_frame(method, params):
            # The first fresh capture after Right still shows the previous panel.
            if method == 'ui.screenshot' and client.current == yes and yes not in repeated:
                repeated.add(yes)
                client.current = no
                try:
                    return request(method, params)
                finally:
                    client.current = yes
            return request(method, params)

        client.request = with_one_old_frame
        nav = Navigator(client, self.profile_path, self.out)
        with patch('console_navigation.POLL_SECONDS', .01):
            self.assertEqual(nav.route('leave', context='ordered-leave')['state'], ends[0])
        self.assertEqual(client.actions, ['a', 'right', 'a'])

    def test_exact_known_dialogs_require_an_explicit_context_and_native_end(self):
        for name in ('join-unable', 'join-2618-0502', 'host-stage-hint'):
            entries, ends, _ = ROUTES[name]
            with self.subTest(dialog=name):
                client = self.FakeClient(self.root, [entries[0], ends[0]])
                nav = Navigator(client, self.profile_path, self.out)
                with self.assertRaisesRegex(ValueError, 'explicit'):
                    nav.route(name, context='wrong')
                self.assertEqual(client.calls, [])
                result = nav.route(name, context=DIALOG_CONTEXT[name])
                self.assertEqual(client.actions, ['a'])
                self.assertEqual(result['state'], ends[0])
        client, refusal = self.route('join-2618-0502', ['join-unable'])
        self.assertIsInstance(refusal, NavigationBlocked)
        self.assertEqual(client.actions, [])
        self.assertTrue(Path(refusal.evidence['still']).is_file())

    def test_dialog_also_requires_confirm_region(self):
        name = 'join-unable'
        spec = self.profile['states'][name][0]
        spec['confirm_roi'] = [48, 5, 64, 20]
        pinned = self.root / spec['reference']
        with Image.open(pinned) as image:
            frame = image.copy()
        ImageDraw.Draw(frame).rectangle((49, 6, 55, 10), fill='white')
        frame.save(pinned)
        spec['sha256'] = hashlib.sha256(pinned.read_bytes()).hexdigest()
        ImageDraw.Draw(frame).rectangle((56, 12, 61, 17), fill='white')
        frame.save(self.unknown)
        self.profile_path.write_text(json.dumps(self.profile))
        client, error = self.route(name, ['unknown'])
        self.assertIsInstance(error, NavigationBlocked)
        self.assertEqual(client.actions, [])

    def test_profile_hash_and_pin_are_checked_before_use(self):
        spec = next(iter(self.profile['states'].values()))[0]
        validate_profile(self.profile_path)
        target = self.root / spec['reference']
        target.write_bytes(target.read_bytes() + b'extra')
        with self.assertRaisesRegex(ValueError, 'hash'):
            validate_profile(self.profile_path)

    def test_profile_allows_no_unowned_route_or_action(self):
        self.profile['routes'] = {'other': {'press': 'a'}}
        self.profile_path.write_text(json.dumps(self.profile))
        with self.assertRaisesRegex(ValueError, 'fields'):
            validate_profile(self.profile_path)


if __name__ == '__main__':
    unittest.main()

