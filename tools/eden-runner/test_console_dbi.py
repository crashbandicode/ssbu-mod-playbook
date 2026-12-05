import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import console_navigation
import console_rig


class DBICustodyTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name)
        self.grant = {'session': str(self.out), 'operator': 'test operator',
                      'authorized_at': '2026-12-05T17:30:00Z', 'verbatim': 'Use the pad for DBI on this session.'}

    def test_authorization_cannot_follow_configuration_to_another_session(self):
        mode = console_navigation.dbi_mode
        self.assertEqual(mode({}, self.out), 'operator-exposed')
        self.assertEqual(mode({'dbi_pad_authorization': self.grant}, self.out), 'session-authorized-pad')
        for key, value in [('session', '/another/session'), ('operator', ''), ('authorized_at', 'today'),
                           ('authorized_at', '2026-12-05'), ('verbatim', '')]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                mode({'dbi_pad_authorization': {**self.grant, key: value}}, self.out)

    def test_operator_handover_never_issues_a_pad_request(self):
        with patch.object(console_navigation, 'validate_profile', return_value={}):
            rig = console_rig.RigAdapter({'navigation_profile': 'fixture'}, self.out)
        for name in ('_healthy', '_owned', '_active_recorder', '_save'):
            setattr(rig, name, Mock())
        rig._boot = Mock(return_value={})
        with patch.object(console_navigation, 'Navigator') as nav, patch.object(rig, '_verified_pad') as pad:
            nav.return_value.route.return_value = {'state': 'ftp-active'}
            rig.open_dbi()
            nav.return_value.route.assert_called_once_with('operator-expose-sd', context=None)
            pad.assert_not_called()
            with self.assertRaisesRegex(ValueError, 'authorization'):
                rig._navigate('open_dbi', 'home-dbi-sd-ftp')
            pad.assert_not_called()
