"""Parity admission is offline; card and pad replies are inputs, never devices."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from parity_admission import BRIDGE, DELUXE, PLUGIN_DIR, TR, verify_lineup, verify_pad


class AdmissionTests(unittest.TestCase):
    def setUp(self):
        self.plugins = {TR: 'a' * 64, BRIDGE: 'b' * 64, DELUXE: 'c' * 64}
        self.plugins.update({f'card-{i}.nro': 'd' * 64 for i in range(18)})
        self.receipt = {'state': 'verified_in_place', 'all_operations_closed': True,
                        'plugin_names_verify': list(self.plugins),
                        'verify': {f'{PLUGIN_DIR}/{key}': {'sha256': val, 'bytes': 128}
                                   for key, val in self.plugins.items()}}

    def test_exact_plugins_and_file_digest(self):
        pins = {'plugins': self.plugins}
        self.assertEqual(verify_lineup(pins, self.receipt)['release_sha256'], 'a' * 64)
        self.receipt['verify'][f'{PLUGIN_DIR}/{TR}']['sha256'] = 'b' * 64
        with self.assertRaisesRegex(ValueError, TR):
            verify_lineup(pins, self.receipt)

    def test_extra_or_missing_plugin_refused(self):
        for names in ([TR, DELUXE], [TR, DELUXE, BRIDGE, 'extra.nro']):
            with self.subTest(names=names), self.assertRaisesRegex(ValueError, 'names'):
                verify_lineup({'plugins': self.plugins}, dict(self.receipt, plugin_names_verify=names))

    def test_matching_partial_pin_and_card_receipt_refused_before_fixture_ownership(self):
        partial = dict(self.plugins)
        del partial['card-0.nro']
        with self.assertRaisesRegex(ValueError, '21'):
            verify_lineup({'plugins': partial}, dict(self.receipt, plugin_names_verify=list(partial)))

    def test_qualified_gc_status(self):
        # G0-switch, onf006/receipts.jsonl, November 18 2026; normalized by usbpad.status().
        sample = {'fw': 'switch-pad/0.2.1', 'backend': 'usb', 'state': 'reachable',
                  'usb_mounted': '1', 'mode': 'gc', 'gc_init': '4'}
        self.assertEqual(verify_pad(sample, sample['fw'], 'gc')['gc_init'], '4')
        for key, value in [('gc_init', '0'), ('usb_mounted', '0'), ('fw', 'unknown'), ('state', 'unreachable')]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                verify_pad(dict(sample, **{key: value}), sample['fw'], 'gc')
        self.assertEqual(verify_pad(dict(sample, mode='pro', gc_init='0'), sample['fw'], 'pro')['mode'], 'pro')

    def test_layout_inventory_includes_every_native_course_and_validates_root(self):
        import hashlib
        import tempfile
        from parity_admission import fixture_inventory
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaisesRegex(ValueError, 'settings.json'):
                fixture_inventory(root)
            tr = root / 'ultimate/TrainingRooms'
            tr.mkdir(parents=True)
            (tr / 'settings.json').write_bytes(b'{}')
            self.assertEqual(fixture_inventory(root), {"layout_inventory": {}, "save_inventory": {}})
            (tr / 'layouts').mkdir()
            (tr / 'layouts/layout-1.json').write_bytes(b'{"name":"baseline"}')
            (tr / 'layouts/layout-2.json').write_bytes(b'{}')
            expected = {f'layouts/layout-{n}.json': hashlib.sha256(raw).hexdigest()
                        for n, raw in [(1, b'{"name":"baseline"}'), (2, b'{}')]}
            (tr / 'saves').mkdir()
            (tr / 'saves' / 'bound.json').write_bytes(b'old slot')
            self.assertEqual(fixture_inventory(root), {"layout_inventory": expected,
                "save_inventory": {"saves/bound.json": hashlib.sha256(b'old slot').hexdigest()}})


if __name__ == '__main__':
    unittest.main()
