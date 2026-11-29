"""Host replay of the stage select's typed panel kinds."""

import json
import re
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
    def __init__(self, *, new=True, start=0, wrong_at=None, wrong_pre_a=False, unknown_at=None):
        self.new = new
        self.at = start
        self.wrong_at = wrong_at
        self.wrong_pre_a = wrong_pre_a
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
            if self.wrong_pre_a and self.at in (1, 41):
                self.goal_reads += 1
                if self.goal_reads >= 2:
                    value = KINDS[0]
            values['stage.kind'] = value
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


if __name__ == '__main__':
    unittest.main()
