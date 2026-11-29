"""Host replay of the stage select's typed panel kinds."""

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import fake_clock
import native_picker
import routes
import test_native_picker as recorded


KINDS = {
    0: '0x69006d116b904091', 1: '0x690004154b5c4392', 2: '0x690088171954c00c',
    3: '0x69000517945ccdf9', 4: '0x6900060c40bf5050', 11: '0x69000d15a6600518',
    22: '0x6900181500c0fad6', 30: '0x6900201899369c15', 33: '0x690023162931c2f2',
    34: '0x6900241599b04ed0', 35: '0x690025146149514b', 36: '0x69002618fdba5007',
    37: '0x690027183bc83db0', 38: '0x69002815f0b9b92c', 39: '0x6900291601ee7963',
    40: '0x69002a18b3a39e1f', 41: '0x69002b16c133cba8',
}


class StageSelectReplay:
    def __init__(self, *, new=True, start=0, wrong_at=None, wrong_pre_a=False, unknown_at=None,
                 wrong_kind=None, wrong_before_step=None, wrong_named=False):
        self.new = new
        self.at = start
        self.wrong_at = wrong_at
        self.wrong_pre_a = wrong_pre_a
        self.wrong_kind = wrong_kind
        self.wrong_before_step = wrong_before_step
        self.wrong_named = wrong_named
        self.tile_reads = {}
        self.unknown_at = unknown_at
        self.actions = []
        self.rev = 473
        self.ack = 23
        self.last_step = None
        self.goal_reads = 0
        self.committed = False
        self.topology = json.loads(Path(routes.library_topology('sss-training')['path']).read_text())

    def arm(self, provider, cap):
        pass

    def read(self, provider, cap):
        self.rev += 1
        if provider == 'ssbu.ui':
            return recorded.native(
                self.rev, screen='css.training' if self.committed else 'stage_select',
                focus='css.training' if self.committed else 'stage_select',
                **{'screen.context': 'training'},
            )
        at = str(self.at)
        self.tile_reads[self.at] = self.tile_reads.get(self.at, 0) + 1
        row = routes.tables()['sss_training_tiles'][self.at]
        named = self.at < 5
        values = {
            'screen': 'sss', 'focus': 'sss.grid.normal', 'layout': self.topology['layout'],
            'grid': self.topology['layout'], 'generation': '16', 'controller': '0', 'seat': '0',
            'at': at, 'hovered': at, 'settled': '1', 'carried': '0', 'p1.carried': '0',
            'p1.token': 'held', 'local.token': 'held', 'ack': str(self.ack), 'applied': str(self.ack),
            'kind': str(row['id']) if named else 'unknown',
            'name': row['name'] if named else 'unknown', 'form': 'normal' if named else 'unknown',
            'phase': 'settled', 'target.at': at, 'target.kind': str(row['id']) if named else 'unknown',
            'target.name': row['name'] if named else 'unknown', 'blocked': '0',
            'hand.token': 'unknown', 'p1.coin': 'unknown', 'p1.coin.at': 'unknown',
            'cpu.token': 'unknown', 'cpu.placed.at': 'unknown', 'cpu.placed.kind': 'unknown',
            'cpu.placed.name': 'unknown', 'cpu.placed.form': 'unknown',
            'carried.kind': 'unknown', 'carried.name': 'unknown', 'carried.form': 'unknown',
            'target.token': 'none', 'token.settled': '0', 'take.ack': '0', 'take.applied': '0',
            **dict.fromkeys(('p1.placed.at', 'p1.placed.kind', 'p1.placed.name', 'p1.placed.form',
                             'placed.at', 'placed.kind', 'placed.name', 'placed.form'), 'unknown'),
        }
        if self.last_step is None:
            values.update(dict.fromkeys(('ack.result', 'result', 'direction', 'from', 'to', 'settled.ack'),
                                        'unknown'))
        else:
            direction, source = self.last_step
            values.update({'ack.result': 'handled', 'result': 'handled', 'direction': direction,
                           'from': str(source), 'to': at, 'settled.ack': str(self.ack)})
        if self.new:
            value = KINDS[self.at]
            if self.wrong_at == self.at and self.last_step:
                value = KINDS[1]
            if self.wrong_before_step == self.at and self.tile_reads[self.at] >= 2:
                value = KINDS[1]
            if self.wrong_pre_a and self.at in (1, 41):
                self.goal_reads += 1
                if self.goal_reads >= 2:
                    value = self.wrong_kind if self.wrong_kind is not None else KINDS[0]
            values['stage.kind'] = value
        if self.wrong_named and named:
            values['name'] = 'Wrong'
        if self.unknown_at == self.at and self.last_step:
            values.update({'stage.kind': 'unknown', 'focus': 'unknown', 'layout': 'unknown',
                           'controller': 'unknown', 'seat': 'unknown', 'local.token': 'unknown',
                           'carried': 'unknown', 'hovered': 'unknown', 'settled': '0',
                           'settled.ack': 'unknown', 'phase': 'resting'})
        return recorded.snapshot(provider, self.rev, values)

    def send(self, segment, until=None):
        self.actions.append(segment)
        if segment == 'tap-a1':
            self.committed = True
            return
        direction = segment.removeprefix('tile-')
        source = self.at
        self.at = int(self.topology['neighbors'][str(source)][direction])
        self.ack += 1
        self.last_step = direction, source

    def finish(self):
        pass

    def log(self, evidence):
        pass


class StageKindTests(unittest.TestCase):
    def setUp(self):
        fake_clock.install(self, routes, native_picker)
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.ctx = SimpleNamespace(runner=SimpleNamespace(routes_expect={}, out=str(self.root)),
                                   on='s', row_dir=str(self.root), check_stop=lambda: None)
        self.pin = routes.library_topology('sss-training')

    def pick(self, io, stage):
        with patch.object(routes, 'BridgePickerIO', return_value=io):
            return routes.pick_stage(self.ctx, stage, topology=self.pin)

    def test_tables_pin_every_training_tile(self):
        tables = routes.tables()
        rows = tables['sss_training_tiles']
        self.assertEqual([row['tile'] for row in rows], list(range(116)))
        kinds = [row['ui_kind'] for row in rows]
        self.assertEqual(len(set(kinds)), 116)
        self.assertTrue(all(re.fullmatch(r'0x69[0-9a-f]{14}', kind) for kind in kinds))
        for tile in (0, 1, 2, 3, 4, 11, 30, 41):
            self.assertEqual(kinds[tile], KINDS[tile])
        self.assertEqual(tables['sss_layout'], json.loads(Path(self.pin['path']).read_text())['layout'])

    def test_ps2_shortest_path_and_kind_receipt(self):
        io = StageSelectReplay()
        result = self.pick(io, 'Pokémon Stadium 2')
        self.assertEqual(io.actions, ['tile-down'] * 3 + ['tile-right'] * 8 + ['tap-a1'])
        self.assertEqual((result['tile'], result['stage_kind']), ('41', KINDS[41]))
        self.assertEqual(self.ctx.runner.routes_expect['stage_id'], 107)
        self.assertEqual(json.loads((self.root / 'routes-expect.json').read_text())['stage_id'], 107)

    def test_wrong_landing_kind_stops_before_another_step(self):
        io = StageSelectReplay(wrong_at=11)
        with self.assertRaises(RuntimeError) as error:
            self.pick(io, 'Pokémon Stadium 2')
        for text in ('11', KINDS[11], KINDS[1]):
            self.assertIn(text, str(error.exception))
        self.assertEqual(io.actions, ['tile-down'])

    def test_wrong_goal_kind_on_pre_a_read_stops_without_a(self):
        io = StageSelectReplay(wrong_pre_a=True)
        with self.assertRaises(RuntimeError) as error:
            self.pick(io, 'Pokémon Stadium 2')
        for text in ('41', KINDS[41], KINDS[0]):
            self.assertIn(text, str(error.exception))
        self.assertEqual(io.actions, ['tile-down'] * 3 + ['tile-right'] * 8)

    def test_unknown_kind_after_step_stops_without_further_input(self):
        io = StageSelectReplay(unknown_at=11)
        with self.assertRaises(RuntimeError):
            self.pick(io, 'Pokémon Stadium 2')
        self.assertEqual(io.actions, ['tile-down'])

    def test_named_battlefield_also_requires_its_kind(self):
        result = self.pick(StageSelectReplay(), 'Battlefield')
        self.assertEqual((result['tile'], result['stage_kind']), ('1', KINDS[1]))
        io = StageSelectReplay(start=1, wrong_pre_a=True)
        with self.assertRaises(RuntimeError) as error:
            self.pick(io, 'Battlefield')
        for text in ('1', KINDS[1], KINDS[0]):
            self.assertIn(text, str(error.exception))
        self.assertEqual(io.actions, [])

    def test_old_plugin_refuses_ps2_before_input(self):
        io = StageSelectReplay(new=False)
        with self.assertRaisesRegex(RuntimeError, 'this tile cursor does not publish stage.kind: '
                                    'stage tile 41 cannot be identified.*tr_change_stage'):
            self.pick(io, 'Pokémon Stadium 2')
        self.assertEqual(io.actions, [])

    def test_old_plugin_still_picks_the_named_stages(self):
        for name, tile in (('Battlefield', 1), ('Final Destination', 4)):
            with self.subTest(stage=name):
                io = StageSelectReplay(new=False)
                result = self.pick(io, name)
                self.assertEqual(io.actions, ['tile-right'] * tile + ['tap-a1'])
                self.assertEqual((result['tile'], result['stage_kind']), (str(tile), None))

    def test_hardware_confirmation_rechecks_the_prepared_kind(self):
        io = StageSelectReplay(wrong_pre_a=True)
        with patch.object(routes, 'BridgePickerIO', return_value=io), patch.object(routes, '_need_switch'):
            prepared = routes.pick_stage_hw(self.ctx, 'Pokémon Stadium 2', topology=self.pin)
            self.assertEqual(prepared['tile'], '41')
            with self.assertRaisesRegex(RuntimeError, 'stage tile 41'):
                routes.confirm_pick(self.ctx, 'Pokémon Stadium 2')
        self.assertEqual(io.actions, ['tile-down'] * 3 + ['tile-right'] * 8)

    def test_default_training_pick_never_confirms_a_mismatched_kind(self):
        for hardware in (False, True):
            with self.subTest(hardware=hardware):
                io = StageSelectReplay(start=1, wrong_pre_a=True)
                with patch.object(routes, 'BridgePickerIO', return_value=io), patch.object(routes, '_need_switch'):
                    if hardware:
                        routes.pick_stage_hw(self.ctx, 'Battlefield')
                    with self.assertRaisesRegex(RuntimeError, 'stage tile 1: published kind'):
                        if hardware:
                            routes.confirm_pick(self.ctx, 'Battlefield')
                        else:
                            routes.pick_stage(self.ctx, 'Battlefield')
                self.assertEqual(io.actions, [])

    def test_default_training_pick_walks_the_pinned_layout(self):
        io = StageSelectReplay()
        with patch.object(routes, 'BridgePickerIO', return_value=io):
            result = routes.pick_stage(self.ctx, 'Pokémon Stadium 2')
        self.assertEqual((result['tile'], result['stage_kind']), ('41', KINDS[41]))
        self.assertEqual(io.actions, ['tile-down'] * 3 + ['tile-right'] * 8 + ['tap-a1'])

    def test_invalid_kind_on_pre_a_read_is_refused(self):
        for value in ('unknown', '0x690004154b5c439', '690004154b5c4392', '0x690004154b5c439z'):
            with self.subTest(value=value):
                io = StageSelectReplay(start=1, wrong_pre_a=True, wrong_kind=value)
                with self.assertRaisesRegex(RuntimeError, 'stage tile 1'):
                    self.pick(io, 'Battlefield')
                self.assertEqual(io.actions, [])

    def test_current_tile_is_rechecked_before_the_next_step(self):
        io = StageSelectReplay(wrong_before_step=11)
        with self.assertRaises(RuntimeError) as error:
            self.pick(io, 'Pokémon Stadium 2')
        for text in ('11', KINDS[11], KINDS[1]):
            self.assertIn(text, str(error.exception))
        self.assertEqual(io.actions, ['tile-down'])

    def test_named_panel_also_requires_its_typed_identity(self):
        io = StageSelectReplay(start=1, wrong_named=True)
        with self.assertRaisesRegex(RuntimeError, 'typed identity'):
            self.pick(io, 'Battlefield')
        self.assertEqual(io.actions, [])

    def test_pick_starts_from_a_panel_without_a_typed_name(self):
        io = StageSelectReplay(start=41)
        result = self.pick(io, 'Pokémon Stadium 2')
        self.assertEqual(io.actions, ['tap-a1'])
        self.assertEqual((result['tile'], result['stage_kind']), ('41', KINDS[41]))
        io = StageSelectReplay(start=41)
        result = self.pick(io, 'Fourside')
        self.assertEqual(io.actions, ['tile-up', 'tap-a1'])
        self.assertEqual((result['tile'], result['stage_kind']), ('30', KINDS[30]))
        io = StageSelectReplay(start=41, wrong_pre_a=True)
        with self.assertRaisesRegex(RuntimeError, 'stage tile 41'):
            self.pick(io, 'Pokémon Stadium 2')
        self.assertEqual(io.actions, [])

    def test_stage_entry_accepts_an_unnamed_panel_with_a_valid_kind(self):
        io = StageSelectReplay(start=41)
        selected = recorded.native(1, screen='stage_select', focus='stage_select')
        state = native_picker.wait_stage_tile(io, selected, native_picker.time.monotonic() + 1)
        self.assertEqual((state.values['at'], state.values['stage.kind']), ('41', KINDS[41]))

    @unittest.skipUnless(Path('/home/intpa/tile-cursor-stage-kind/src/layouts/sss.bin').is_file(),
                         'tile cursor stage fixture is not present')
    def test_kinds_only_reproduces_committed_table_and_refuses_bad_vectors(self):
        fixture = Path('/home/intpa/tile-cursor-stage-kind/src/layouts/sss.bin')
        generator = Path(routes.ROUTES) / 'build_tables.py'
        original = Path(routes.ROUTES) / 'tables.json'
        output = self.root / 'tables.json'
        shutil.copyfile(original, output)

        def generate(source):
            return subprocess.run([sys.executable, '-I', '-B', str(generator), '--kinds-only',
                                   '--sss-kinds', str(source), '--out', str(output)],
                                  capture_output=True, text=True)

        result = generate(fixture)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(output.read_bytes(), original.read_bytes())
        data = fixture.read_bytes()
        wrong_prefix = bytearray(data)
        wrong_prefix[23] = 0
        duplicate = bytearray(data)
        duplicate[40:48] = duplicate[16:24]
        for index, bad in enumerate((data[:-1], wrong_prefix, duplicate)):
            vector = self.root / f'bad-{index}.bin'
            vector.write_bytes(bad)
            before = output.read_bytes()
            result = generate(vector)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(output.read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
